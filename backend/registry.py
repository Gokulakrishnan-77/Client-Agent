"""
Per-doctor Patient Registry, Patient Resolution, Conflict-Aware Profile Merging,
and Undo History for Clinic Continuity Assistant.
"""

from __future__ import annotations

import copy
import json
import re
import uuid
from datetime import date, datetime
from pathlib import Path
from typing import Any

REGISTRY_DIR = Path(__file__).resolve().parent.parent / "data" / "registries"


def _registry_path(doctor_id: str) -> Path:
    REGISTRY_DIR.mkdir(parents=True, exist_ok=True)
    safe_id = re.sub(r"[^a-zA-Z0-9_-]", "_", doctor_id or "default")
    return REGISTRY_DIR / f"{safe_id}.json"


def load_registry(doctor_id: str) -> list[dict[str, Any]]:
    path = _registry_path(doctor_id)
    if not path.exists():
        return []
    return json.loads(path.read_text(encoding="utf-8"))


def save_registry(doctor_id: str, patients: list[dict[str, Any]]) -> None:
    path = _registry_path(doctor_id)
    path.write_text(json.dumps(patients, indent=2), encoding="utf-8")


def _next_patient_id(patients: list[dict[str, Any]]) -> str:
    max_num = 0
    for p in patients:
        m = re.match(r"^p(\d+)$", str(p.get("id", "")).lower())
        if m:
            max_num = max(max_num, int(m.group(1)))
    return f"p{max_num + 1:03d}"


def _build_default_aliases(pid: str, name: str) -> list[str]:
    aliases = {pid.lower()}
    m = re.match(r"^p0*(\d+)$", pid.lower())
    if m:
        num = m.group(1)
        aliases.add(f"patient {num}")
        aliases.add(f"patient #{num}")
    parts = [part.strip() for part in name.split() if len(part.strip()) >= 2]
    if parts:
        aliases.add(name.lower())
        aliases.add(parts[0].lower())
        if len(parts) > 1:
            aliases.add(parts[-1].lower())
            aliases.add(f"mr. {parts[-1].lower()}")
            aliases.add(f"mr {parts[-1].lower()}")
            aliases.add(f"mrs. {parts[-1].lower()}")
            aliases.add(f"ms. {parts[-1].lower()}")
    return sorted(aliases)


def get_patient_by_id(doctor_id: str, patient_id: str) -> dict[str, Any] | None:
    for p in load_registry(doctor_id):
        if p["id"].lower() == patient_id.lower():
            return p
    return None


def resolve_patient(
    doctor_id: str,
    message: str,
    active_patient_id: str | None = None,
) -> dict[str, Any]:
    """
    Resolve which patient is meant in order:
      (a) Explicit id ("p001"), "patient N", name, or alias in the message.
          If an explicit ID or "patient N" is named and does NOT exist, return
          status='not_found' immediately — NEVER fall back to active_patient_id.
      (b) Active patient of the current conversation
      (c) Unclear -> return status='ambiguous' with candidate patient buttons
    """
    patients = load_registry(doctor_id)
    lower = f" {message.lower()} "

    # (a1) Explicit ID like p001
    id_match = re.search(r"\b(p\d{1,4})\b", lower)
    if id_match:
        pid = id_match.group(1)
        for p in patients:
            if p["id"].lower() == pid:
                return {"status": "resolved", "method": "explicit_id", "patient": p, "candidates": []}
        return {
            "status": "not_found",
            "method": "explicit_id_not_found",
            "patient": None,
            "missing_ref": pid,
            "clarify_reason": f"Patient {pid} is not in your registry.",
            "candidates": patients[:6],
        }

    # (a2) Explicit "patient N" (e.g. "patient 2", "patient #5")
    num_match = re.search(r"\bpatient\s*#?\s*(\d{1,3})\b", lower)
    if num_match:
        num = int(num_match.group(1))
        target_id = f"p{num:03d}"
        for p in patients:
            if p["id"].lower() == target_id:
                return {"status": "resolved", "method": "patient_number", "patient": p, "candidates": []}
        return {
            "status": "not_found",
            "method": "patient_number_not_found",
            "patient": None,
            "missing_ref": f"Patient {num} ({target_id})",
            "clarify_reason": f"Patient {num} ({target_id}) is not in your registry.",
            "candidates": patients[:6],
        }

    if not patients:
        return {"status": "none", "patient": None, "candidates": []}

    # Exact full name or alias match (longest match first to avoid partial collisions)
    scored_matches: list[tuple[int, dict[str, Any]]] = []
    for p in patients:
        all_names = [p.get("name", "")] + list(p.get("aliases", []))
        best_len = 0
        for alias in all_names:
            a = alias.strip().lower()
            if len(a) < 3:
                continue
            if re.search(rf"(?<![a-z0-9]){re.escape(a)}(?![a-z0-9])", lower):
                best_len = max(best_len, len(a))
        if best_len > 0:
            scored_matches.append((best_len, p))

    if len(scored_matches) == 1:
        return {"status": "resolved", "method": "name_or_alias", "patient": scored_matches[0][1], "candidates": []}
    if len(scored_matches) > 1:
        scored_matches.sort(key=lambda x: x[0], reverse=True)
        if scored_matches[0][0] > scored_matches[1][0]:
            return {"status": "resolved", "method": "name_or_alias", "patient": scored_matches[0][1], "candidates": []}
        return {
            "status": "ambiguous",
            "method": "multiple_matches",
            "patient": None,
            "candidates": [m[1] for m in scored_matches[:5]],
        }

    # (b) Active patient in current conversation (resolve pronouns: he, she, his, her, the patient)
    if active_patient_id:
        active = next((p for p in patients if p["id"] == active_patient_id), None)
        if active:
            p_sex = str(active.get("sex") or active.get("gender") or "").strip().lower()
            asks_she = bool(re.search(r"\b(she|her|hers)\b", lower))
            asks_he = bool(re.search(r"\b(he|him|his)\b", lower))
            if (asks_she and p_sex == "male") or (asks_he and p_sex == "female"):
                return {
                    "status": "ambiguous",
                    "method": "pronoun_sex_mismatch",
                    "patient": None,
                    "clarify_reason": f"The active patient is {active['name']} ({active.get('sex')}), which does not match the pronoun used. Which patient do you mean?",
                    "candidates": patients[:6],
                }
            return {"status": "resolved", "method": "active_patient", "patient": active, "candidates": []}

    # (c) Unclear -> ask clarifying question with clickable patient buttons
    return {
        "status": "ambiguous",
        "method": "no_active_patient",
        "patient": None,
        "candidates": patients[:6],
    }


def merge_extracted_profile(
    doctor_id: str,
    extracted: dict[str, Any],
    fallback_patient_id: str | None = None,
) -> dict[str, Any]:
    """
    Create or update a patient's structured profile in the doctor's registry,
    handling conflicts (e.g. stopped medicines) without duplicating records.
    Returns {patient, facts_added, undo_snapshot}.
    """
    patients = load_registry(doctor_id)
    prev_snapshot = copy.deepcopy(patients)

    ident = extracted.get("patient_identity") or {}
    raw_name = (ident.get("name") or "").strip()
    raw_id = (ident.get("id") or fallback_patient_id or "").strip()

    target: dict[str, Any] | None = None
    if raw_id:
        target = next((p for p in patients if p["id"].lower() == raw_id.lower()), None)
    if target is None and raw_name:
        target = next((p for p in patients if p["name"].lower() == raw_name.lower()), None)

    facts_count = 0
    if target is None:
        pid = raw_id if re.match(r"^p\d+$", raw_id.lower()) else _next_patient_id(patients)
        name = raw_name or f"Patient {pid.upper()}"
        target = {
            "id": pid,
            "name": name,
            "aliases": _build_default_aliases(pid, name),
            "age": ident.get("age"),
            "sex": ident.get("sex") or ident.get("gender"),
            "conditions": [],
            "medicines": [],
            "allergies": [],
            "visits": [],
            "pending_items": [],
            "preferences": [],
            "safety_notes": [],
            "adherence_problems": [],
        }
        patients.append(target)
        facts_count += 1
    else:
        if ident.get("age") and not target.get("age"):
            target["age"] = ident["age"]
            facts_count += 1
        if (ident.get("sex") or ident.get("gender")) and not target.get("sex"):
            target["sex"] = ident.get("sex") or ident.get("gender")
            facts_count += 1

    for alias in ident.get("aliases") or []:
        a = str(alias).strip().lower()
        if a and a not in target["aliases"]:
            target["aliases"].append(a)

    # Conditions (deduplicated)
    for cond in extracted.get("conditions") or []:
        c = str(cond).strip()
        if c and c.lower() not in {x.lower() for x in target["conditions"]}:
            target["conditions"].append(c)
            facts_count += 1

    # Medicines (conflict-aware: update status/stop_date/reason if already listed)
    for med in extracted.get("medicines") or []:
        if isinstance(med, str):
            med = {"name": med, "status": "active"}
        m_name = (med.get("name") or "").strip()
        if not m_name:
            continue
        m_key = m_name.split()[0].lower()
        existing = next(
            (m for m in target["medicines"] if m.get("name", "").split()[0].lower() == m_key),
            None,
        )
        if existing:
            changed = False
            for field in ("dose", "status", "start_date", "stop_date", "reason"):
                if med.get(field) and med.get(field) != existing.get(field):
                    existing[field] = med[field]
                    changed = True
            if changed:
                facts_count += 1
        else:
            target["medicines"].append({
                "name": m_name,
                "dose": med.get("dose") or "",
                "status": med.get("status") or "active",
                "start_date": med.get("start_date") or "",
                "stop_date": med.get("stop_date") or "",
                "reason": med.get("reason") or "",
            })
            facts_count += 1

    # Allergies & reactions
    for alg in extracted.get("allergies_reactions") or []:
        a = str(alg).strip()
        if a and a.lower() not in {x.lower() for x in target["allergies"]}:
            target["allergies"].append(a)
            facts_count += 1

    # Visit record (use event date from record, or 'date not stated' instead of today's paste date)
    visit = extracted.get("visit")
    if isinstance(visit, dict) and any(visit.get(k) for k in ("findings", "vitals", "labs", "decisions")):
        v_date = visit.get("date") or "date not stated"
        target["visits"].append({
            "id": f"v-{uuid.uuid4().hex[:6]}",
            "date": v_date,
            "findings": visit.get("findings") or "",
            "vitals": visit.get("vitals") or {},
            "labs": visit.get("labs") or {},
            "decisions": visit.get("decisions") or "",
        })
        facts_count += 1

    # Pending tests / follow-ups (update status if matching item exists)
    for item in extracted.get("pending_tests_followups") or []:
        if isinstance(item, str):
            item = {"item": item, "status": "pending", "due_date": ""}
        i_name = (item.get("item") or "").strip()
        if not i_name:
            continue
        existing_p = next(
            (x for x in target["pending_items"] if x.get("item", "").lower() == i_name.lower()),
            None,
        )
        if existing_p:
            if item.get("status") and item["status"] != existing_p.get("status"):
                existing_p["status"] = item["status"]
                facts_count += 1
            if item.get("due_date"):
                existing_p["due_date"] = item["due_date"]
        else:
            target["pending_items"].append({
                "item": i_name,
                "due_date": item.get("due_date") or "",
                "status": item.get("status") or "pending",
            })
            facts_count += 1

    # Preferences, safety notes, adherence
    for field_src, field_dst in (
        ("preferences", "preferences"),
        ("safety_notes", "safety_notes"),
        ("adherence_problems", "adherence_problems"),
    ):
        for val in extracted.get(field_src) or []:
            s = str(val).strip()
            if s and s.lower() not in {x.lower() for x in target[field_dst]}:
                target[field_dst].append(s)
                facts_count += 1

    save_registry(doctor_id, patients)
    return {
        "patient": target,
        "facts_added": max(facts_count, 1) if extracted else 0,
        "undo_snapshot": prev_snapshot,
    }


def compute_overdue_and_trends(patient: dict[str, Any]) -> dict[str, Any]:
    """Calculate overdue pending items against today's date and extract lab/vital trends."""
    today = date.today()
    overdue: list[dict[str, Any]] = []
    pending: list[dict[str, Any]] = []

    for item in patient.get("pending_items", []):
        if str(item.get("status", "pending")).lower() in ("completed", "done", "cancelled"):
            continue
        due_str = item.get("due_date") or ""
        is_overdue = False
        if due_str:
            try:
                due_dt = datetime.strptime(due_str[:10], "%Y-%m-%d").date()
                is_overdue = due_dt < today
            except ValueError:
                pass
        entry = {**item, "overdue": is_overdue}
        if is_overdue:
            overdue.append(entry)
        else:
            pending.append(entry)

    # Collect lab/vital series across visits
    trends: dict[str, list[str]] = {}
    for v in patient.get("visits", []):
        v_date = v.get("date", "unknown")
        for store_key in ("vitals", "labs"):
            metrics = v.get(store_key) or {}
            if isinstance(metrics, dict):
                for k, val in metrics.items():
                    trends.setdefault(k, []).append(f"{val} ({v_date})")

    return {"overdue": overdue, "pending": pending, "trends": trends}
