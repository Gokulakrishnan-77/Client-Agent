"""
Deterministic clinical reference tools for Clinic Continuity Agent.

All drug interaction checks and lab range evaluations come from local
curated JSON tables in /data — never from LLM guesses.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

DATA_DIR = Path(__file__).resolve().parent.parent / "data"


def _load_json(filename: str) -> Any:
    path = DATA_DIR / filename
    return json.loads(path.read_text(encoding="utf-8"))


def normalize_drug_name(raw: str) -> str:
    """Strip dosages, frequencies, and route words to extract base drug name."""
    cleaned = raw.lower().strip()
    # Remove common dosage/frequency tokens like 500mg, 40mg, bd, od, tds, hs, prn, sos, inhaler
    cleaned = re.sub(r"\b\d+(\.\d+)?\s*(mg|mcg|g|ml|%)\b", "", cleaned)
    cleaned = re.sub(r"\b(od|bd|tds|qid|hs|prn|sos|inhaler|tablet|capsule|er|xr|ir|sr)\b", "", cleaned)
    cleaned = re.sub(r"\([^)]*\)", "", cleaned)
    return " ".join(cleaned.split())


def check_interaction(drug_a: str, drug_b: str) -> dict[str, Any]:
    """
    Check for a known interaction between drug_a and drug_b using data/drug_interactions.json.
    """
    a_norm = normalize_drug_name(drug_a)
    b_norm = normalize_drug_name(drug_b)

    if not a_norm or not b_norm:
        return {
            "drug_a": drug_a,
            "drug_b": drug_b,
            "has_interaction": False,
            "severity": "none",
            "description": "Invalid or empty drug name provided.",
            "source": "Tool: check_interaction (data/drug_interactions.json)",
        }

    table: list[dict[str, str]] = _load_json("drug_interactions.json")
    for row in table:
        ra = row["drug_a"].lower()
        rb = row["drug_b"].lower()
        if (ra in a_norm and rb in b_norm) or (ra in b_norm and rb in a_norm):
            return {
                "drug_a": drug_a,
                "drug_b": drug_b,
                "has_interaction": True,
                "severity": row["severity"],
                "description": row["description"],
                "source": "Tool: check_interaction (data/drug_interactions.json)",
            }

    return {
        "drug_a": drug_a,
        "drug_b": drug_b,
        "has_interaction": False,
        "severity": "none",
        "description": f"No major/moderate interaction found between {drug_a} and {drug_b} in local reference table.",
        "source": "Tool: check_interaction (data/drug_interactions.json)",
    }


def _extract_number(raw: str | float | int) -> float | None:
    if isinstance(raw, (int, float)):
        return float(raw)
    match = re.search(r"[-+]?\d*\.?\d+", str(raw))
    return float(match.group(0)) if match else None


def lab_range_check(test: str, value: str | float | int) -> dict[str, Any]:
    """
    Evaluate a lab test value against data/lab_ranges.json.
    Supports HbA1c, BP, creatinine, fasting glucose, and TSH.
    """
    ranges: dict[str, dict[str, Any]] = _load_json("lab_ranges.json")
    test_norm = test.strip().lower()

    matched_key = None
    for key in ranges:
        if key.lower() == test_norm or key.lower() in test_norm or test_norm in key.lower():
            matched_key = key
            break

    source = "Tool: lab_range_check (data/lab_ranges.json)"
    if not matched_key:
        return {
            "test": test,
            "value": str(value),
            "status": "unknown",
            "abnormal": False,
            "reference": "not found in records",
            "notes": f"Test '{test}' is not in the local reference table.",
            "source": source,
        }

    spec = ranges[matched_key]

    # Special handling for Blood Pressure (e.g. "146/92 mmHg")
    if matched_key == "BP":
        bp_match = re.search(r"(\d{2,3})\s*/\s*(\d{2,3})", str(value))
        if not bp_match:
            return {
                "test": "BP",
                "value": str(value),
                "status": "unknown",
                "abnormal": False,
                "reference": spec["notes"],
                "notes": "Could not parse systolic/diastolic BP format.",
                "source": source,
            }
        sys_val = int(bp_match.group(1))
        dia_val = int(bp_match.group(2))
        if sys_val >= spec["systolic_high"] or dia_val >= spec["diastolic_high"]:
            status, abnormal = "high", True
        elif sys_val > spec["systolic_normal_max"] or dia_val > spec["diastolic_normal_max"]:
            status, abnormal = "elevated", True
        else:
            status, abnormal = "normal", False
        return {
            "test": "BP",
            "value": f"{sys_val}/{dia_val} mmHg",
            "status": status,
            "abnormal": abnormal,
            "reference": "<120/80 mmHg",
            "notes": spec["notes"],
            "source": source,
        }

    num = _extract_number(value)
    if num is None:
        return {
            "test": matched_key,
            "value": str(value),
            "status": "unknown",
            "abnormal": False,
            "reference": spec["notes"],
            "notes": "Could not parse numeric lab value.",
            "source": source,
        }

    nmin = spec.get("normal_min")
    nmax = spec.get("normal_max")
    crit = spec.get("high_critical")

    if crit is not None and num >= crit:
        status, abnormal = "critical_high", True
    elif nmax is not None and num > nmax:
        status, abnormal = "high", True
    elif nmin is not None and num < nmin:
        status, abnormal = "low", True
    else:
        status, abnormal = "normal", False

    return {
        "test": matched_key,
        "value": str(value),
        "numeric_value": num,
        "unit": spec.get("unit", ""),
        "status": status,
        "abnormal": abnormal,
        "reference": f"{nmin}-{nmax} {spec.get('unit', '')}".strip(),
        "notes": spec.get("notes", ""),
        "source": source,
    }


def detect_gaps_from_memories(recalled_memories: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """
    Scan recalled memories for:
    - Past drug reactions / allergies
    - Missed follow-ups
    - Pending tests
    - Abnormal lab values (via lab_range_check)
    Every flag includes its exact source.
    """
    flags: list[dict[str, Any]] = []
    seen_keys: set[str] = set()

    for mem in recalled_memories:
        text = mem.get("text", "")
        source = mem.get("source") or "Recalled Memory"

        # 1. Drug reactions
        for line in text.splitlines():
            lower = line.lower()
            if "adverse drug reactions" in lower or "reaction" in lower or "nausea" in lower or "cough" in lower or "bronchospasm" in lower or "intolerance" in lower:
                if "none" not in lower and "no adverse" not in lower:
                    key = f"rxn:{line.strip()[:60]}"
                    if key not in seen_keys:
                        seen_keys.add(key)
                        is_allergy = any(w in lower for w in ("allergy", "allergic", "anaphylaxis", "urticaria", "rash"))
                        is_high = is_allergy or "severe" in lower or "high-severity" in lower
                        flags.append({
                            "type": "drug_reaction",
                            "severity": "high" if is_high else "medium",
                            "title": "Allergy / Reaction" if is_allergy else "Intolerance / Adverse Effect",
                            "detail": line.strip(),
                            "source": source,
                        })

            # 2. Missed follow-ups
            if "follow-up" in lower and "missed" in lower:
                key = f"fu:{source}"
                if key not in seen_keys:
                    seen_keys.add(key)
                    flags.append({
                        "type": "missed_followup",
                        "severity": "medium",
                        "title": "Missed Follow-up",
                        "detail": line.strip(),
                        "source": source,
                    })

            # 3. Pending tests (works for both structured retain text and Hindsight extracted facts)
            if (
                ("tests ordered" in lower and "pending" in lower)
                or ("pending" in lower and any(t in lower for t in ("hba1c", "tsh", "lipid", "creatinine", "test", "panel", "peak flow")))
                or (("did not complete" in lower or "re-ordered" in lower or "repeat" in lower) and any(t in lower for t in ("hba1c", "tsh", "lipid", "creatinine", "test")) and "completed" not in lower)
            ):
                key = f"test:{line.strip()[:60]}"
                if key not in seen_keys:
                    seen_keys.add(key)
                    flags.append({
                        "type": "pending_test",
                        "severity": "medium",
                        "title": "Pending / Overdue Test",
                        "detail": line.strip(),
                        "source": source,
                    })

            # 4. Lab results check via deterministic tool
            if "lab results:" in lower:
                raw_labs = line.split(":", 1)[1].split("|")[0]
                for pair in raw_labs.split(","):
                    if ":" in pair:
                        t_name, t_val = pair.split(":", 1)
                        t_val_clean = t_val.strip()
                        if re.match(r"^20\d{2}-\d{2}-\d{2}", t_val_clean):
                            continue
                        check = lab_range_check(t_name.strip(), t_val_clean)
                        if check.get("abnormal"):
                            key = f"lab:{check['test']}:{check['value']}:{source}"
                            if key not in seen_keys:
                                seen_keys.add(key)
                                flags.append({
                                    "type": "abnormal_lab",
                                    "severity": "high" if "critical" in check["status"] else "medium",
                                    "title": f"Abnormal {check['test']} ({check['value']})",
                                    "detail": f"{check['test']} = {check['value']} (Ref: {check['reference']}, Status: {check['status']})",
                                    "source": f"{source} + {check['source']}",
                                })

            # 5. Conflicting notes
            if "conflicting note" in lower:
                key = f"conflict:{source}"
                if key not in seen_keys:
                    seen_keys.add(key)
                    flags.append({
                        "type": "conflicting_note",
                        "severity": "high",
                        "title": "Conflicting Clinical Note",
                        "detail": line.strip(),
                        "source": source,
                    })

    return flags


def guideline_lookup(topic: str) -> dict[str, Any]:
    """Look up ICMR / WHO clinical guideline summary from data/guidelines.json."""
    table: list[dict[str, str]] = _load_json("guidelines.json")
    q = topic.strip().lower()
    for row in table:
        if row["topic"].lower() in q or q in row["topic"].lower():
            return {**row, "found": True}
    return {
        "topic": topic,
        "found": False,
        "source": "Tool: guideline_lookup (data/guidelines.json)",
        "summary": "not found in records",
    }
