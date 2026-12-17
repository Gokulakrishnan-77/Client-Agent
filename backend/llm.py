"""
Groq LLM client with primary model `openai/gpt-oss-120b` and fallback `qwen/qwen3-32b`.

Includes:
- Retry & fallback handling for function-calling or API failures
- Strict clinical safety system prompt (never diagnose/prescribe on its own;
  only use recalled memories + tool results; say 'not found in records' if missing)
- Grounded offline fallback when GROQ_API_KEY is not configured
"""

from __future__ import annotations

import json
import logging
import os
import re
import time
from datetime import date
from typing import Any, Iterator

from dotenv import load_dotenv
from groq import Groq

from backend.memory import clean_memory_text, format_display_date, parse_to_iso_date
from backend.tools import check_interaction, lab_range_check

load_dotenv()

logger = logging.getLogger(__name__)

PRIMARY_MODEL = "openai/gpt-oss-120b"
FALLBACK_MODEL = "qwen/qwen3.8-27b"
TERTIARY_MODEL = "openai/gpt-oss-20b"

CLINICAL_SYSTEM_PROMPT = """You are a clinical assistant for doctors. Answer only the question asked, using the active patient's records and tool results. Give the direct answer first, in plain language, then at most 2 supporting facts with dates. Never output raw memory text, ids or formatting fragments. If the record does not contain the answer, say 'Not found in records' and, if useful, say what the record does show that is relevant. Do not invent facts, doses or dates. Do not add alerts unless they affect the question. Label clinical suggestions 'For doctor review'. Keep answers short. Never output HTML tags like <br>."""

TOOL_SCHEMAS = [
    {
        "type": "function",
        "function": {
            "name": "check_interaction",
            "description": "Check for a known drug-drug interaction between two medications using the clinic's verified reference table.",
            "parameters": {
                "type": "object",
                "properties": {
                    "drug_a": {"type": "string", "description": "First medication name"},
                    "drug_b": {"type": "string", "description": "Second medication name"},
                },
                "required": ["drug_a", "drug_b"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "lab_range_check",
            "description": "Check a lab test value against clinical reference ranges (HbA1c, BP, creatinine, fasting glucose, TSH).",
            "parameters": {
                "type": "object",
                "properties": {
                    "test": {"type": "string", "description": "Lab test name"},
                    "value": {"type": "string", "description": "Measured value with unit"},
                },
                "required": ["test", "value"],
            },
        },
    },
]


def _execute_tool(name: str, arguments_json: str) -> str:
    try:
        args = json.loads(arguments_json or "{}")
    except json.JSONDecodeError:
        return json.dumps({"error": "Invalid JSON arguments"})

    if name == "check_interaction":
        return json.dumps(check_interaction(args.get("drug_a", ""), args.get("drug_b", "")))
    if name == "lab_range_check":
        return json.dumps(lab_range_check(args.get("test", ""), args.get("value", "")))
    return json.dumps({"error": f"Unknown tool: {name}"})


class ClinicLLM:
    """Wrapper around Groq chat completions with tool-calling retry and model fallback."""

    def __init__(self, api_key: str | None = None) -> None:
        self.api_key = (api_key or os.getenv("GROQ_API_KEY") or "").strip()
        is_placeholder = self.api_key in ("", "your_groq_api_key_here", "placeholder")
        self.client = None if is_placeholder else Groq(api_key=self.api_key)
        self.last_error: str | None = None if self.client is not None else "GROQ_API_KEY not configured"

    def _call_with_retry_and_fallback(
        self,
        messages: list[dict[str, Any]],
        use_tools: bool = True,
        temperature: float = 0.2,
    ) -> tuple[str, str, list[dict[str, Any]]]:
        """
        Try PRIMARY_MODEL with tool calling, retry on transient/function-calling errors,
        and fall back to FALLBACK_MODEL if needed.
        Returns (content, model_used, tool_results_used).
        """
        if self.client is None:
            raise RuntimeError("Groq client not initialized (no GROQ_API_KEY).")

        tool_results_log: list[dict[str, Any]] = []
        models = [PRIMARY_MODEL, FALLBACK_MODEL, TERTIARY_MODEL]

        last_exc: Exception | None = None
        for model in models:
            for attempt in range(2):
                try:
                    kwargs: dict[str, Any] = {
                        "model": model,
                        "messages": list(messages),
                        "temperature": temperature,
                        "max_tokens": 900,
                    }
                    if use_tools:
                        kwargs["tools"] = TOOL_SCHEMAS
                        kwargs["tool_choice"] = "auto"

                    resp = self.client.chat.completions.create(**kwargs)
                    msg = resp.choices[0].message

                    # Handle tool calls if any
                    if getattr(msg, "tool_calls", None):
                        followup_msgs = list(messages) + [
                            {
                                "role": "assistant",
                                "content": msg.content or "",
                                "tool_calls": [
                                    {
                                        "id": tc.id,
                                        "type": "function",
                                        "function": {
                                            "name": tc.function.name,
                                            "arguments": tc.function.arguments,
                                        },
                                    }
                                    for tc in msg.tool_calls
                                ],
                            }
                        ]
                        for tc in msg.tool_calls:
                            out = _execute_tool(tc.function.name, tc.function.arguments)
                            tool_results_log.append({"tool": tc.function.name, "output": json.loads(out)})
                            followup_msgs.append(
                                {
                                    "role": "tool",
                                    "tool_call_id": tc.id,
                                    "content": out,
                                }
                            )
                        resp2 = self.client.chat.completions.create(
                            model=model,
                            messages=followup_msgs,
                            temperature=temperature,
                            max_tokens=900,
                        )
                        return (resp2.choices[0].message.content or "").strip(), model, tool_results_log

                    return (msg.content or "").strip(), model, tool_results_log

                except Exception as exc:
                    last_exc = exc
                    self.last_error = f"{model}: {exc}"
                    logger.warning("Groq call failed (model=%s, attempt=%d): %s", model, attempt + 1, exc)
                    # If function calling failed specifically, retry once without tools on second attempt
                    if "tool" in str(exc).lower() and use_tools:
                        use_tools = False
                    time.sleep(0.4)

        raise RuntimeError(f"All Groq models failed: {last_exc}")

    def generate_pre_visit_brief(
        self,
        patient: dict[str, Any],
        recalled_memories: list[dict[str, Any]],
        gap_flags: list[dict[str, Any]],
        tool_checks: list[dict[str, Any]],
        memory_on: bool = True,
    ) -> dict[str, Any]:
        """
        Generate a 30-second pre-visit brief ONLY from recalled memories and tool results.
        When memory_on is False, returns a generic brief with no longitudinal recall.
        """
        if not memory_on:
            # Generic brief when Memory is OFF (for demo comparison)
            conds = ", ".join(patient.get("conditions", [])) or "not found in records"
            meds = ", ".join(patient.get("current_medications", [])) or "not found in records"
            brief_text = (
                f"**Pre-Visit Brief (Memory OFF — Generic View)**\n"
                f"- Patient: {patient['name']} ({patient['age']}y {patient['gender']})\n"
                f"- Listed Conditions: {conds} [Demographics]\n"
                f"- Current Medications: {meds} [Demographics]\n"
                f"- Past Reactions / Missed Tests / Preferences: **not found in records** (Longitudinal Hindsight memory is OFF)."
            )
            return {"brief": brief_text, "model": "memory-off-generic", "tool_results": []}

        if not recalled_memories and not gap_flags and not tool_checks:
            return {
                "brief": (
                    f"**Pre-Visit Brief — {patient['name']}**\n"
                    f"- Prior visit details, reactions, and test history: **not found in records**."
                ),
                "model": "grounded-empty",
                "tool_results": [],
            }

        compact_memories = [
            {"source": m.get("source", "Visit Record"), "text": str(m.get("text", ""))[:300]}
            for m in recalled_memories[:12]
        ]
        user_prompt = (
            f"Generate a concise 30-second Pre-Visit Brief for the doctor before seeing:\n"
            f"Patient: {patient['name']}, {patient['age']}y {patient['gender']}, Language: {patient.get('language_preference', 'not found in records')}\n\n"
            f"RECALLED HINDSIGHT MEMORIES (cite [Visit YYYY-MM-DD] or source for every fact):\n"
            f"{json.dumps(compact_memories, indent=2)}\n\n"
            f"DETECTED GAP FLAGS:\n"
            f"{json.dumps(gap_flags[:8], indent=2)}\n\n"
            f"PRE-COMPUTED TOOL CHECKS:\n"
            f"{json.dumps(tool_checks[:5], indent=2)}\n\n"
            f"Format as 4-6 crisp bullet points covering: Key History, Adverse Reactions/Allergies, Pending Tests/Missed Follow-ups, Abnormal Labs, and Patient Preferences. "
            f"If any category has no data in the memories, write 'not found in records'."
        )

        if self.client is not None:
            try:
                content, model_used, extra_tools = self._call_with_retry_and_fallback(
                    messages=[
                        {"role": "system", "content": CLINICAL_SYSTEM_PROMPT},
                        {"role": "user", "content": user_prompt},
                    ],
                    use_tools=True,
                )
                return {"brief": content, "model": model_used, "tool_results": tool_checks + extra_tools}
            except Exception as exc:
                logger.error("Groq brief generation failed, using grounded fallback: %s", exc)

        # Grounded deterministic brief when GROQ_API_KEY is not set
        lines = [f"**30-Second Pre-Visit Brief — {patient['name']} ({patient['age']}y {patient['gender']})**"]
        for mem in recalled_memories[:4]:
            src = mem.get("source", "Visit Record")
            summary_snippet = mem.get("text", "").replace("\n", " | ")[:220]
            lines.append(f"- {summary_snippet} [{src}]")
        if gap_flags:
            lines.append("- **Key Continuity Flags:**")
            for f in gap_flags[:5]:
                lines.append(f"  - {f['title']}: {f['detail']} [{f['source']}]")
        else:
            lines.append("- **Key Continuity Flags:** None detected in recalled records.")
        return {"brief": "\n".join(lines), "model": "grounded-local-fallback", "tool_results": tool_checks}

    def draft_consultation_note(
        self,
        patient: dict[str, Any],
        findings: str,
        recalled_memories: list[dict[str, Any]],
        doctor_style_memories: list[dict[str, Any]],
        tool_checks: list[dict[str, Any]],
        memory_on: bool = True,
    ) -> dict[str, Any]:
        """
        Draft a consultation note from the doctor's entered findings,
        adapting to doctor style & corrections recalled from `doctor-<id>`.
        """
        if not memory_on:
            doctor_style_memories = []
            recalled_memories = []

        style_text = "\n".join(f"- {m.get('text', '')} [{m.get('source', 'Doctor Bank')}]" for m in doctor_style_memories)
        if not style_text:
            style_text = "No prior doctor style corrections recalled."

        compact_patient_mems = [
            {"source": m.get("source", "Visit Record"), "text": str(m.get("text", ""))[:300]}
            for m in recalled_memories[:6]
        ]
        user_prompt = (
            f"Draft a structured SOAP-style consultation note for doctor review based ONLY on:\n"
            f"1. Doctor's Current Findings:\n{findings}\n\n"
            f"2. Patient: {patient['name']} ({patient['age']}y {patient['gender']})\n"
            f"3. Recalled Patient Memories:\n{json.dumps(compact_patient_mems, indent=2)}\n\n"
            f"4. Doctor Style & Past Corrections (MUST apply these preferences if relevant!):\n{style_text}\n\n"
            f"5. Verified Tool Checks:\n{json.dumps(tool_checks, indent=2)}\n\n"
            f"Remember: Do not diagnose or prescribe on your own; present as a draft for the doctor to accept or edit. "
            f"If something is not in the findings or recalled records, state 'not found in records'."
        )

        if self.client is not None:
            try:
                content, model_used, extra_tools = self._call_with_retry_and_fallback(
                    messages=[
                        {"role": "system", "content": CLINICAL_SYSTEM_PROMPT},
                        {"role": "user", "content": user_prompt},
                    ],
                    use_tools=True,
                )
                return {"draft_note": content, "model": model_used, "applied_style_count": len(doctor_style_memories)}
            except Exception as exc:
                logger.error("Groq note drafting failed, using grounded fallback: %s", exc)

        # Deterministic grounded draft note when GROQ_API_KEY is not set
        applied_corrections = [m.get("text", "") for m in doctor_style_memories]
        note_lines = [
            f"SUBJECTIVE / FINDINGS (Entered by Doctor):",
            f"{findings.strip() or 'not found in records'}",
            "",
            f"CONTINUITY CONTEXT:",
        ]
        if recalled_memories:
            for m in recalled_memories[:3]:
                note_lines.append(f"- {m.get('text', '').splitlines()[0]} [{m.get('source', 'Record')}]")
        else:
            note_lines.append("- Prior longitudinal context: not found in records (Memory OFF or empty).")

        if tool_checks:
            note_lines.append("")
            note_lines.append("TOOL CHECKS (Interactions / Labs):")
            for tc in tool_checks:
                note_lines.append(f"- {tc.get('description') or tc.get('notes', '')} [{tc.get('source', 'Tool')}]")

        note_lines.append("")
        note_lines.append("DRAFT PLAN (For Doctor Review & Approval):")
        if applied_corrections:
            for corr in applied_corrections[:2]:
                note_lines.append(f"- [Applied Doctor Preference] {corr}")
        else:
            note_lines.append("- Continue clinical review per doctor's discretion.")

        return {
            "draft_note": "\n".join(note_lines),
            "model": "grounded-local-fallback",
            "applied_style_count": len(doctor_style_memories),
        }

    def classify_answer_mode(self, text: str) -> str:
        """
        Task 1: Classify question into SIMPLE_FACT, SUMMARY_REQUEST, PATIENT_QUESTION, or NEW_INFORMATION.
        """
        if self.classify_message_intent(text) != "QUESTION":
            return "NEW_INFORMATION"
        lower = text.strip().lower()
        if any(k in lower for k in ("brief", "snapshot", "tell me about", "summary", "summarize", "summarise", "overview")):
            return "SUMMARY_REQUEST"
        simple_patterns = (
            r"\b(name|age|sex|gender)\b",
            r"\ballerg(y|ic|ies)\b",
            r"\bwhat (medicines?|meds|drugs?)\b",
            r"\blast visit\b",
            r"\bwhen was\b",
        )
        if any(re.search(pat, lower) for pat in simple_patterns) and len(lower.split()) <= 12:
            return "SIMPLE_FACT"
        return "PATIENT_QUESTION"

    def stream_chat_reply(
        self,
        user_message: str,
        history: list[dict[str, str]],
        patient: dict[str, Any] | None,
        recalled_memories: list[dict[str, Any]],
        doctor_memories: list[dict[str, Any]],
        gap_flags: list[dict[str, Any]],
        tool_checks: list[dict[str, Any]],
        overdue_trends: dict[str, Any] | None = None,
        proactive_impacts: list[str] | None = None,
        all_patients: list[dict[str, Any]] | None = None,
    ) -> Iterator[str]:
        """
        Stream a clean, concise clinical reply shaped by answer mode:
        SIMPLE_FACT (1 line), PATIENT_QUESTION (2-5 lines), SUMMARY_REQUEST (snapshot).
        """
        mode = self.classify_answer_mode(user_message)
        lower = user_message.strip().lower()

        # Cross-patient overdue test query (Test 4)
        if any(k in lower for k in ("which patients", "overdue for test", "overdue tests", "overdue for hba1c")):
            lines = []
            for p in (all_patients or []):
                for item in p.get("pending_items", []):
                    if str(item.get("status", "pending")).lower() != "completed":
                        due = format_display_date(item.get("due_date"))
                        lines.append(f"- **{p['name']}**: {item['item']} (due {due})")
            out = "\n".join(lines) if lines else "No patients have overdue tests recorded."
            for w in out.split(" "):
                yield w + " "
            return

        # Ultra-clean deterministic handling for exact SIMPLE_FACT queries (Test 1 & Test 3)
        if patient and mode == "SIMPLE_FACT":
            if re.search(r"\bname\b", lower):
                yield f"{patient['name']} ({patient['id']})."
                return
            if re.search(r"\ballerg(y|ic|ies)\b", lower):
                algs = patient.get("allergies") or []
                se = patient.get("side_effects") or []
                if not algs:
                    if se:
                        # Format date nicely in side effect note
                        se_clean = re.sub(r"(20\d{2}-\d{2}-\d{2})", lambda m: format_display_date(m.group(1)), se[0])
                        se_clean = re.sub(r"\s*-\s*side effect, not an allergy", "", se_clean, flags=re.IGNORECASE)
                        yield f"No known allergies recorded. Note: {se_clean}, which is a side effect, not an allergy."
                    else:
                        yield "No known allergies recorded."
                    return

        compact_mems = [
            {
                "date": m.get("occurred_start") or "date not stated",
                "fact": clean_memory_text(m.get("text", ""))[:220],
            }
            for m in recalled_memories[:8]
        ]
        compact_doc = [
            clean_memory_text(m.get("text", ""))[:180]
            for m in doctor_memories[:4]
        ]

        if patient:
            formatted_visits = [
                {
                    "date": format_display_date(v.get("date")),
                    "findings": v.get("findings"),
                    "vitals": v.get("vitals"),
                    "labs": v.get("labs"),
                    "decisions": v.get("decisions"),
                }
                for v in (patient.get("visits") or [])[-4:]
            ]
            patient_summary = {
                "name": patient.get("name"),
                "age": patient.get("age"),
                "sex": patient.get("sex") or patient.get("gender"),
                "conditions": patient.get("conditions", []),
                "medicines": patient.get("medicines", []),
                "allergies": patient.get("allergies", []),
                "side_effects": patient.get("side_effects", []),
                "pending_items": [
                    {**pi, "due_date": format_display_date(pi.get("due_date"))}
                    for pi in patient.get("pending_items", [])
                ],
                "preferences": patient.get("preferences", []),
                "visits": formatted_visits,
            }
            patient_block = json.dumps(patient_summary, indent=2)[:2200]
        else:
            patient_block = "No specific patient resolved."

        mode_instruction = {
            "SIMPLE_FACT": "MODE=SIMPLE_FACT: Answer in ONE short plain line. No headings, no bullet lists, no Proactive Alerts.",
            "PATIENT_QUESTION": "MODE=PATIENT_QUESTION: Answer in 2 to 5 short lines. Start with the direct answer, then at most 2 supporting facts with dates like (4 Jun 2026). Add at most 1 proactive point ONLY if it directly affects the question. No Proactive Alerts heading. Label clinical suggestions 'For doctor review'.",
            "SUMMARY_REQUEST": "MODE=SUMMARY_REQUEST: Provide a concise 5-8 line Patient Snapshot with dates.",
            "NEW_INFORMATION": "MODE=NEW_INFORMATION: Confirm briefly what was noted and mention at most 1 relevant impact if applicable.",
        }[mode]

        context_block = (
            f"{mode_instruction}\n"
            f"ACTIVE PATIENT RECORD:\n{patient_block}\n\n"
            f"CLEAN RECALLED FACTS:\n{json.dumps(compact_mems, indent=2)}\n\n"
            f"DOCTOR PREFERENCES:\n{json.dumps(compact_doc, indent=2)}\n\n"
            f"TOOL CHECKS:\n{json.dumps(tool_checks[:3], indent=2)}\n\n"
            f"Format dates as '9 Apr 2026'. NEVER output '| Where:', '| Involving:', '| When:', raw IDs, or '2026-12-17'."
        )

        messages: list[dict[str, str]] = [
            {"role": "system", "content": CLINICAL_SYSTEM_PROMPT + "\n\n" + context_block}
        ]
        for h in history[-6:]:
            messages.append({"role": h["role"], "content": h["content"]})
        messages.append({"role": "user", "content": user_message})

        if self.client is not None:
            last_err = None
            for model in (PRIMARY_MODEL, FALLBACK_MODEL, TERTIARY_MODEL):
                try:
                    stream = self.client.chat.completions.create(
                        model=model,
                        messages=messages,
                        temperature=0.2,
                        max_tokens=900,
                        stream=True,
                    )
                    yielded = False
                    for chunk in stream:
                        delta = chunk.choices[0].delta.content if chunk.choices else None
                        if delta:
                            yielded = True
                            yield delta
                    if yielded:
                        self.last_error = None
                        return
                except Exception as exc:
                    last_err = f"{model}: {exc}"
                    self.last_error = last_err
                    logger.warning("Groq stream failed (model=%s): %s", model, exc)

        # Requirement 3: If model call fails, show a clear error. Never print raw memories.
        err_msg = self.last_error or "GROQ_API_KEY is not configured."
        yield f"Model error: unable to generate answer ({err_msg}). Please try again later."

    def classify_message_intent(self, text: str) -> str:
        """
        Classify doctor message as QUESTION, NEW_INFORMATION, or CORRECTION.
        Questions must NEVER trigger fact extraction/retention.
        """
        stripped = text.strip()
        lower = stripped.lower()

        # Strong deterministic guard: plain questions never save facts
        question_starters = (
            "what ", "what's ", "which ", "who ", "when ", "where ", "why ", "how ",
            "is ", "are ", "was ", "were ", "do ", "does ", "did ", "can ", "could ",
            "should ", "would ", "will ", "have ", "has ", "had ",
            "give me", "show ", "list ", "summarize ", "summarise ", "check ", "tell me",
            "evaluate ", "compare ", "draft ",
        )
        has_clinical_mutation = any(
            k in lower
            for k in (
                "started ", "stopped ", "discontinued ", "diagnosed ", "prescribed ",
                "new visit", "chief complaint", "vitals:", "labs:", "bp:", "bp ", "hba1c:",
                "patient:", "name:", "prefers ",
            )
        )
        if (stripped.endswith("?") or lower.startswith(question_starters)) and not has_clinical_mutation:
            return "QUESTION"

        if any(k in lower for k in ("instead of", "prefer ", "always keep", "format ", "correction:", "from now on")):
            return "CORRECTION"

        return "NEW_INFORMATION"

    def extract_clinical_facts_multi(
        self,
        text: str,
        active_patient: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """
        Extract structured clinical facts from doctor input, splitting multi-patient
        notes into separate per-patient entries. Rejects ambiguous mixed notes.
        Returns {"status": "ok"|"ambiguous"|"empty", "patients": [...], "reason": "..."}.
        """
        intent = self.classify_message_intent(text)
        if intent == "QUESTION":
            return {"status": "empty", "patients": []}

        # Check for ambiguous single-sentence mixing of multiple patient IDs
        explicit_ids = sorted(set(m.lower() for m in re.findall(r"\b(p\d{3,4})\b", text, flags=re.IGNORECASE)))
        # Split into sections if multiple patient headers exist
        blocks = [
            b.strip()
            for b in re.split(r"(?im)(?=^\s*(?:patient\s*(?:#?\d+|p\d+)?\s*[:\-]|name\s*[:\-]|p\d{3,4}\s*[:\-]))", text.strip())
            if b.strip()
        ]
        if len(blocks) <= 1 and len(explicit_ids) > 1:
            return {
                "status": "ambiguous",
                "reason": f"Multiple patient IDs ({', '.join(explicit_ids)}) appear in one undivided note. Please separate each patient onto its own section.",
                "patients": [],
            }

        schema_prompt = (
            "Extract structured clinical facts from the doctor's text into strict JSON.\n"
            "If the note describes MULTIPLE patients, split each patient into a separate object in `patients`.\n"
            "If the note mixes multiple patients ambiguously so you cannot tell which facts belong to which patient, set `ambiguous: true` and `patients: []`.\n"
            "Schema:\n"
            "{\n"
            '  "ambiguous": false,\n'
            '  "reason": "",\n'
            '  "patients": [{\n'
            '    "patient_identity": {"id": "", "name": "", "age": null, "sex": "", "aliases": []},\n'
            '    "conditions": [],\n'
            '    "medicines": [{"name": "", "dose": "", "status": "active|stopped", "start_date": "", "stop_date": "", "reason": ""}],\n'
            '    "allergies_reactions": [],\n'
            '    "visit": {"date": "YYYY-MM-DD or date not stated", "findings": "", "vitals": {}, "labs": {}, "decisions": ""},\n'
            '    "pending_tests_followups": [{"item": "", "due_date": "YYYY-MM-DD", "status": "pending|completed"}],\n'
            '    "preferences": [],\n'
            '    "safety_notes": [],\n'
            '    "adherence_problems": []\n'
            '  }]\n'
            "}\n"
            "IMPORTANT: For visit.date, ONLY use the explicit visit/event date stated in the note; if NO date is stated, set \"date not stated\" (NEVER today's date).\n"
            "Return ONLY valid JSON.\n"
            f"Active patient context (ONLY if note has a single patient with no name/id): {json.dumps({'id': active_patient['id'], 'name': active_patient['name']}) if active_patient else 'None'}\n\n"
            f"Doctor's input:\n{text}"
        )

        if self.client is not None:
            for model in (PRIMARY_MODEL, FALLBACK_MODEL, TERTIARY_MODEL):
                try:
                    resp = self.client.chat.completions.create(
                        model=model,
                        messages=[
                            {"role": "system", "content": "You are a precise clinical information extractor. Output only valid JSON."},
                            {"role": "user", "content": schema_prompt},
                        ],
                        temperature=0.0,
                        max_tokens=1000,
                    )
                    raw = (resp.choices[0].message.content or "").strip()
                    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.DOTALL).strip()
                    parsed = json.loads(raw)
                    if isinstance(parsed, dict):
                        self.last_error = None
                        if parsed.get("ambiguous"):
                            return {
                                "status": "ambiguous",
                                "reason": parsed.get("reason") or "Unclear which facts belong to which patient. Please separate each patient's note.",
                                "patients": [],
                            }
                        pts = [p for p in (parsed.get("patients") or []) if isinstance(p, dict)]
                        if pts:
                            return {"status": "ok", "patients": pts}
                except Exception as exc:
                    self.last_error = f"{model}: {exc}"
                    logger.warning("LLM multi-patient extraction failed (%s): %s", model, exc)

        # Deterministic per-block fallback extractor (no today's date fallback!)
        extracted_list: list[dict[str, Any]] = []
        for blk in (blocks if blocks else [text]):
            blk_ids = sorted(set(m.lower() for m in re.findall(r"\b(p\d{3,4})\b", blk, flags=re.IGNORECASE)))
            if len(blk_ids) > 1:
                return {
                    "status": "ambiguous",
                    "reason": f"Ambiguous note: multiple patient IDs ({', '.join(blk_ids)}) in one block.",
                    "patients": [],
                }
            single = self._deterministic_extract_block(blk)
            if single:
                extracted_list.append(single)

        if not extracted_list:
            return {"status": "empty", "patients": []}
        return {"status": "ok", "patients": extracted_list}

    def _deterministic_extract_block(self, text: str) -> dict[str, Any]:
        lower = text.strip().lower()
        # Extract explicit event date from the text, otherwise 'date not stated'
        date_m = re.search(r"\b(20\d{2}-\d{2}-\d{2}|\d{1,2}\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+20\d{2})\b", text, re.IGNORECASE)
        event_iso = parse_to_iso_date(date_m.group(1)) if date_m else None
        event_date = event_iso or "date not stated"

        extracted: dict[str, Any] = {
            "patient_identity": {},
            "conditions": [],
            "medicines": [],
            "allergies_reactions": [],
            "visit": {"date": event_date, "findings": "", "vitals": {}, "labs": {}, "decisions": ""},
            "pending_tests_followups": [],
            "preferences": [],
            "safety_notes": [],
            "adherence_problems": [],
        }

        id_m = re.search(r"\b(p\d{3,4})\b", lower)
        if id_m:
            extracted["patient_identity"]["id"] = id_m.group(1)

        name_m = re.search(r"(?:patient|name)\s*(?:\(\s*p\d+\s*\))?\s*[:\-]\s*([A-Z][a-zA-Z.\s]{2,40})", text)
        if name_m:
            raw_nm = re.split(r"\s*\(|\s*,|\s*\d+\s*y", name_m.group(1).strip())[0].strip()
            if raw_nm:
                extracted["patient_identity"]["name"] = raw_nm

        age_m = re.search(r"\b(\d{1,3})\s*(?:y|yo|yrs|years old)\b", lower)
        if age_m:
            extracted["patient_identity"]["age"] = int(age_m.group(1))
        if re.search(r"\b(male|man)\b", lower):
            extracted["patient_identity"]["sex"] = "Male"
        elif re.search(r"\b(female|woman)\b", lower):
            extracted["patient_identity"]["sex"] = "Female"

        bp_m = re.search(r"\bBP\s*[:=]?\s*(\d{2,3}/\d{2,3})", text, re.IGNORECASE)
        if bp_m:
            extracted["visit"]["vitals"]["BP"] = bp_m.group(1) + " mmHg"
        hba1c_m = re.search(r"\bHbA1c\s*[:=]?\s*(\d+(?:\.\d+)?%?)", text, re.IGNORECASE)
        if hba1c_m:
            extracted["visit"]["labs"]["HbA1c"] = hba1c_m.group(1)
        fpg_m = re.search(r"\bfasting glucose\s*[:=]?\s*(\d+(?:\.\d+)?\s*(?:mg/dL)?)", text, re.IGNORECASE)
        if fpg_m:
            extracted["visit"]["labs"]["fasting glucose"] = fpg_m.group(1).strip()

        if "stopped" in lower or "discontinued" in lower:
            stop_m = re.search(r"(?:stopped|discontinued)\s+([a-zA-Z0-9-]+)", lower)
            if stop_m:
                extracted["medicines"].append({
                    "name": stop_m.group(1).capitalize(),
                    "status": "stopped",
                    "stop_date": event_date,
                    "reason": "Mentioned in clinical note",
                })
        if "allergic" in lower or "allergy" in lower or "nausea" in lower or "rash" in lower:
            extracted["allergies_reactions"].append(text.strip()[:140])
        if "pending" in lower or "overdue" in lower or "due" in lower:
            extracted["pending_tests_followups"].append({"item": text.strip()[:100], "status": "pending", "due_date": event_iso or ""})
        if "prefers" in lower or "language" in lower:
            extracted["preferences"].append(text.strip()[:120])

        if len(text.strip()) > 15:
            extracted["visit"]["findings"] = text.strip()[:300]

        has_anything = any([
            extracted["patient_identity"],
            extracted["conditions"],
            extracted["medicines"],
            extracted["allergies_reactions"],
            extracted["pending_tests_followups"],
            extracted["preferences"],
            extracted["visit"]["vitals"],
            extracted["visit"]["labs"],
        ])
        return extracted if has_anything else {}

    def extract_clinical_facts(
        self,
        text: str,
        active_patient: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Single-patient wrapper around extract_clinical_facts_multi."""
        res = self.extract_clinical_facts_multi(text, active_patient=active_patient)
        if res.get("status") == "ok" and res.get("patients"):
            return res["patients"][0]
        return {}

    def generate_patient_snapshot(
        self,
        patient: dict[str, Any],
        recalled_memories: list[dict[str, Any]],
        overdue_trends: dict[str, Any],
        tool_checks: list[dict[str, Any]],
    ) -> str:
        """
        Proactively generate a 5 to 8 line Patient Snapshot covering overdue items,
        safety alerts, trends, adherence, and preferences.
        """
        if self.client is not None:
            prompt = (
                f"Generate a 5 to 8 line proactive Patient Snapshot for Dr. review (NO HTML, concise Markdown bullets):\n"
                f"Patient: {json.dumps(patient, indent=2)[:1800]}\n"
                f"Overdue/Pending & Trends: {json.dumps(overdue_trends, indent=2)[:800]}\n"
                f"Tool Checks: {json.dumps(tool_checks, indent=2)[:500]}\n"
                f"Recalled Memories: {json.dumps([m.get('text', '')[:200] for m in recalled_memories[:6]])}\n"
                f"Cover: (1) Overdue/pending items vs today ({date.today().isoformat()}), (2) Safety alerts/allergies/interactions, "
                f"(3) Trends over visits, (4) Adherence/follow-up issues, (5) Preferences for next visit. Never invent facts or doses."
            )
            for model in (PRIMARY_MODEL, FALLBACK_MODEL, TERTIARY_MODEL):
                try:
                    resp = self.client.chat.completions.create(
                        model=model,
                        messages=[
                            {"role": "system", "content": CLINICAL_SYSTEM_PROMPT},
                            {"role": "user", "content": prompt},
                        ],
                        temperature=0.2,
                        max_tokens=400,
                    )
                    content = (resp.choices[0].message.content or "").strip()
                    if content:
                        self.last_error = None
                        return content
                except Exception as exc:
                    self.last_error = f"{model}: {exc}"
                    logger.warning("Snapshot generation failed (%s): %s", model, exc)

        # Deterministic 5-8 line fallback snapshot
        lines = [f"**Patient Snapshot — {patient['name']} ({patient['id']})**"]
        overdue = overdue_trends.get("overdue") or []
        pending = overdue_trends.get("pending") or []
        if overdue:
            lines.append(f"- **Overdue:** {', '.join(i['item'] + ' (due ' + i.get('due_date', '?') + ')' for i in overdue[:3])}")
        elif pending:
            lines.append(f"- **Pending:** {', '.join(i['item'] for i in pending[:3])}")
        else:
            lines.append("- **Pending/Overdue:** None recorded.")

        alerts = list(patient.get("allergies", [])) + list(patient.get("safety_notes", []))
        for tc in tool_checks:
            alerts.append(f"{tc.get('drug_a')} + {tc.get('drug_b')}: {tc.get('severity')} interaction")
        lines.append(f"- **Safety Alerts:** {', '.join(alerts[:3]) if alerts else 'None recorded.'}")

        trends = overdue_trends.get("trends") or {}
        if trends:
            trend_str = "; ".join(f"{k}: {' -> '.join(vals[-3:])}" for k, vals in list(trends.items())[:3])
            lines.append(f"- **Trends:** {trend_str}")
        else:
            lines.append("- **Trends:** Insufficient longitudinal lab/vital entries.")

        adh = patient.get("adherence_problems") or []
        lines.append(f"- **Adherence:** {', '.join(adh[:2]) if adh else 'No adherence issues flagged.'}")

        prefs = patient.get("preferences") or []
        lines.append(f"- **Preferences:** {', '.join(prefs[:2]) if prefs else 'None recorded.'}")
        return "\n".join(lines[:8])

    def build_followup_suggestions(self, patient: dict[str, Any] | None) -> list[str]:
        if not patient:
            return [
                "List all patients in my registry",
                "Check interaction between Telmisartan and Ibuprofen",
                "What have you learned about my style?",
            ]
        suggestions = [f"Draft today's note for {patient['name']}"]
        if patient.get("medicines"):
            suggestions.append(f"Check drug interactions for {patient['name']}'s active medicines")
        if patient.get("pending_items"):
            suggestions.append(f"List overdue tests and follow-ups for {patient['name']}")
        else:
            suggestions.append(f"Show vitals and lab trends for {patient['name']}")
        return suggestions[:3]

    def compare_with_and_without_memory(
        self,
        question: str,
        patient: dict[str, Any] | None,
        recalled_memories: list[dict[str, Any]],
        doctor_memories: list[dict[str, Any]],
        tool_checks: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """
        Tier 1.1: Memory Lens side-by-side comparison.
        Runs the same question WITHOUT memory (generic) and WITH Hindsight memory (personalized),
        returning both answers and a list of memory-only facts with their source dates.
        """
        # 1. Without memory (generic)
        generic_prompt = (
            f"Answer this doctor's question generically WITHOUT any patient-specific history or recalled memory. "
            f"If patient-specific facts (allergies, past visits, overdue tests) are needed, state 'not found in records'.\n"
            f"Question: {question}"
        )
        without_text = ""
        if self.client is not None:
            for model in (PRIMARY_MODEL, FALLBACK_MODEL, TERTIARY_MODEL):
                try:
                    resp = self.client.chat.completions.create(
                        model=model,
                        messages=[
                            {"role": "system", "content": CLINICAL_SYSTEM_PROMPT},
                            {"role": "user", "content": generic_prompt},
                        ],
                        temperature=0.2,
                        max_tokens=350,
                    )
                    without_text = (resp.choices[0].message.content or "").strip()
                    if without_text:
                        self.last_error = None
                        break
                except Exception as exc:
                    self.last_error = f"{model}: {exc}"
                    logger.warning("Compare without-memory failed (%s): %s", model, exc)

        if not without_text:
            without_text = (
                "Generic clinical view (Memory OFF): Patient-specific allergies, past drug reactions, "
                "overdue tests, and prior visit trends are **not found in records**."
            )

        # 2. With Hindsight memory (personalized)
        with_chunks = list(
            self.stream_chat_reply(
                user_message=question,
                history=[],
                patient=patient,
                recalled_memories=recalled_memories,
                doctor_memories=doctor_memories,
                gap_flags=[],
                tool_checks=tool_checks,
            )
        )
        with_text = "".join(with_chunks).strip()

        # Extract memory-only highlighted facts with source dates
        memory_facts: list[dict[str, str]] = []
        for m in recalled_memories[:6]:
            memory_facts.append({
                "fact": m.get("text", "").splitlines()[0][:140],
                "source": m.get("source") or m.get("occurred_start") or "Hindsight Memory",
                "type": m.get("type") or "fact",
            })
        if patient:
            for alg in patient.get("allergies", []):
                memory_facts.append({"fact": f"Allergy/Reaction: {alg}", "source": "Patient Record", "type": "safety"})
            for pitem in patient.get("pending_items", []):
                if str(pitem.get("status", "pending")).lower() == "pending":
                    memory_facts.append({
                        "fact": f"Pending/Overdue: {pitem.get('item')}",
                        "source": f"Due {pitem.get('due_date') or 'unspecified'}",
                        "type": "pending",
                    })

        return {
            "question": question,
            "without_memory": without_text,
            "with_memory": with_text,
            "memory_facts": memory_facts[:8],
        }

    def draft_patient_message(
        self,
        patient: dict[str, Any],
        language: str | None = None,
        extra_note: str = "",
    ) -> dict[str, str]:
        """Tier 4.11: Draft a short, plain WhatsApp-ready take-home message in Telugu, Hindi, or English."""
        prefs_str = " ".join(patient.get("preferences", [])).lower()
        target_lang = language or (
            "Telugu" if "telugu" in prefs_str else ("Hindi" if "hindi" in prefs_str else "English")
        )
        pending = [
            f"{p.get('item')} (due {p.get('due_date') or 'soon'})"
            for p in patient.get("pending_items", [])
            if str(p.get("status", "pending")).lower() == "pending"
        ]
        active_meds = [
            f"{m.get('name')} {m.get('dose', '')}".strip()
            for m in patient.get("medicines", [])
            if str(m.get("status", "active")).lower() != "stopped"
        ]

        if self.client is not None:
            prompt = (
                f"Write a short, warm, plain-language WhatsApp take-home instruction for patient {patient['name']} "
                f"in {target_lang}.\n"
                f"Active medicines (ONLY list these, do not invent): {', '.join(active_meds) or 'As discussed'}\n"
                f"Pending tests/follow-ups: {', '.join(pending) or 'None'}\n"
                f"Doctor note: {extra_note or 'Continue regular follow-up.'}\n"
                f"Keep it to 4-5 short lines. Label it clearly for doctor review before sending."
            )
            for model in (PRIMARY_MODEL, FALLBACK_MODEL, TERTIARY_MODEL):
                try:
                    resp = self.client.chat.completions.create(
                        model=model,
                        messages=[
                            {"role": "system", "content": CLINICAL_SYSTEM_PROMPT},
                            {"role": "user", "content": prompt},
                        ],
                        temperature=0.2,
                        max_tokens=300,
                    )
                    text = (resp.choices[0].message.content or "").strip()
                    if text:
                        self.last_error = None
                        return {"language": target_lang, "message": text}
                except Exception as exc:
                    self.last_error = f"{model}: {exc}"
                    logger.warning("Patient message generation failed (%s): %s", model, exc)

        # Deterministic fallback
        msg = (
            f"Hello {patient['name']}, thank you for visiting the clinic today.\n"
            f"Medicines: {', '.join(active_meds) or 'As advised by your doctor'}.\n"
            f"Next test / visit: {', '.join(pending) or 'Follow up as scheduled'}.\n"
            f"{extra_note or 'Please reply if you have any side effects.'}"
        )
        return {
            "language": target_lang,
            "message": msg,
        }

    def summarize_clean_bullets(self, raw_text: str, max_bullets: int = 3, empty_fallback: str = "") -> list[str]:
        """
        Convert Hindsight reflect output into at most `max_bullets` clean plain-text bullets
        (under 15 words each), stripping all markdown symbols (#, *, **, `).
        Uses LLM summarization when the raw text is long.
        """
        if not raw_text or "no prior memories" in raw_text.lower() or "no doctor preferences" in raw_text.lower():
            return [empty_fallback] if empty_fallback else []

        def _clean_line(s: str) -> str:
            s = re.sub(r"[#*_`>]+", "", s)
            s = re.sub(r"^\s*[-•\d.)]+\s*", "", s).strip()
            words = s.split()
            if len(words) > 14:
                s = " ".join(words[:14]).rstrip(",;:")
            return s

        if self.client is not None and len(raw_text) > 180:
            for model in (PRIMARY_MODEL, FALLBACK_MODEL, TERTIARY_MODEL):
                try:
                    resp = self.client.chat.completions.create(
                        model=model,
                        messages=[
                            {
                                "role": "system",
                                "content": "Summarize into at most 3 ultra-short plain-text lines (under 12 words each). NO markdown, NO #, NO *, NO bullets.",
                            },
                            {"role": "user", "content": raw_text[:1200]},
                        ],
                        temperature=0.1,
                        max_tokens=150,
                    )
                    content = (resp.choices[0].message.content or "").strip()
                    if content:
                        bullets = [_clean_line(ln) for ln in content.splitlines() if _clean_line(ln)]
                        if bullets:
                            return bullets[:max_bullets]
                except Exception:
                    pass

        bullets = []
        for ln in raw_text.splitlines():
            c = _clean_line(ln)
            if c and not c.lower().startswith("synthesized from"):
                bullets.append(c)
        return bullets[:max_bullets] if bullets else ([empty_fallback] if empty_fallback else [])
