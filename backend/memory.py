"""
Hindsight Memory Manager for Clinic Continuity Agent.

Uses `hindsight_client.Hindsight` (`create_bank`, `retain`, `recall`, `reflect`)
with one isolated memory bank per patient (`patient-<id>`) and one bank per
doctor (`doctor-<id>`) for clinical style and corrections.

If HINDSIGHT_API_KEY is not configured (e.g., offline unit tests or initial
local setup), falls back to a deterministic in-memory store with the exact same
interface and marks `mode="local_fallback"` so the UI and callers know.
"""

from __future__ import annotations

import logging
import os
import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from dotenv import load_dotenv
from hindsight_client import Hindsight

load_dotenv()

logger = logging.getLogger(__name__)


def parse_to_iso_date(raw_date: str | None) -> str | None:
    """Parse YYYY-MM-DD or '9 Apr 2026' into YYYY-MM-DD; return None if not a valid date."""
    if not raw_date:
        return None
    s = str(raw_date).strip()
    if not s or s.lower() == "date not stated":
        return None
    m = re.search(r"(20\d{2}-\d{2}-\d{2})", s)
    if m:
        return m.group(1)
    for fmt in ("%d %b %Y", "%d %B %Y", "%d-%m-%Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(s, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return None


def format_display_date(raw_date: str | None) -> str:
    """Format YYYY-MM-DD as '9 Apr 2026', or 'date not stated' if missing."""
    if not raw_date:
        return "date not stated"
    s = str(raw_date).strip()
    if not s or s.lower() == "date not stated":
        return "date not stated"
    m = re.search(r"(20\d{2}-\d{2}-\d{2})", s)
    if m:
        try:
            dt = datetime.strptime(m.group(1), "%Y-%m-%d")
            return f"{dt.day} {dt.strftime('%b %Y')}"
        except ValueError:
            pass
    return s


def clean_memory_text(raw: str) -> str:
    """
    Strip internal Hindsight formatting fragments such as '| Where:', '| Involving:',
    '| When:', '[visit (...)]', and '(patient p001)' from user-visible text.
    """
    if not raw:
        return ""
    text = str(raw)
    # Remove structured retain prefix like "[visit] Patient p001 (Name) | Date: 2026-04-09 | "
    text = re.sub(r"^\[[^\]]+\]\s*Patient\s+p\d+\s*\([^)]*\)\s*\|\s*Date:\s*[^|]+\|\s*", "", text, flags=re.IGNORECASE)
    # Remove Hindsight metadata tails like "| When: ... | Where: ... | Involving: ..."
    text = re.sub(r"\s*\|\s*(When|Where|Involving)\s*:.*$", "", text, flags=re.IGNORECASE)
    # Remove inline "(patient p001)" or "[visit (2026-12-17)]"
    text = re.sub(r"\(patient\s+p\d+\)", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\[[a-z_]+\s*\([^)]*\)\]", "", text, flags=re.IGNORECASE)
    # Remove raw ISO paste dates if followed by nothing else, or format nicely
    text = re.sub(r"\s+", " ", text).strip()
    return text


@dataclass
class RecalledMemory:
    """Normalized memory item returned to callers and displayed in the UI."""

    id: str
    text: str
    type: str = "experience"
    source: str = "unknown"
    occurred_start: str | None = None
    context: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
    tags: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "text": self.text,
            "type": self.type,
            "source": self.source,
            "occurred_start": self.occurred_start,
            "context": self.context,
            "metadata": self.metadata,
            "tags": self.tags,
        }


class LocalMemoryFallback:
    """
    Lightweight in-memory fallback used ONLY when Hindsight credentials are absent
    or in isolated unit tests. Supports retain, recall, and reflect semantics.
    """

    def __init__(self) -> None:
        self._banks: dict[str, dict[str, Any]] = {}
        self._items: dict[str, list[dict[str, Any]]] = {}

    def create_bank(self, bank_id: str, name: str | None = None, mission: str | None = None) -> None:
        if bank_id not in self._banks:
            self._banks[bank_id] = {"name": name or bank_id, "mission": mission or ""}
            self._items.setdefault(bank_id, [])

    def retain(
        self,
        bank_id: str,
        content: str,
        timestamp: str | None = None,
        context: str | None = None,
        metadata: dict[str, str] | None = None,
        tags: list[str] | None = None,
    ) -> dict[str, Any]:
        self.create_bank(bank_id)
        item = {
            "id": f"mem-{uuid.uuid4().hex[:8]}",
            "text": content,
            "type": "experience",
            "occurred_start": timestamp,
            "context": context,
            "metadata": metadata or {},
            "tags": tags or [],
        }
        self._items[bank_id].append(item)
        return {"id": item["id"], "bank_id": bank_id}

    def recall(self, bank_id: str, query: str, max_tokens: int = 2048) -> list[RecalledMemory]:
        items = self._items.get(bank_id, [])
        if not items:
            return []

        query_terms = {t.strip(".,?!").lower() for t in query.split() if len(t.strip(".,?!")) > 2}

        def score(item: dict[str, Any]) -> tuple[int, str]:
            text_lower = item["text"].lower()
            overlap = sum(1 for term in query_terms if term in text_lower)
            ts = item.get("occurred_start") or ""
            return (overlap, ts)

        ranked = sorted(items, key=score, reverse=True)
        # Keep all items up to a reasonable cap so clinical context isn't dropped
        results: list[RecalledMemory] = []
        for item in ranked[:15]:
            meta = item.get("metadata") or {}
            source = meta.get("source") or meta.get("visit_date") or item.get("occurred_start") or "visit-record"
            results.append(
                RecalledMemory(
                    id=item["id"],
                    text=item["text"],
                    type=item.get("type", "experience"),
                    source=source,
                    occurred_start=item.get("occurred_start"),
                    context=item.get("context"),
                    metadata=meta,
                    tags=item.get("tags") or [],
                )
            )
        return results

    def reflect(self, bank_id: str, query: str) -> dict[str, Any]:
        recalled = self.recall(bank_id, query)
        if not recalled:
            return {"text": "No prior memories found in this bank.", "based_on": []}
        summary_lines = [f"- [{m.source}] {m.text}" for m in recalled[:6]]
        return {
            "text": "Synthesized from retained records:\n" + "\n".join(summary_lines),
            "based_on": [m.to_dict() for m in recalled[:6]],
        }


class ClinicMemoryManager:
    """
    Manages Hindsight memory banks for patients (`patient-<id>`) and doctors (`doctor-<id>`).
    """

    def __init__(
        self,
        base_url: str | None = None,
        api_key: str | None = None,
        use_fallback: bool | None = None,
    ) -> None:
        self.base_url = (base_url or os.getenv("HINDSIGHT_URL") or "https://api.hindsight.vectorize.io").strip()
        self.api_key = (api_key or os.getenv("HINDSIGHT_API_KEY") or "").strip()

        is_placeholder = self.api_key in ("", "your_hindsight_api_key_here", "placeholder")
        if use_fallback is True or (use_fallback is None and is_placeholder):
            self.mode = "local_fallback"
            self._client = None
            self._fallback = LocalMemoryFallback()
            logger.info("ClinicMemoryManager running in local_fallback mode (no HINDSIGHT_API_KEY set).")
        else:
            self.mode = "hindsight"
            self._client = Hindsight(base_url=self.base_url, api_key=self.api_key or None)
            self._fallback = LocalMemoryFallback()
            logger.info("ClinicMemoryManager connected to Hindsight at %s", self.base_url)

        self._known_banks: set[str] = set()
        self.last_error: str | None = None

    def _hindsight_client(self) -> Hindsight:
        """Create a thread-safe Hindsight client bound to the current thread's event loop."""
        return Hindsight(base_url=self.base_url, api_key=self.api_key or None)

    @staticmethod
    def patient_bank_id(patient_id: str) -> str:
        return f"patient-{patient_id}" if not patient_id.startswith("patient-") else patient_id

    @staticmethod
    def doctor_bank_id(doctor_id: str) -> str:
        return f"doctor-{doctor_id}" if not doctor_id.startswith("doctor-") else doctor_id

    def ensure_patient_bank(self, patient_id: str, patient_name: str | None = None) -> str:
        bank_id = self.patient_bank_id(patient_id)
        if bank_id in self._known_banks:
            return bank_id

        name = f"Patient {patient_name or patient_id}"
        mission = (
            "Retain longitudinal clinical facts for this patient: complaints, diagnoses, "
            "medications, adverse drug reactions, ordered tests, lab results, follow-up plans, "
            "and patient preferences, with exact visit dates."
        )
        if self.mode == "hindsight" and self._client is not None:
            try:
                self._hindsight_client().create_bank(bank_id=bank_id, name=name, mission=mission)
            except Exception as exc:
                self.last_error = f"create_bank({bank_id}): {exc}"
                logger.warning("create_bank(%s) failed or already exists: %s", bank_id, exc)
        else:
            self._fallback.create_bank(bank_id=bank_id, name=name, mission=mission)

        self._known_banks.add(bank_id)
        return bank_id

    def delete_patient_bank(self, patient_id: str) -> None:
        """Delete a patient's Hindsight bank and clear fallback items."""
        bank_id = self.patient_bank_id(patient_id)
        self._known_banks.discard(bank_id)
        self._fallback._items.pop(bank_id, None)
        self._fallback._banks.pop(bank_id, None)
        if self.mode == "hindsight" and self._client is not None:
            try:
                self._hindsight_client().delete_bank(bank_id=bank_id)
            except Exception as exc:
                self.last_error = f"delete_bank({bank_id}): {exc}"
                logger.warning("delete_bank(%s) failed or bank absent: %s", bank_id, exc)

    def ensure_doctor_bank(self, doctor_id: str) -> str:
        bank_id = self.doctor_bank_id(doctor_id)
        if bank_id in self._known_banks:
            return bank_id

        name = f"Doctor {doctor_id} Preferences"
        mission = (
            "Retain doctor note formatting preferences, clinical documentation style, "
            "and explicit corrections made to AI suggestions."
        )
        if self.mode == "hindsight" and self._client is not None:
            try:
                self._hindsight_client().create_bank(bank_id=bank_id, name=name, mission=mission)
            except Exception as exc:
                self.last_error = f"create_bank({bank_id}): {exc}"
                logger.warning("create_bank(%s) failed or already exists: %s", bank_id, exc)
        else:
            self._fallback.create_bank(bank_id=bank_id, name=name, mission=mission)

        self._known_banks.add(bank_id)
        return bank_id

    def retain_visit(
        self,
        patient_id: str,
        visit: dict[str, Any],
        patient_name: str | None = None,
    ) -> dict[str, Any]:
        """
        Retain a clinical visit's facts into the patient's Hindsight bank.
        Formats each clinical dimension clearly with visit date and source.
        """
        bank_id = self.ensure_patient_bank(patient_id, patient_name=patient_name)
        visit_date = visit.get("visit_date") or datetime.now(timezone.utc).date().isoformat()
        timestamp = visit_date if "T" in visit_date else f"{visit_date}T09:00:00Z"
        source_label = visit.get("source") or f"Visit {visit_date}"

        parts = [f"Visit Date: {visit_date} (Source: {source_label})"]
        if visit.get("complaints"):
            parts.append(f"Chief Complaints: {', '.join(visit['complaints']) if isinstance(visit['complaints'], list) else visit['complaints']}")
        if visit.get("diagnosis"):
            parts.append(f"Assessment/Diagnosis: {visit['diagnosis']}")
        if visit.get("medicines"):
            meds = visit["medicines"]
            med_str = ", ".join(meds) if isinstance(meds, list) else str(meds)
            parts.append(f"Medications: {med_str}")
        if visit.get("reactions"):
            rxns = visit["reactions"]
            rxn_str = ", ".join(rxns) if isinstance(rxns, list) else str(rxns)
            parts.append(f"Adverse Drug Reactions / Allergies: {rxn_str}")
        if visit.get("labs"):
            labs = visit["labs"]
            if isinstance(labs, dict):
                lab_str = ", ".join(f"{k}: {v}" for k, v in labs.items())
            else:
                lab_str = str(labs)
            parts.append(f"Lab Results: {lab_str}")
        if visit.get("tests_ordered"):
            tests = visit["tests_ordered"]
            if isinstance(tests, list):
                t_strs = []
                for t in tests:
                    if isinstance(t, dict):
                        t_strs.append(f"{t.get('name')} (status: {t.get('status', 'ordered')})")
                    else:
                        t_strs.append(str(t))
                parts.append(f"Tests Ordered: {', '.join(t_strs)}")
            else:
                parts.append(f"Tests Ordered: {tests}")
        if visit.get("follow_up"):
            fu = visit["follow_up"]
            if isinstance(fu, dict):
                parts.append(f"Follow-up Plan: due {fu.get('due_date', 'unspecified')} (status: {fu.get('status', 'scheduled')}) - {fu.get('notes', '')}")
            else:
                parts.append(f"Follow-up Plan: {fu}")
        if visit.get("preferences"):
            prefs = visit["preferences"]
            pref_str = ", ".join(prefs) if isinstance(prefs, list) else str(prefs)
            parts.append(f"Patient Preferences: {pref_str}")
        if visit.get("notes"):
            parts.append(f"Clinical Notes: {visit['notes']}")

        content = "\n".join(parts)
        metadata = {
            "patient_id": str(patient_id),
            "visit_date": str(visit_date),
            "source": str(source_label),
            "record_type": "clinic_visit",
        }
        tags = ["clinic-visit", f"date:{visit_date}"]

        if self.mode == "hindsight" and self._client is not None:
            try:
                resp = self._hindsight_client().retain(
                    bank_id=bank_id,
                    content=content,
                    timestamp=timestamp,
                    context="clinic-visit",
                    metadata=metadata,
                    tags=tags,
                )
                return {"status": "retained", "mode": "hindsight", "bank_id": bank_id, "visit_date": visit_date, "response": str(resp)}
            except Exception as exc:
                self.last_error = f"retain_visit({bank_id}): {exc}"
                logger.warning("Hindsight retain_visit failed for %s, storing in local fallback: %s", bank_id, exc)

        resp = self._fallback.retain(
            bank_id=bank_id,
            content=content,
            timestamp=timestamp,
            context="clinic-visit",
            metadata=metadata,
            tags=tags,
        )
        return {"status": "retained", "mode": "local_fallback", "bank_id": bank_id, "visit_date": visit_date, "response": resp}

    def recall_patient_context(
        self,
        patient_id: str,
        query: str = "complaints diagnosis medications drug reactions pending tests follow-ups labs preferences",
        max_tokens: int = 2048,
    ) -> list[RecalledMemory]:
        """Recall relevant patient memories from `patient-<id>`."""
        bank_id = self.ensure_patient_bank(patient_id)
        if self.mode == "hindsight" and self._client is not None:
            try:
                resp = self._hindsight_client().recall(bank_id=bank_id, query=query, max_tokens=max_tokens, budget="mid")
                results: list[RecalledMemory] = []
                target_pid_norm = patient_id.lower().removeprefix("patient-")
                for item in getattr(resp, "results", []) or []:
                    meta = getattr(item, "metadata", None) or {}
                    meta_pid = str(meta.get("patient_id") or "").lower().removeprefix("patient-")
                    if meta_pid and meta_pid != target_pid_norm:
                        continue
                    raw_text = str(getattr(item, "text", ""))
                    other_ids = [pid.lower() for pid in re.findall(r"\b(p\d{3,4})\b", raw_text, flags=re.IGNORECASE)]
                    if any(oid != target_pid_norm for oid in other_ids):
                        continue

                    occurred = getattr(item, "occurred_start", None)
                    occurred_str = occurred.isoformat() if hasattr(occurred, "isoformat") else (str(occurred) if occurred else None)
                    if meta.get("visit_date") == "date not stated" or "date not stated" in raw_text.lower():
                        disp_date = "date not stated"
                    else:
                        raw_source = meta.get("visit_date") or (occurred_str[:10] if occurred_str else None) or meta.get("source")
                        disp_date = format_display_date(raw_source)
                    cleaned_txt = clean_memory_text(raw_text)
                    results.append(
                        RecalledMemory(
                            id=str(getattr(item, "id", "")),
                            text=cleaned_txt,
                            type=str(getattr(item, "type", "experience")),
                            source=f"Visit {disp_date}" if disp_date != "date not stated" else "date not stated",
                            occurred_start=disp_date,
                            context=getattr(item, "context", None),
                            metadata=meta,
                            tags=list(getattr(item, "tags", None) or []),
                        )
                    )
                return results
            except Exception as exc:
                self.last_error = f"recall({bank_id}): {exc}"
                logger.error("Hindsight recall failed for %s: %s", bank_id, exc)
                return []

        raw_list = self._fallback.recall(bank_id=bank_id, query=query, max_tokens=max_tokens)
        for m in raw_list:
            m.text = clean_memory_text(m.text)
            disp = format_display_date(m.occurred_start or m.source)
            m.occurred_start = disp
            m.source = f"Visit {disp}" if disp != "date not stated" else "date not stated"
        return raw_list

    def reflect_patient_summary(self, patient_id: str, query: str) -> dict[str, Any]:
        """Run Hindsight `reflect` over a patient's bank to synthesize continuity insights."""
        bank_id = self.patient_bank_id(patient_id)
        if self.mode == "hindsight" and self._client is not None:
            try:
                resp = self._hindsight_client().reflect(bank_id=bank_id, query=query, budget="low", include_facts=True)
                return {
                    "text": getattr(resp, "text", ""),
                    "based_on": getattr(resp, "based_on", None) or [],
                    "mode": "hindsight",
                }
            except Exception as exc:
                self.last_error = f"reflect({bank_id}): {exc}"
                logger.error("Hindsight reflect failed for %s: %s", bank_id, exc)
                return {"text": "", "based_on": [], "mode": "hindsight", "error": str(exc)}

        res = self._fallback.reflect(bank_id=bank_id, query=query)
        res["mode"] = "local_fallback"
        return res

    def retain_doctor_correction(
        self,
        doctor_id: str,
        original_suggestion: str,
        corrected_text: str,
        context_note: str = "",
        category: str = "clinical_style",
    ) -> dict[str, Any]:
        """Retain a doctor's edit or rejection in `doctor-<id>` so future suggestions adapt."""
        bank_id = self.ensure_doctor_bank(doctor_id)
        now_iso = datetime.now(timezone.utc).isoformat()
        content = (
            f"Doctor Correction ({category}) on {now_iso[:10]}:\n"
            f"Context: {context_note or 'Consultation note / clinical suggestion'}\n"
            f"Original AI Suggestion: {original_suggestion}\n"
            f"Doctor Preferred / Corrected Version: {corrected_text}"
        )
        metadata = {
            "doctor_id": str(doctor_id),
            "category": str(category),
            "source": f"Doctor Correction ({now_iso[:10]})",
            "record_type": "doctor_correction",
        }
        tags = ["doctor-correction", category]

        if self.mode == "hindsight" and self._client is not None:
            try:
                resp = self._hindsight_client().retain(
                    bank_id=bank_id,
                    content=content,
                    timestamp=now_iso,
                    context="doctor-correction",
                    metadata=metadata,
                    tags=tags,
                )
                return {"status": "retained", "mode": "hindsight", "bank_id": bank_id, "response": str(resp)}
            except Exception as exc:
                self.last_error = f"retain_doctor_correction({bank_id}): {exc}"
                logger.warning("Hindsight retain_doctor_correction failed for %s, storing in local fallback: %s", bank_id, exc)

        resp = self._fallback.retain(
            bank_id=bank_id,
            content=content,
            timestamp=now_iso,
            context="doctor-correction",
            metadata=metadata,
            tags=tags,
        )
        return {"status": "retained", "mode": "local_fallback", "bank_id": bank_id, "response": resp}

    def recall_doctor_style(
        self,
        doctor_id: str,
        query: str = "doctor documentation style preferences corrections medications formatting",
    ) -> list[RecalledMemory]:
        """Recall doctor style preferences and past corrections from `doctor-<id>`."""
        bank_id = self.ensure_doctor_bank(doctor_id)
        if self.mode == "hindsight" and self._client is not None:
            try:
                resp = self._hindsight_client().recall(bank_id=bank_id, query=query, max_tokens=1024, budget="low")
                results: list[RecalledMemory] = []
                for item in getattr(resp, "results", []) or []:
                    meta = getattr(item, "metadata", None) or {}
                    source = meta.get("source") or "Doctor Preference Bank"
                    results.append(
                        RecalledMemory(
                            id=str(getattr(item, "id", "")),
                            text=str(getattr(item, "text", "")),
                            type=str(getattr(item, "type", "experience")),
                            source=str(source),
                            context=getattr(item, "context", None),
                            metadata=meta,
                            tags=list(getattr(item, "tags", None) or []),
                        )
                    )
                return results
            except Exception as exc:
                self.last_error = f"recall_doctor_style({bank_id}): {exc}"
                logger.error("Hindsight recall failed for %s: %s", bank_id, exc)
                return []

        return self._fallback.recall(bank_id=bank_id, query=query, max_tokens=1024)

    def retain_extracted_fact(
        self,
        patient_id: str,
        patient_name: str,
        fact_type: str,
        fact_text: str,
        fact_date: str | None = None,
    ) -> dict[str, Any]:
        """Retain an individual extracted clinical fact using the real event date (or 'date not stated')."""
        bank_id = self.ensure_patient_bank(patient_id, patient_name=patient_name)
        iso_date = parse_to_iso_date(fact_date)
        d_str = iso_date if iso_date else "date not stated"
        disp_date = format_display_date(d_str)
        ts = f"{iso_date}T09:00:00Z" if iso_date else None
        content = f"{fact_text} (Date: {disp_date})"
        metadata = {
            "patient_id": str(patient_id),
            "fact_type": str(fact_type),
            "visit_date": d_str,
            "source": f"Visit {disp_date}" if disp_date != "date not stated" else "date not stated",
        }
        tags = ["extracted-fact", fact_type, f"patient:{patient_id}"]

        if self.mode == "hindsight" and self._client is not None:
            try:
                kwargs: dict[str, Any] = {
                    "bank_id": bank_id,
                    "content": content,
                    "context": fact_type,
                    "metadata": metadata,
                    "tags": tags,
                }
                if ts:
                    kwargs["timestamp"] = ts
                resp = self._hindsight_client().retain(**kwargs)
                return {"status": "retained", "mode": "hindsight", "bank_id": bank_id, "response": str(resp)}
            except Exception as exc:
                self.last_error = f"retain_extracted_fact({bank_id}): {exc}"
                logger.warning("Hindsight retain_extracted_fact failed for %s, storing in local fallback: %s", bank_id, exc)

        resp = self._fallback.retain(
            bank_id=bank_id,
            content=content,
            timestamp=ts,
            context=fact_type,
            metadata=metadata,
            tags=tags,
        )
        return {"status": "retained", "mode": "local_fallback", "bank_id": bank_id, "response": resp}

    def reflect_doctor_style(
        self,
        doctor_id: str,
        query: str = "What have you learned about this doctor's clinical style, preferred drugs, note format, and answer length?",
    ) -> dict[str, Any]:
        """Run Hindsight `reflect` on `doctor-<id>` to summarize learned preferences."""
        bank_id = self.ensure_doctor_bank(doctor_id)
        if self.mode == "hindsight" and self._client is not None:
            try:
                resp = self._hindsight_client().reflect(bank_id=bank_id, query=query, budget="low", include_facts=True)
                return {
                    "text": getattr(resp, "text", "") or "No doctor preferences learned yet.",
                    "based_on": getattr(resp, "based_on", None) or [],
                    "mode": "hindsight",
                }
            except Exception as exc:
                self.last_error = f"reflect_doctor_style({bank_id}): {exc}"
                logger.error("Hindsight doctor reflect failed for %s: %s", bank_id, exc)
                return {"text": "No doctor preferences learned yet.", "based_on": [], "mode": "hindsight"}

        res = self._fallback.reflect(bank_id=bank_id, query=query)
        res["mode"] = "local_fallback"
        return res
