# Clinic Continuity Assistant

An AI clinical continuity assistant for doctors built for **Hack with Hyderabad 4.0**, powered by **Hindsight longitudinal memory** (Vectorize) and **Groq** (`openai/gpt-oss-120b` with `qwen/qwen3-32b` fallback).

---

## Architecture

```
+-----------------------------------------------------------------------+
|              React + Vite Black & Blue UI (/frontend)                 |
|  [Chat + Voice]  [Memory Lens Modal]  [Right Memory & Timeline Panel] |
|  [Today's Worklist]  [Learning Curve (Recharts)]  [15Q Scorecard]     |
|  [Audit Log]  [Demo Mode]  [Login / Signup (httpOnly JWT)]            |
+-----------------------------------+-----------------------------------+
                                    | HTTP / SSE (/api/*)
+-----------------------------------v-----------------------------------+
|                      FastAPI Backend (/backend)                       |
|  routes.py ---> ClinicMemoryManager (memory.py)                       |
|            |       |-- patient-<id> banks (retain/recall/reflect)     |
|            |       |-- doctor-<id> bank (style, feedback, reflect)    |
|            |       +-- clinic-insights bank (cross-patient patterns)  |
|            +--> Patient Registry & Resolution (registry.py)           |
|            +--> ClinicLLM (llm.py): extraction, snapshot, streaming   |
|            +--> Clinical Ops (clinical_ops.py): worklist, eval, audit |
|            +--> Reference Tools (tools.py):                           |
|                    |-- check_interaction() -> drug_interactions.json  |
|                    |-- lab_range_check()   -> lab_ranges.json         |
|                    +-- guideline_lookup()  -> guidelines.json         |
+-----------------------------------------------------------------------+
```

---

## How Hindsight Memory Is Used

1. **Three Bank Types**:
   - **Per-Patient Banks (`patient-<id>`)**: Isolated longitudinal clinical memory per patient (complaints, medicines with start/stop dates, allergies/reactions, visits, pending tests, preferences).
   - **Per-Doctor Bank (`doctor-<id>`)**: Captures 👍/👎 feedback, `"Correct this"` edits, and formatting/prescribing preferences.
   - **Clinic-Wide Bank (`clinic-insights`)**: Stores aggregated, non-identifying patterns across patients (e.g., overdue HbA1c counts, missed follow-up counts).
2. **`retain`**: Every pasted record, clinical note, or extracted fact is stored via `client.retain(...)` with `patient_id`, `date`, and `fact_type`.
3. **`recall`**: Before answering, the agent resolves the patient (`id`, name, alias, or active conversation patient) and recalls from `patient-<id>` (searching by both ID and name) plus `doctor-<id>`.
4. **`reflect`**: Used in the **"What I've Learned"** panel (`GET /api/doctor/learned`) to synthesize doctor style preferences and patient patterns on demand.
5. **Doctor Feedback Loop**: Thumbs up/down and `"Correct this"` retain preferences into `doctor-<id>`, and subsequent replies show `"Applied your earlier preference"`.
6. **Memory Lens (`POST /api/chat/compare`)**: Runs the same question *Without memory (generic)* vs *With Hindsight memory (personalized)* side by side and highlights memory-only facts with source dates.

---

## Setup Steps

### Backend
```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
pip install -r backend/requirements.txt
cp .env.example .env   # add GROQ_API_KEY and HINDSIGHT_API_KEY
uvicorn backend.app:app --reload --port 8000
```

### Frontend
```bash
cd frontend
npm install
npm run dev
```
Open `http://localhost:5173`, create a doctor account on `/signup`, and click **Demo Mode**.

### Tests
```bash
pytest -v
```

---

## 60-Second Demo Script
1. Click **Demo Mode** in the top bar (seeds 4 synthetic patients including **Ramesh Kumar `p001`** and **Lakshmi Devi `p002`**, and populates the Learning Curve).
2. **Step 1 (Memory Lens)**: Click **Run Step 1** to compare *Without Memory* (generic `"not found in records"`) vs *With Hindsight Memory* (flags Metformin GI nausea & overdue HbA1c with source dates).
3. **Step 2 (Proactive Care & Memory Panel)**: Inspect the right-side Memory Panel (recalled memories, timeline, medicines/allergies, and Telugu/Hindi/English WhatsApp message draft).
4. **Step 3 (Doctor Feedback Loop)**: Click **Correct this** or 👍/👎 on an answer, then open **What I've Learned** (`reflect`) and ask about **Lakshmi Devi (`p002`)**.
5. **Step 4 (Proof of Improvement)**: Switch to **Learning Curve** (Recharts) and **Eval Scorecard (15Q)** to show Memory OFF vs Memory ON pass rates.
