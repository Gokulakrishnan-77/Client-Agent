"""
FastAPI routes for Clinic Continuity Agent.
"""

from __future__ import annotations

import json
import os
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from backend.auth import (
    authenticate_user,
    clear_session_cookie,
    get_current_user,
    register_user,
    require_user,
    set_session_cookie,
)
from backend.clinical_ops import (
    append_audit_log,
    build_todays_worklist,
    get_audit_logs,
    get_learning_curve,
    query_clinic_insights,
    record_interaction_metric,
    replay_demo_learning_curve,
    reset_demo,
    run_evaluation_scorecard,
    seed_demo_patients,
)
from backend.llm import ClinicLLM
from backend.memory import ClinicMemoryManager
from backend.registry import (
    compute_overdue_and_trends,
    get_patient_by_id,
    load_registry,
    merge_extracted_profile,
    resolve_patient,
    save_registry,
)
from backend.tools import check_interaction, detect_gaps_from_memories, guideline_lookup, lab_range_check

DATA_PATH = Path(__file__).resolve().parent.parent / "data" / "patients.json"
CONV_DIR = Path(__file__).resolve().parent.parent / "data" / "conversations"
_UNDO_STORE: dict[str, list[dict[str, Any]]] = {}

router = APIRouter(prefix="/api")

# Shared singletons initialized by app.py (or lazily here for tests)
memory_manager = ClinicMemoryManager()
llm_client = ClinicLLM()
_patients_cache: list[dict[str, Any]] | None = None


def get_patients() -> list[dict[str, Any]]:
    global _patients_cache
    if _patients_cache is None:
        if DATA_PATH.exists():
            _patients_cache = json.loads(DATA_PATH.read_text(encoding="utf-8"))
        else:
            _patients_cache = []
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
        "last_hindsight_error": memory_manager.last_error,
        "last_groq_error": llm_client.last_error,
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


# ---------------------------------------------------------------------------
# Auth & Session Routes (Task 4)
# ---------------------------------------------------------------------------


class SignupRequest(BaseModel):
    name: str
    email: str
    password: str


class LoginRequest(BaseModel):
    email: str
    password: str


@router.post("/auth/signup")
def auth_signup(req: SignupRequest, request: Request, response: Response) -> dict[str, Any]:
    user = register_user(req.name, req.email, req.password)
    token = set_session_cookie(response, request, user)
    return {"user": user, "token": token}


@router.post("/auth/login")
def auth_login(req: LoginRequest, request: Request, response: Response) -> dict[str, Any]:
    user = authenticate_user(req.email, req.password)
    token = set_session_cookie(response, request, user)
    return {"user": user, "token": token}


@router.post("/auth/logout")
def auth_logout(request: Request, response: Response) -> dict[str, str]:
    clear_session_cookie(response, request)
    return {"status": "logged_out"}


@router.get("/auth/me")
def auth_me(request: Request) -> dict[str, Any]:
    user = require_user(request)
    return {"user": user}


# ---------------------------------------------------------------------------
# ChatGPT-Style Conversations & Streaming Chat (Task 3)
# ---------------------------------------------------------------------------


def _user_conv_path(user_id: str) -> Path:
    CONV_DIR.mkdir(parents=True, exist_ok=True)
    safe_id = re.sub(r"[^a-zA-Z0-9_-]", "_", user_id)
    return CONV_DIR / f"{safe_id}.json"


def _load_conversations(user_id: str) -> list[dict[str, Any]]:
    path = _user_conv_path(user_id)
    if not path.exists():
        return []
    return json.loads(path.read_text(encoding="utf-8"))


def _save_conversations(user_id: str, convs: list[dict[str, Any]]) -> None:
    path = _user_conv_path(user_id)
    path.write_text(json.dumps(convs, indent=2), encoding="utf-8")


def _match_patient_from_text(text: str) -> dict[str, Any] | None:
    lower = text.lower()
    patients = get_patients()
    # Match explicit patient ID (e.g., p001) or full/first+last name
    for p in patients:
        if p["id"].lower() in lower or p["name"].lower() in lower:
            return p
    for p in patients:
        parts = [part.lower() for part in p["name"].split() if len(part) >= 4]
        if any(part in lower for part in parts):
            return p
    return None


class ChatStreamRequest(BaseModel):
    conversation_id: str | None = None
    message: str = Field(..., min_length=1)
    active_patient_id: str | None = None


class ActivePatientRequest(BaseModel):
    patient_id: str | None = None


class UndoExtractionRequest(BaseModel):
    undo_token: str


class DoctorFeedbackRequest(BaseModel):
    rating: str  # "up" | "down" | "edit"
    message_content: str
    correction_text: str = ""
    context_note: str = ""


@router.get("/registry/patients")
def list_registry_patients(request: Request) -> list[dict[str, Any]]:
    user = get_current_user(request)
    doctor_id = user["doctor_id"] if user else os.getenv("DEFAULT_DOCTOR_ID", "dr-sharma")
    return load_registry(doctor_id)


@router.get("/registry/patients/{patient_id}/snapshot")
def get_patient_snapshot(patient_id: str, request: Request) -> dict[str, Any]:
    user = get_current_user(request)
    doctor_id = user["doctor_id"] if user else os.getenv("DEFAULT_DOCTOR_ID", "dr-sharma")
    patient = get_patient_by_id(doctor_id, patient_id)
    if not patient:
        raise HTTPException(status_code=404, detail="Patient not found in registry")

    recalled_id = memory_manager.recall_patient_context(
        patient_id=patient["id"],
        query=f"{patient['id']} {patient['name']} medicines allergies pending overdue labs visits preferences",
    )
    recalled_dicts = [m.to_dict() for m in recalled_id]
    overdue_trends = compute_overdue_and_trends(patient)

    meds = [
        m.get("name", "")
        for m in patient.get("medicines", [])
        if str(m.get("status", "active")).lower() != "stopped"
    ]
    tool_checks = []
    for i in range(len(meds)):
        for j in range(i + 1, len(meds)):
            chk = check_interaction(meds[i], meds[j])
            if chk["has_interaction"]:
                tool_checks.append(chk)

    snapshot_text = llm_client.generate_patient_snapshot(
        patient=patient,
        recalled_memories=recalled_dicts,
        overdue_trends=overdue_trends,
        tool_checks=tool_checks,
    )
    return {
        "patient": patient,
        "snapshot": snapshot_text,
        "overdue_trends": overdue_trends,
        "tool_checks": tool_checks,
        "followups": llm_client.build_followup_suggestions(patient),
    }


@router.post("/extraction/undo")
def undo_extraction(req: UndoExtractionRequest, request: Request) -> dict[str, Any]:
    user = get_current_user(request)
    doctor_id = user["doctor_id"] if user else os.getenv("DEFAULT_DOCTOR_ID", "dr-sharma")
    snapshot = _UNDO_STORE.pop(req.undo_token, None)
    if snapshot is None:
        raise HTTPException(status_code=404, detail="Undo snapshot expired or not found")
    save_registry(doctor_id, snapshot)
    return {"status": "undone", "patients": snapshot}


@router.post("/doctor/feedback")
def doctor_feedback(req: DoctorFeedbackRequest, request: Request) -> dict[str, Any]:
    user = get_current_user(request)
    doctor_id = user["doctor_id"] if user else os.getenv("DEFAULT_DOCTOR_ID", "dr-sharma")

    if req.rating == "up":
        corr_text = f"Doctor liked this response style/format: {req.message_content[:260]}"
        category = "positive_style"
    elif req.rating == "down":
        corr_text = req.correction_text.strip() or f"Doctor disliked this response (too verbose or unhelpful): {req.message_content[:200]}"
        category = "negative_feedback"
    else:
        corr_text = req.correction_text.strip()
        category = "doctor_edit"

    retained = memory_manager.retain_doctor_correction(
        doctor_id=doctor_id,
        original_suggestion=req.message_content[:260],
        corrected_text=corr_text,
        context_note=req.context_note,
        category=category,
    )
    learned = memory_manager.reflect_doctor_style(doctor_id=doctor_id)
    record_interaction_metric(
        doctor_id=doctor_id,
        clarifying_needed=False,
        not_found=False,
        memories_used=1,
        thumbs_up=(req.rating == "up"),
        correction_needed=(req.rating in ("down", "edit")),
    )
    return {"status": "saved", "retained": retained, "learned": learned}


# ---------------------------------------------------------------------------
# Tier 2: Learning Curve & 15-Question Evaluation Scorecard
# ---------------------------------------------------------------------------


@router.get("/metrics/learning-curve")
def api_get_learning_curve(request: Request) -> list[dict[str, Any]]:
    user = get_current_user(request)
    doctor_id = user["doctor_id"] if user else os.getenv("DEFAULT_DOCTOR_ID", "dr-sharma")
    return get_learning_curve(doctor_id)


@router.post("/metrics/replay-demo")
def api_replay_demo(request: Request) -> list[dict[str, Any]]:
    user = get_current_user(request)
    doctor_id = user["doctor_id"] if user else os.getenv("DEFAULT_DOCTOR_ID", "dr-sharma")
    return replay_demo_learning_curve(doctor_id)


@router.post("/eval/run")
def api_run_eval(request: Request) -> dict[str, Any]:
    user = get_current_user(request)
    doctor_id = user["doctor_id"] if user else os.getenv("DEFAULT_DOCTOR_ID", "dr-sharma")
    return run_evaluation_scorecard(doctor_id, memory_manager)


# ---------------------------------------------------------------------------
# Tier 3: Today's Worklist, Clinic-Level Insights & Guidelines
# ---------------------------------------------------------------------------


@router.get("/worklist")
def api_worklist(request: Request) -> list[dict[str, Any]]:
    user = get_current_user(request)
    doctor_id = user["doctor_id"] if user else os.getenv("DEFAULT_DOCTOR_ID", "dr-sharma")
    return build_todays_worklist(doctor_id)


class ClinicInsightRequest(BaseModel):
    question: str = Field(..., min_length=1)


@router.post("/clinic/insights")
def api_clinic_insights(req: ClinicInsightRequest, request: Request) -> dict[str, Any]:
    user = get_current_user(request)
    doctor_id = user["doctor_id"] if user else os.getenv("DEFAULT_DOCTOR_ID", "dr-sharma")
    return query_clinic_insights(doctor_id, req.question, memory_manager)


@router.get("/tools/guideline")
def api_guideline(topic: str) -> dict[str, Any]:
    return guideline_lookup(topic)


# ---------------------------------------------------------------------------
# Tier 4: Multilingual Patient Communication
# ---------------------------------------------------------------------------


class PatientMessageRequest(BaseModel):
    language: str | None = None
    extra_note: str = ""


@router.post("/registry/patients/{patient_id}/patient-message")
def api_patient_message(patient_id: str, req: PatientMessageRequest, request: Request) -> dict[str, str]:
    user = get_current_user(request)
    doctor_id = user["doctor_id"] if user else os.getenv("DEFAULT_DOCTOR_ID", "dr-sharma")
    patient = get_patient_by_id(doctor_id, patient_id)
    if not patient:
        raise HTTPException(status_code=404, detail="Patient not found in registry")
    return llm_client.draft_patient_message(patient, language=req.language, extra_note=req.extra_note)


# ---------------------------------------------------------------------------
# Tier 5: Audit Log & Demo Mode
# ---------------------------------------------------------------------------


@router.get("/audit-log")
def api_audit_log(request: Request) -> list[dict[str, Any]]:
    user = get_current_user(request)
    doctor_id = user["doctor_id"] if user else os.getenv("DEFAULT_DOCTOR_ID", "dr-sharma")
    return get_audit_logs(doctor_id)


@router.post("/demo/seed")
def api_demo_seed(request: Request) -> dict[str, Any]:
    user = get_current_user(request)
    doctor_id = user["doctor_id"] if user else os.getenv("DEFAULT_DOCTOR_ID", "dr-sharma")
    patients = seed_demo_patients(doctor_id, memory_manager)
    return {"status": "seeded", "count": len(patients), "patients": patients}


@router.post("/demo/reset-reload")
def api_demo_reset_reload(request: Request) -> dict[str, Any]:
    """Task 4: Delete memories for p001..p005 and reload clean synthetic records."""
    user = get_current_user(request)
    doctor_id = user["doctor_id"] if user else os.getenv("DEFAULT_DOCTOR_ID", "dr-sharma")
    reset_demo(doctor_id)
    patients = seed_demo_patients(doctor_id, memory_manager)
    return {"status": "reloaded", "count": len(patients), "patients": patients}


@router.post("/demo/reset")
def api_demo_reset(request: Request) -> dict[str, str]:
    user = get_current_user(request)
    doctor_id = user["doctor_id"] if user else os.getenv("DEFAULT_DOCTOR_ID", "dr-sharma")
    reset_demo(doctor_id)
    return {"status": "reset"}


@router.get("/doctor/learned")
def get_doctor_learned(request: Request, patient_id: str | None = None) -> dict[str, Any]:
    user = get_current_user(request)
    doctor_id = user["doctor_id"] if user else os.getenv("DEFAULT_DOCTOR_ID", "dr-sharma")
    doctor_learned = memory_manager.reflect_doctor_style(doctor_id=doctor_id)
    doctor_bullets = llm_client.summarize_clean_bullets(
        doctor_learned.get("text", ""),
        max_bullets=3,
        empty_fallback="Learns from your corrections.",
    )

    patient_learned = None
    patient_bullets: list[str] = []
    if patient_id:
        patient_learned = memory_manager.reflect_patient_summary(
            patient_id=patient_id,
            query="What patterns, follow-up habits, preferences, and recurring risks have you learned about this patient?",
        )
        patient_bullets = llm_client.summarize_clean_bullets(
            patient_learned.get("text", "") if patient_learned else "",
            max_bullets=3,
            empty_fallback="No patient patterns observed yet.",
        )

    return {
        "doctor_id": doctor_id,
        "text": "\n".join(doctor_bullets),
        "doctor_bullets": doctor_bullets,
        "patient_bullets": patient_bullets,
        "doctor_learned": doctor_learned,
        "patient_learned": patient_learned,
    }


class CompareRequest(BaseModel):
    question: str = Field(..., min_length=1)
    patient_id: str | None = None


@router.post("/chat/compare")
def chat_compare(req: CompareRequest, request: Request) -> dict[str, Any]:
    """Tier 1.1: Memory Lens side-by-side comparison (Without Memory vs With Hindsight Memory)."""
    user = get_current_user(request)
    doctor_id = user["doctor_id"] if user else os.getenv("DEFAULT_DOCTOR_ID", "dr-sharma")

    resolution = resolve_patient(doctor_id, req.question, active_patient_id=req.patient_id)
    patient = resolution.get("patient")

    recalled_dicts: list[dict[str, Any]] = []
    tool_checks: list[dict[str, Any]] = []
    if patient:
        by_id = memory_manager.recall_patient_context(patient_id=patient["id"], query=f"{patient['id']} {req.question}")
        by_name = memory_manager.recall_patient_context(patient_id=patient["id"], query=f"{patient['name']} {req.question}")
        seen = set()
        for m in list(by_id) + list(by_name):
            if m.text not in seen:
                seen.add(m.text)
                recalled_dicts.append(m.to_dict())
        active_meds = [m.get("name", "") for m in patient.get("medicines", []) if str(m.get("status", "active")).lower() != "stopped"]
        for i in range(len(active_meds)):
            for j in range(i + 1, len(active_meds)):
                chk = check_interaction(active_meds[i], active_meds[j])
                if chk["has_interaction"]:
                    tool_checks.append(chk)

    doctor_memories = [m.to_dict() for m in memory_manager.recall_doctor_style(doctor_id=doctor_id, query=req.question)]
    res = llm_client.compare_with_and_without_memory(
        question=req.question,
        patient=patient,
        recalled_memories=recalled_dicts,
        doctor_memories=doctor_memories,
        tool_checks=tool_checks,
    )
    res["patient"] = {"id": patient["id"], "name": patient["name"]} if patient else None
    return res


@router.get("/registry/patients/{patient_id}/memory-panel")
def get_patient_memory_panel(patient_id: str, request: Request, query: str = "visits medicines allergies pending preferences") -> dict[str, Any]:
    """Tier 1.2: Right-side Memory Panel data using the exact same structured profile as snapshot."""
    user = get_current_user(request)
    doctor_id = user["doctor_id"] if user else os.getenv("DEFAULT_DOCTOR_ID", "dr-sharma")
    patient = get_patient_by_id(doctor_id, patient_id)
    if not patient:
        raise HTTPException(status_code=404, detail="Patient not found in registry")

    recalled_raw = [
        m.to_dict()
        for m in memory_manager.recall_patient_context(
            patient_id=patient["id"],
            query=f"{patient['id']} {patient['name']} {query}",
        )
    ]
    # Keep latest dated facts first and deduplicate stale duplicates
    seen_texts: set[str] = set()
    recalled: list[dict[str, Any]] = []
    for item in sorted(recalled_raw, key=lambda x: str(x.get("occurred_start") or x.get("source") or ""), reverse=True):
        key = item.get("text", "").strip()[:90].lower()
        if key and key not in seen_texts:
            seen_texts.add(key)
            recalled.append(item)

    overdue_trends = compute_overdue_and_trends(patient)
    doctor_mems = memory_manager.recall_doctor_style(doctor_id=doctor_id)
    return {
        "patient": patient,
        "overdue_trends": overdue_trends,
        "recalled_memories": recalled,
        "memory_stats": {
            "stored": len(recalled),
            "corrections_applied": len(doctor_mems),
        },
    }


@router.get("/conversations")
def list_conversations(request: Request) -> list[dict[str, Any]]:
    user = get_current_user(request)
    uid = user["id"] if user else "guest"
    convs = _load_conversations(uid)
    return [
        {
            "id": c["id"],
            "title": c["title"],
            "updated_at": c["updated_at"],
            "message_count": len(c.get("messages", [])),
        }
        for c in sorted(convs, key=lambda x: x.get("updated_at", ""), reverse=True)
    ]


@router.post("/conversations")
def create_conversation(request: Request) -> dict[str, Any]:
    user = get_current_user(request)
    uid = user["id"] if user else "guest"
    convs = _load_conversations(uid)
    conv = {
        "id": f"conv-{uuid.uuid4().hex[:8]}",
        "title": "New Chat",
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "messages": [],
    }
    convs.insert(0, conv)
    _save_conversations(uid, convs)
    return conv


@router.get("/conversations/{conv_id}")
def get_conversation(conv_id: str, request: Request) -> dict[str, Any]:
    user = get_current_user(request)
    uid = user["id"] if user else "guest"
    for c in _load_conversations(uid):
        if c["id"] == conv_id:
            return c
    raise HTTPException(status_code=404, detail="Conversation not found")


@router.delete("/conversations/{conv_id}")
def delete_conversation(conv_id: str, request: Request) -> dict[str, str]:
    user = get_current_user(request)
    uid = user["id"] if user else "guest"
    convs = [c for c in _load_conversations(uid) if c["id"] != conv_id]
    _save_conversations(uid, convs)
    return {"status": "deleted"}


@router.post("/conversations/{conv_id}/active-patient")
def set_conversation_active_patient(conv_id: str, req: ActivePatientRequest, request: Request) -> dict[str, Any]:
    user = get_current_user(request)
    uid = user["id"] if user else "guest"
    convs = _load_conversations(uid)
    for c in convs:
        if c["id"] == conv_id:
            c["active_patient_id"] = req.patient_id
            _save_conversations(uid, convs)
            return {"status": "updated", "active_patient_id": req.patient_id}
    raise HTTPException(status_code=404, detail="Conversation not found")


@router.post("/chat/stream")
def chat_stream(req: ChatStreamRequest, request: Request) -> StreamingResponse:
    seed_fallback_if_needed()
    user = get_current_user(request)
    uid = user["id"] if user else "guest"
    doctor_id = user["doctor_id"] if user else os.getenv("DEFAULT_DOCTOR_ID", "dr-sharma")

    convs = _load_conversations(uid)
    conv = next((c for c in convs if c["id"] == req.conversation_id), None) if req.conversation_id else None
    if conv is None:
        conv = {
            "id": req.conversation_id or f"conv-{uuid.uuid4().hex[:8]}",
            "title": req.message.strip()[:48] + ("..." if len(req.message.strip()) > 48 else ""),
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "active_patient_id": req.active_patient_id,
            "messages": [],
        }
        convs.insert(0, conv)
    else:
        if not conv.get("messages"):
            conv["title"] = req.message.strip()[:48] + ("..." if len(req.message.strip()) > 48 else "")
        if req.active_patient_id:
            conv["active_patient_id"] = req.active_patient_id

    history = list(conv.get("messages", []))
    conv.setdefault("messages", []).append({"role": "user", "content": req.message})
    conv["updated_at"] = datetime.now(timezone.utc).isoformat()
    _save_conversations(uid, convs)

    active_pid = req.active_patient_id or conv.get("active_patient_id")

    # Task 1: Resolve patient (a) explicit id/name/alias, (b) active patient, (c) clarifying buttons
    resolution = resolve_patient(doctor_id, req.message, active_patient_id=active_pid)
    patient = resolution.get("patient")

    # Task 2: Automatic multi-patient extraction (split per patient; reject if ambiguous)
    multi_res = llm_client.extract_clinical_facts_multi(req.message, active_patient=patient)
    extraction_event: dict[str, Any] | None = None
    proactive_impacts: list[str] = []

    if multi_res.get("status") == "ambiguous":
        def reject_generator():
            msg = multi_res.get("reason") or "Unclear which patient these facts belong to. Please separate each patient's note."
            yield f"data: {json.dumps({'token': msg})}\n\n"
            yield f"data: {json.dumps({'done': True, 'conversation_id': conv['id'], 'title': conv['title'], 'followups': []})}\n\n"
        return StreamingResponse(reject_generator(), media_type="text/event-stream")

    if multi_res.get("status") == "ok" and multi_res.get("patients"):
        saved_names: list[str] = []
        total_facts = 0
        last_undo_token = None
        last_saved_patient = None

        is_multi = len(multi_res["patients"]) > 1
        for extracted in multi_res["patients"]:
            ident = extracted.get("patient_identity") or {}
            has_own_ident = bool((ident.get("id") or "").strip() or (ident.get("name") or "").strip())
            if is_multi and not has_own_ident:
                def reject_multi():
                    msg = "One section in your multi-patient note is missing a patient name or ID. Nothing was saved — please label each patient clearly."
                    yield f"data: {json.dumps({'token': msg})}\n\n"
                    yield f"data: {json.dumps({'done': True, 'conversation_id': conv['id'], 'title': conv['title'], 'followups': []})}\n\n"
                return StreamingResponse(reject_multi(), media_type="text/event-stream")

            fallback_pid = None if has_own_ident else (patient["id"] if patient else None)
            merged = merge_extracted_profile(
                doctor_id=doctor_id,
                extracted=extracted,
                fallback_patient_id=fallback_pid,
            )
            saved_p = merged["patient"]
            last_saved_patient = saved_p
            total_facts += merged["facts_added"]
            saved_names.append(f"{saved_p['name']} ({saved_p['id']})")
            last_undo_token = f"undo-{uuid.uuid4().hex[:8]}"
            _UNDO_STORE[last_undo_token] = merged["undo_snapshot"]

            # Retain each extracted fact into that patient's OWN bank using event date (or None -> 'date not stated')
            visit_obj = extracted.get("visit")
            event_date = visit_obj.get("date") if isinstance(visit_obj, dict) and visit_obj.get("date") else None
            for cond in extracted.get("conditions") or []:
                memory_manager.retain_extracted_fact(saved_p["id"], saved_p["name"], "condition", str(cond), event_date)
            for med in extracted.get("medicines") or []:
                m_desc = json.dumps(med) if isinstance(med, dict) else str(med)
                m_date = med.get("start_date") or med.get("stop_date") or event_date if isinstance(med, dict) else event_date
                memory_manager.retain_extracted_fact(saved_p["id"], saved_p["name"], "medication", m_desc, m_date)
            for alg in extracted.get("allergies_reactions") or []:
                memory_manager.retain_extracted_fact(saved_p["id"], saved_p["name"], "allergy_reaction", str(alg), event_date)
            if isinstance(visit_obj, dict) and any(visit_obj.get(k) for k in ("findings", "vitals", "labs", "decisions")):
                memory_manager.retain_extracted_fact(
                    saved_p["id"],
                    saved_p["name"],
                    "visit",
                    json.dumps(visit_obj),
                    event_date,
                )
            for pitem in extracted.get("pending_tests_followups") or []:
                p_date = pitem.get("due_date") or event_date if isinstance(pitem, dict) else event_date
                memory_manager.retain_extracted_fact(saved_p["id"], saved_p["name"], "pending_item", json.dumps(pitem), p_date)
            for pref in extracted.get("preferences") or []:
                memory_manager.retain_extracted_fact(saved_p["id"], saved_p["name"], "preference", str(pref), event_date)

            overdue_check = compute_overdue_and_trends(saved_p)
            for od in overdue_check.get("overdue", [])[:2]:
                proactive_impacts.append(f"{saved_p['name']}: Overdue item on file: {od['item']} (due {od.get('due_date', '?')})")
            for alg in saved_p.get("allergies", []):
                for med in extracted.get("medicines") or []:
                    m_name = med.get("name", "") if isinstance(med, dict) else str(med)
                    if m_name and m_name.split()[0].lower() in alg.lower():
                        proactive_impacts.append(f"{saved_p['name']}: Safety conflict: {m_name} matches documented allergy/reaction ({alg})")

        if not is_multi and last_saved_patient:
            patient = last_saved_patient

        extraction_event = {
            "saved_count": total_facts,
            "patient_id": last_saved_patient["id"] if last_saved_patient else "",
            "patient_name": ", ".join(saved_names),
            "undo_token": last_undo_token,
            "impacts": proactive_impacts,
        }

    # Update conversation active patient if resolved
    if patient:
        latest = _load_conversations(uid)
        for c in latest:
            if c["id"] == conv["id"]:
                c["active_patient_id"] = patient["id"]
                _save_conversations(uid, latest)
                break

    # Check if general non-patient query (style reflection, list patients, direct tool check, cross-patient overdue)
    msg_lower = req.message.lower()
    is_general_query = any(
        k in msg_lower
        for k in (
            "my style", "learned about me", "list all patients", "list patients",
            "check interaction between", "evaluate an hba1c",
            "which patients", "overdue for test", "overdue tests",
        )
    )

    all_registry_patients = load_registry(doctor_id)
    other_patient_names = [
        p["name"].lower() for p in all_registry_patients
        if patient and p["id"] != patient["id"]
    ]
    other_patient_ids = [
        p["id"].lower() for p in all_registry_patients
        if patient and p["id"] != patient["id"]
    ]

    recalled_dicts: list[dict[str, Any]] = []
    gap_flags: list[dict[str, Any]] = []
    tool_checks: list[dict[str, Any]] = []
    overdue_trends: dict[str, Any] = {}

    if patient:
        # Search Hindsight by BOTH patient ID and patient name before giving up
        by_id = memory_manager.recall_patient_context(patient_id=patient["id"], query=f"{patient['id']} {req.message}")
        by_name = memory_manager.recall_patient_context(patient_id=patient["id"], query=f"{patient['name']} {req.message}")
        seen_mem = set()
        combined = [m.to_dict() for m in list(by_id) + list(by_name)]
        for item in sorted(combined, key=lambda x: str(x.get("occurred_start") or x.get("source") or ""), reverse=True):
            txt_lower = item.get("text", "").lower()
            meta_pid = (item.get("metadata") or {}).get("patient_id")
            if meta_pid and str(meta_pid).lower() != patient["id"].lower():
                continue
            if any(other_name in txt_lower for other_name in other_patient_names):
                continue
            if any(re.search(rf"\b{re.escape(oid)}\b", txt_lower) for oid in other_patient_ids):
                continue
            key = item.get("text", "").strip()[:90].lower()
            if key and key not in seen_mem:
                seen_mem.add(key)
                recalled_dicts.append(item)

        gap_flags = detect_gaps_from_memories(recalled_dicts)
        overdue_trends = compute_overdue_and_trends(patient)
        active_meds = [
            m.get("name", "")
            for m in patient.get("medicines", [])
            if str(m.get("status", "active")).lower() != "stopped"
        ]
        for i in range(len(active_meds)):
            for j in range(i + 1, len(active_meds)):
                chk = check_interaction(active_meds[i], active_meds[j])
                if chk["has_interaction"]:
                    tool_checks.append(chk)

    doctor_memories = [
        m.to_dict()
        for m in memory_manager.recall_doctor_style(doctor_id=doctor_id, query=req.message)
    ]

    def event_generator():
        if extraction_event:
            yield f"data: {json.dumps({'extraction': extraction_event})}\n\n"

        # Explicit missing patient ID / "patient N" -> say so clearly, NEVER fall back to active patient
        if patient is None and not is_general_query and resolution.get("status") == "not_found":
            not_found_msg = f"Not found in records: {resolution.get('clarify_reason', 'That patient does not exist in your registry.')}"
            yield f"data: {json.dumps({'token': not_found_msg})}\n\n"
            latest_convs = _load_conversations(uid)
            for c in latest_convs:
                if c["id"] == conv["id"]:
                    c["messages"].append({"role": "assistant", "content": not_found_msg})
                    c["updated_at"] = datetime.now(timezone.utc).isoformat()
                    break
            _save_conversations(uid, latest_convs)
            yield f"data: {json.dumps({'done': True, 'conversation_id': conv['id'], 'title': conv['title'], 'clarify_patients': [{'id': p['id'], 'name': p['name']} for p in resolution.get('candidates', [])], 'followups': []})}\n\n"
            return

        # Task 1c / Task 5: If ambiguous or pronoun sex mismatch, ask short clarifying question with clickable buttons
        if patient is None and not is_general_query and resolution.get("candidates"):
            clarify = resolution.get("clarify_reason") or "Which patient are you asking about? Select one below:"
            yield f"data: {json.dumps({'token': clarify})}\n\n"
            latest_convs = _load_conversations(uid)
            for c in latest_convs:
                if c["id"] == conv["id"]:
                    c["messages"].append({"role": "assistant", "content": clarify})
                    c["updated_at"] = datetime.now(timezone.utc).isoformat()
                    break
            _save_conversations(uid, latest_convs)
            yield f"data: {json.dumps({'done': True, 'conversation_id': conv['id'], 'title': conv['title'], 'clarify_patients': [{'id': p['id'], 'name': p['name']} for p in resolution['candidates']], 'followups': []})}\n\n"
            return

        full_reply_parts: list[str] = []
        for token in llm_client.stream_chat_reply(
            user_message=req.message,
            history=history,
            patient=patient,
            recalled_memories=recalled_dicts,
            doctor_memories=doctor_memories,
            gap_flags=gap_flags,
            tool_checks=tool_checks,
            overdue_trends=overdue_trends,
            proactive_impacts=proactive_impacts,
            all_patients=all_registry_patients,
        ):
            full_reply_parts.append(token)
            yield f"data: {json.dumps({'token': token})}\n\n"

        full_reply = "".join(full_reply_parts).strip()
        latest_convs = _load_conversations(uid)
        for c in latest_convs:
            if c["id"] == conv["id"]:
                c["messages"].append({"role": "assistant", "content": full_reply})
                c["updated_at"] = datetime.now(timezone.utc).isoformat()
                break
        _save_conversations(uid, latest_convs)

        # Tier 2 & 5: Record audit log + learning curve metric
        tools_used = [t.get("source", "tool") for t in tool_checks]
        append_audit_log(
            doctor_id=doctor_id,
            user_email=user["email"] if user else "guest",
            patient_id=patient["id"] if patient else None,
            patient_name=patient["name"] if patient else None,
            question=req.message,
            memories_used=len(recalled_dicts),
            tools_called=tools_used,
        )
        record_interaction_metric(
            doctor_id=doctor_id,
            clarifying_needed=(patient is None and not is_general_query),
            not_found=("not found in records" in full_reply.lower()),
            memories_used=len(recalled_dicts),
        )

        yield f"data: {json.dumps({'done': True, 'conversation_id': conv['id'], 'title': conv['title'], 'active_patient': {'id': patient['id'], 'name': patient['name']} if patient else None, 'recalled_count': len(recalled_dicts), 'recalled_memories': recalled_dicts[:10], 'memory_stats': {'stored': len(recalled_dicts), 'used': min(len(recalled_dicts), 5), 'corrections_applied': len(doctor_memories)}, 'applied_preferences': [m.get('text', '')[:100] for m in doctor_memories[:2]], 'followups': llm_client.build_followup_suggestions(patient)})}\n\n"

    return StreamingResponse(event_generator(), media_type="text/event-stream")
