"""
FastAPI routes for Clinic Continuity Agent.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from backend.llm import ClinicLLM
from backend.memory import ClinicMemoryManager
from backend.tools import check_interaction, detect_gaps_from_memories, lab_range_check

DATA_PATH = Path(__file__).resolve().parent.parent / "data" / "patients.json"

router = APIRouter(prefix="/api")

# Shared singletons initialized by app.py (or lazily here for tests)
memory_manager = ClinicMemoryManager()
llm_client = ClinicLLM()
_patients_cache: list[dict[str, Any]] | None = None


def get_patients() -> list[dict[str, Any]]:
    global _patients_cache
    if _patients_cache is None:
        _patients_cache = json.loads(DATA_PATH.read_text(encoding="utf-8"))
    return _patients_cache


def seed_fallback_if_needed() -> None:
    """When running in local_fallback mode, preload synthetic patients so demo works immediately."""
    if memory_manager.mode == "local_fallback":
        for p in get_patients():
            bank_id = memory_manager.patient_bank_id(p["id"])
            if not memory_manager._fallback._items.get(bank_id):
                for visit in p.get("visits", []):
                    memory_manager.retain_visit(p["id"], visit, patient_name=p["name"])


def _find_patient(patient_id: str) -> dict[str, Any]:
    for p in get_patients():
        if p["id"] == patient_id:
            return p
    raise HTTPException(status_code=404, detail=f"Patient '{patient_id}' not found")


class DraftNoteRequest(BaseModel):
    findings: str = Field(..., min_length=1)
    proposed_meds: list[str] = Field(default_factory=list)
    memory_on: bool = True
    doctor_id: str = Field(default_factory=lambda: os.getenv("DEFAULT_DOCTOR_ID", "dr-sharma"))


class RetainVisitRequest(BaseModel):
    visit_date: str
    complaints: list[str] = Field(default_factory=list)
    diagnosis: str = ""
    medicines: list[str] = Field(default_factory=list)
    reactions: list[str] = Field(default_factory=list)
    tests_ordered: list[dict[str, str]] = Field(default_factory=list)
    follow_up: dict[str, str] | None = None
    notes: str = ""


class DoctorCorrectionRequest(BaseModel):
    doctor_id: str = Field(default_factory=lambda: os.getenv("DEFAULT_DOCTOR_ID", "dr-sharma"))
    original_suggestion: str
    corrected_text: str
    context_note: str = ""
    category: str = "clinical_style"


class InteractionCheckRequest(BaseModel):
    drug_a: str
    drug_b: str


class LabCheckRequest(BaseModel):
    test: str
    value: str


@router.get("/health")
def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "memory_mode": memory_manager.mode,
        "hindsight_url": memory_manager.base_url,
        "llm_configured": llm_client.client is not None,
    }


@router.get("/patients")
def list_patients() -> list[dict[str, Any]]:
    seed_fallback_if_needed()
    return [
        {
            "id": p["id"],
            "name": p["name"],
            "age": p["age"],
            "gender": p["gender"],
            "language_preference": p.get("language_preference", "English"),
            "conditions": p.get("conditions", []),
            "visit_count": len(p.get("visits", [])),
            "last_visit": p["visits"][-1]["visit_date"] if p.get("visits") else None,
        }
        for p in get_patients()
    ]


@router.get("/patients/{patient_id}")
def get_patient_detail(patient_id: str) -> dict[str, Any]:
    seed_fallback_if_needed()
    return _find_patient(patient_id)


@router.get("/patients/{patient_id}/brief")
def get_pre_visit_brief(
    patient_id: str,
    memory_on: bool = Query(True),
    doctor_id: str = Query("dr-sharma"),
) -> dict[str, Any]:
    seed_fallback_if_needed()
    patient = _find_patient(patient_id)

    if not memory_on:
        brief_res = llm_client.generate_pre_visit_brief(
            patient=patient,
            recalled_memories=[],
            gap_flags=[],
            tool_checks=[],
            memory_on=False,
        )
        return {
            "patient_id": patient_id,
            "memory_on": False,
            "memory_mode": memory_manager.mode,
            "brief": brief_res["brief"],
            "model": brief_res["model"],
            "gap_flags": [],
            "recalled_memories": [],
            "doctor_memories": [],
            "reflection": None,
            "tool_results": [],
        }

    recalled_objs = memory_manager.recall_patient_context(
        patient_id=patient_id,
        query="complaints diagnosis medications adverse drug reactions pending tests missed follow-ups abnormal labs preferences",
    )
    recalled_dicts = [m.to_dict() for m in recalled_objs]
    gap_flags = detect_gaps_from_memories(recalled_dicts)

    # Run deterministic interaction checks across current medications
    tool_checks: list[dict[str, Any]] = []
    meds = patient.get("current_medications", [])
    for i in range(len(meds)):
        for j in range(i + 1, len(meds)):
            chk = check_interaction(meds[i], meds[j])
            if chk["has_interaction"]:
                tool_checks.append(chk)

    doctor_memories = [m.to_dict() for m in memory_manager.recall_doctor_style(doctor_id, " ".join(patient.get("conditions", [])))]
    reflection = memory_manager.reflect_patient_summary(
        patient_id=patient_id,
        query="What are the top safety alerts, missed tests/follow-ups, and preferences for this patient?",
    )

    brief_res = llm_client.generate_pre_visit_brief(
        patient=patient,
        recalled_memories=recalled_dicts,
        gap_flags=gap_flags,
        tool_checks=tool_checks,
        memory_on=True,
    )

    return {
        "patient_id": patient_id,
        "memory_on": True,
        "memory_mode": memory_manager.mode,
        "brief": brief_res["brief"],
        "model": brief_res["model"],
        "gap_flags": gap_flags,
        "recalled_memories": recalled_dicts,
        "doctor_memories": doctor_memories,
        "reflection": reflection,
        "tool_results": brief_res.get("tool_results", tool_checks),
    }


@router.post("/patients/{patient_id}/draft-note")
def draft_note(patient_id: str, req: DraftNoteRequest) -> dict[str, Any]:
    seed_fallback_if_needed()
    patient = _find_patient(patient_id)

    recalled_dicts: list[dict[str, Any]] = []
    doctor_style_dicts: list[dict[str, Any]] = []
    if req.memory_on:
        recalled_dicts = [
            m.to_dict()
            for m in memory_manager.recall_patient_context(
                patient_id=patient_id,
                query=f"{req.findings} reactions medications labs",
            )
        ]
        doctor_style_dicts = [
            m.to_dict()
            for m in memory_manager.recall_doctor_style(
                doctor_id=req.doctor_id,
                query=f"{req.findings} {' '.join(patient.get('conditions', []))}",
            )
        ]

    # Deterministic interaction check for any proposed meds against current meds
    tool_checks: list[dict[str, Any]] = []
    all_meds = list(patient.get("current_medications", [])) + list(req.proposed_meds)
    for pmed in req.proposed_meds:
        for cmed in patient.get("current_medications", []):
            chk = check_interaction(pmed, cmed)
            if chk["has_interaction"]:
                tool_checks.append(chk)
    # Also check pairs among proposed meds
    for i in range(len(all_meds)):
        for j in range(i + 1, len(all_meds)):
            chk = check_interaction(all_meds[i], all_meds[j])
            if chk["has_interaction"] and chk not in tool_checks:
                tool_checks.append(chk)

    res = llm_client.draft_consultation_note(
        patient=patient,
        findings=req.findings,
        recalled_memories=recalled_dicts,
        doctor_style_memories=doctor_style_dicts,
        tool_checks=tool_checks,
        memory_on=req.memory_on,
    )

    return {
        "patient_id": patient_id,
        "memory_on": req.memory_on,
        "draft_note": res["draft_note"],
        "model": res["model"],
        "applied_style_count": res["applied_style_count"],
        "recalled_memories": recalled_dicts,
        "doctor_style_memories": doctor_style_dicts,
        "tool_checks": tool_checks,
    }


@router.post("/patients/{patient_id}/retain-visit")
def retain_visit(patient_id: str, req: RetainVisitRequest) -> dict[str, Any]:
    seed_fallback_if_needed()
    patient = _find_patient(patient_id)
    visit_dict = req.model_dump()
    patient.setdefault("visits", []).append(visit_dict)
    res = memory_manager.retain_visit(patient_id=patient_id, visit=visit_dict, patient_name=patient["name"])
    return {"status": "ok", "retained": res, "visit": visit_dict}


@router.post("/doctor/correction")
def save_doctor_correction(req: DoctorCorrectionRequest) -> dict[str, Any]:
    res = memory_manager.retain_doctor_correction(
        doctor_id=req.doctor_id,
        original_suggestion=req.original_suggestion,
        corrected_text=req.corrected_text,
        context_note=req.context_note,
        category=req.category,
    )
    return {"status": "ok", "retained": res}


@router.get("/doctor/{doctor_id}/memories")
def get_doctor_memories(doctor_id: str, query: str = "clinical style corrections") -> dict[str, Any]:
    items = [m.to_dict() for m in memory_manager.recall_doctor_style(doctor_id=doctor_id, query=query)]
    return {"doctor_id": doctor_id, "memories": items}


@router.post("/tools/check-interaction")
def api_check_interaction(req: InteractionCheckRequest) -> dict[str, Any]:
    return check_interaction(req.drug_a, req.drug_b)


@router.post("/tools/lab-check")
def api_lab_check(req: LabCheckRequest) -> dict[str, Any]:
    return lab_range_check(req.test, req.value)
