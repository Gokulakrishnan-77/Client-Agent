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
import time
from typing import Any, Iterator

from dotenv import load_dotenv
from groq import Groq

from backend.tools import check_interaction, lab_range_check

load_dotenv()

logger = logging.getLogger(__name__)

PRIMARY_MODEL = "openai/gpt-oss-120b"
FALLBACK_MODEL = "qwen/qwen3-32b"

CLINICAL_SYSTEM_PROMPT = """You are the Clinic Continuity Agent, an AI clinical assistant for doctors.

STRICT SAFETY & GROUNDING RULES:
1. You assist the doctor and NEVER diagnose or prescribe on your own. Frame all points as observations, continuity reminders, or draft suggestions for the doctor's review.
2. You may ONLY use facts from the recalled Hindsight memories, patient demographics provided, and deterministic tool results (`check_interaction`, `lab_range_check`).
3. If any requested information is missing from the provided memories or tool results, you MUST explicitly say "not found in records". Never guess or fabricate clinical facts.
4. Every clinical fact or flag MUST cite its source in brackets, e.g., [Visit 2026-06-12] or [Tool: lab_range_check].
5. Allergy and drug interaction checks MUST come from the `check_interaction` tool, never from your own assumptions.
"""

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
        models = [PRIMARY_MODEL, FALLBACK_MODEL]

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

    def stream_chat_reply(
        self,
        user_message: str,
        history: list[dict[str, str]],
        patient: dict[str, Any] | None,
        recalled_memories: list[dict[str, Any]],
        doctor_memories: list[dict[str, Any]],
        gap_flags: list[dict[str, Any]],
        tool_checks: list[dict[str, Any]],
    ) -> Iterator[str]:
        """
        Stream a markdown-formatted clinical continuity reply word-by-word/chunk-by-chunk.
        Uses Groq streaming (`openai/gpt-oss-120b` -> fallback `qwen/qwen3-32b`) and
        falls back to grounded streaming if Groq is unavailable.
        """
        compact_mems = [
            {"source": m.get("source", "Record"), "text": str(m.get("text", ""))[:260]}
            for m in recalled_memories[:10]
        ]
        compact_doc = [
            {"source": m.get("source", "Doctor Bank"), "text": str(m.get("text", ""))[:220]}
            for m in doctor_memories[:4]
        ]

        context_block = (
            f"PATIENT CONTEXT: {json.dumps({'id': patient['id'], 'name': patient['name'], 'age': patient['age'], 'gender': patient['gender'], 'conditions': patient.get('conditions', []), 'current_medications': patient.get('current_medications', []), 'language': patient.get('language_preference')}) if patient else 'No specific patient matched in message (general clinic query).'}\n\n"
            f"RECALLED HINDSIGHT MEMORIES:\n{json.dumps(compact_mems, indent=2)}\n\n"
            f"DETECTED GAP FLAGS:\n{json.dumps(gap_flags[:6], indent=2)}\n\n"
            f"DOCTOR PREFERENCES / CORRECTIONS:\n{json.dumps(compact_doc, indent=2)}\n\n"
            f"TOOL CHECKS:\n{json.dumps(tool_checks[:5], indent=2)}\n\n"
            f"Format your response cleanly in Markdown (use bullet lists, bold headings, or tables where helpful) and cite sources like [Visit YYYY-MM-DD]."
        )

        messages: list[dict[str, str]] = [
            {"role": "system", "content": CLINICAL_SYSTEM_PROMPT + "\n\n" + context_block}
        ]
        for h in history[-6:]:
            messages.append({"role": h["role"], "content": h["content"]})
        messages.append({"role": "user", "content": user_message})

        if self.client is not None:
            for model in (PRIMARY_MODEL, FALLBACK_MODEL):
                try:
                    stream = self.client.chat.completions.create(
                        model=model,
                        messages=messages,
                        temperature=0.25,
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
                        return
                except Exception as exc:
                    logger.warning("Groq stream failed (model=%s): %s", model, exc)

        # Grounded fallback streamed word-by-word
        fallback_lines: list[str] = []
        if patient:
            fallback_lines.append(f"### Continuity Summary — {patient['name']} ({patient['age']}y {patient['gender']})")
            if recalled_memories:
                for m in recalled_memories[:4]:
                    fallback_lines.append(f"- {m.get('text', '').splitlines()[0]} **[{m.get('source', 'Record')}]**")
            else:
                fallback_lines.append("- Longitudinal records: **not found in records**.")
            if gap_flags:
                fallback_lines.append("\n**Flagged Gaps:**")
                for f in gap_flags[:4]:
                    fallback_lines.append(f"- **{f['title']}**: {f['detail']} *({f['source']})*")
            if tool_checks:
                fallback_lines.append("\n**Tool Checks:**")
                for t in tool_checks[:3]:
                    fallback_lines.append(f"- {t.get('description') or t.get('notes', '')} *({t.get('source', 'Tool')})*")
        else:
            fallback_lines.append(
                "Please mention a patient name or ID (e.g. **Ramesh Kulkarni** or **p001**) so I can recall their Hindsight longitudinal history, or ask about a drug interaction or lab range."
            )

        text = "\n".join(fallback_lines)
        for word in text.split(" "):
            yield word + " "
            time.sleep(0.015)
