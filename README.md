# Clinic Continuity Agent

An AI clinical continuity assistant for doctors powered by **Hindsight longitudinal memory** (Vectorize) and **Groq** (`openai/gpt-oss-120b` with `qwen/qwen3-32b` fallback). It prepares a 30-second pre-visit brief, flags clinical gaps, drafts consultation notes in the doctor's learned style, and makes memory the central, visible feature.

---

## Architecture

```
+-------------------------------------------------------------------+
|                   React + Vite Dashboard (/frontend)              |
|  [Patient List]  [Pre-Visit Brief & Gaps]  [What Agent Remembers] |
|  [Visit Timeline] [Note Editor + Teach]    [Memory ON/OFF Toggle] |
+---------------------------------+---------------------------------+
                                  | HTTP /api/*
+---------------------------------v---------------------------------+
|                      FastAPI Backend (/backend)                   |
|  routes.py ---> ClinicMemoryManager (memory.py)                   |
|            |       |-- patient-<id> banks (retain/recall/reflect) |
|            |       +-- doctor-<id> bank (style & corrections)     |
|            +--> ClinicLLM (llm.py)                                |
|            |       |-- Primary: openai/gpt-oss-120b               |
|            |       +-- Fallback: qwen/qwen3-32b                   |
|            +--> Reference Tools (tools.py)                        |
|                    |-- check_interaction() -> drug_interactions   |
|                    +-- lab_range_check()   -> lab_ranges          |
+-------------------------------------------------------------------+
```

---

## How Hindsight Memory Is Used

1. **Isolated Memory Banks (`patient-<id>` and `doctor-<id>`)**
   - Every patient has an isolated Hindsight bank (`patient-p001`, `patient-p002`, ...) created via `client.create_bank(...)`.
   - Each doctor has a dedicated preferences/corrections bank (`doctor-dr-sharma`) that stores documentation style and clinical corrections across patients.

2. **`retain` (Storing Longitudinal Visit Facts)**
   - After each visit (or when seeding synthetic data via `scripts/load_data.py`), `ClinicMemoryManager.retain_visit()` calls `client.retain(bank_id, content, timestamp, context="clinic-visit", metadata={"visit_date": ..., "source": ...}, tags=...)`.
   - Retained facts include chief complaints, diagnoses, medications, adverse drug reactions, ordered/pending tests, lab results, follow-up status, and patient language preferences.

3. **`recall` (Pre-Visit Retrieval & Transparency)**
   - Before a consultation, `ClinicMemoryManager.recall_patient_context()` calls `client.recall(bank_id, query=..., budget="mid")`.
   - Every recalled memory item is displayed in the **"What the Agent Remembers"** panel with its exact source (e.g., `Visit 2026-06-12`), and the pre-visit brief + gap detector only cite recalled facts and deterministic tool outputs.

4. **`reflect` (Cross-Visit Synthesis)**
   - `ClinicMemoryManager.reflect_patient_summary()` calls `client.reflect(bank_id, query=..., include_facts=True)` to synthesize longitudinal continuity insights (e.g., recurring intolerance or missed follow-ups).

5. **Doctor Corrections (`doctor-<id>` Bank)**
   - When the doctor clicks **Edit / Teach Agent** and saves a correction, `ClinicMemoryManager.retain_doctor_correction()` stores the rule in `doctor-dr-sharma`.
   - On subsequent patients, `draft_consultation_note()` calls `recall_doctor_style()` and injects those learned preferences into the prompt so the next similar case automatically applies the doctor's preference.

6. **Memory ON / OFF Comparison (Demo Toggle)**
   - **Memory OFF**: Skips `recall` and `reflect`. The brief shows only static demographics and explicitly reports `"not found in records"` for longitudinal reactions, pending tests, and preferences. The "What the Agent Remembers" panel shows 0 recalled memories.
   - **Memory ON**: Recalls `patient-<id>` and `doctor-<id>`, surfaces the Metformin nausea reaction, missed HbA1c test, abnormal labs, and learned doctor preferences with full source citations.

---

## Setup Steps

### 1. Environment Variables
Copy `.env.example` to `.env` and fill in your keys:
```bash
cp .env.example .env
```
Required variables:
- `GROQ_API_KEY` — Groq API key (optional for offline fallback mode)
- `HINDSIGHT_URL` — Hindsight API URL (default `https://api.hindsight.vectorize.io`)
- `HINDSIGHT_API_KEY` — Hindsight API key (optional; uses `local_fallback` mode if unset)
- `DEFAULT_DOCTOR_ID` — Default doctor bank ID (default `dr-sharma`)

### 2. Backend Setup
```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
pip install -r backend/requirements.txt
```

Generate synthetic patients and load them into Hindsight:
```bash
python scripts/generate_synthetic_data.py
python scripts/load_data.py
```

Start the FastAPI server:
```bash
uvicorn backend.app:app --reload --port 8000
```

### 3. Frontend Setup
```bash
cd frontend
npm install
npm run dev
```
Open `http://localhost:5173` in your browser.

### 4. Run Tests
```bash
pytest -v
```

---

## Safety Rules
- **Synthetic Data Only**: All 18 patients in `data/patients.json` are 100% synthetic.
- **Assistive Only**: The system prompt instructs the LLM that it assists the doctor and never diagnoses or prescribes on its own.
- **Grounded Responses**: If information is missing from recalled memories or tool outputs, the agent responds with `"not found in records"`.
- **Deterministic Clinical Tools**: Drug interactions (`check_interaction`) and lab ranges (`lab_range_check`) are evaluated against verified local JSON tables in `/data`, never guessed by the LLM.
