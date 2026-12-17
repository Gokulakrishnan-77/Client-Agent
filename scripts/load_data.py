"""
Load synthetic patient visits from data/patients.json into Hindsight memory banks
using `retain` (`ClinicMemoryManager.retain_visit`).

Usage:
    python scripts/load_data.py
    python scripts/load_data.py --patient-id p001
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))

from backend.memory import ClinicMemoryManager


def load_patients_into_memory(
    memory_manager: ClinicMemoryManager,
    patients_path: Path | None = None,
    patient_id: str | None = None,
) -> dict[str, int]:
    path = patients_path or (ROOT_DIR / "data" / "patients.json")
    patients = json.loads(path.read_text(encoding="utf-8"))

    if patient_id:
        patients = [p for p in patients if p["id"] == patient_id]

    retained_visits = 0
    for patient in patients:
        for visit in patient.get("visits", []):
            memory_manager.retain_visit(
                patient_id=patient["id"],
                patient_name=patient["name"],
                visit=visit,
            )
            retained_visits += 1

    return {"patients_loaded": len(patients), "visits_retained": retained_visits}


def main() -> None:
    parser = argparse.ArgumentParser(description="Load synthetic patient visits into Hindsight memory.")
    parser.add_argument("--patient-id", type=str, default=None, help="Load only a specific patient ID (e.g. p001)")
    args = parser.parse_args()

    mgr = ClinicMemoryManager()
    print(f"Memory mode: {mgr.mode} (URL: {mgr.base_url})")
    summary = load_patients_into_memory(mgr, patient_id=args.patient_id)
    print(f"Done: {summary['patients_loaded']} patients, {summary['visits_retained']} visits retained.")


if __name__ == "__main__":
    main()
