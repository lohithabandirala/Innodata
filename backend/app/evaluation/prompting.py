"""Prompt construction. Only the image and the model-visible question fields are used.

`PublicQuestion` is the ONLY object the prompt builder accepts; it has no gold-answer field, so a
reference answer cannot reach a provider by construction.
"""
from __future__ import annotations

import json
from dataclasses import dataclass

SYSTEM_PROMPT = (
    "You are being evaluated on visual inspection of a printed circuit board (PCB) image. "
    "Answer ONLY from what is visible in the image. Respond with a single JSON object and nothing else, "
    "with keys: \"answer\" (required), \"confidence\" (number 0-1, your probability that the answer is correct), "
    "\"evidence_bbox\" (optional [x1, y1, x2, y2] in normalized 0-1 image coordinates, origin top-left), and "
    "\"evidence_description\" (optional, at most one short sentence describing the visible evidence). "
    "Do not include step-by-step reasoning."
)

CHART_SYSTEM_PROMPT = (
    "You are being evaluated on reading a chart image (bar, line or pie chart). "
    "Answer ONLY from what is visible in the image. Respond with a single JSON object and nothing else, "
    "with keys: \"answer\" (required), \"confidence\" (number 0-1, your probability that the answer is correct), "
    "\"evidence_bbox\" (optional [x1, y1, x2, y2] in normalized 0-1 image coordinates, origin top-left), and "
    "\"evidence_description\" (optional, at most one short sentence describing the visible evidence). "
    "Do not include step-by-step reasoning."
)


def system_prompt_for(q: "PublicQuestion") -> str:
    return CHART_SYSTEM_PROMPT if q.domain == "chart" else SYSTEM_PROMPT


_FORMAT = {
    "integer": "\"answer\" must be a single integer.",
    "yes_no": "\"answer\" must be exactly \"yes\" or \"no\".",
    "label": "\"answer\" must be the silkscreen label exactly as printed on the board, e.g. \"R4\".",
    "bbox": "\"answer\" must be a list of four numbers [x1, y1, x2, y2] in normalized 0-1 image coordinates (origin top-left).",
    "number": "\"answer\" must be a single number (digits only, no units or % sign).",
    "text": "\"answer\" must be a string with the text exactly as shown in the image.",
}


@dataclass(frozen=True)
class PublicQuestion:
    question_id: str
    question_text: str
    answer_type: str
    options: tuple[str, ...] | None = None
    answer_schema: tuple[tuple[str, str], ...] | None = None
    domain: str = "pcb"              # pcb | chart (selects the system prompt only)

    @classmethod
    def from_orm(cls, q) -> "PublicQuestion":
        return cls(q.id, q.question_text, q.answer_type, tuple(q.options) if q.options else None,
                   tuple(sorted(q.answer_schema.items())) if q.answer_schema else None,
                   "chart" if str(q.capability).startswith("chart_") else "pcb")


def build_user_prompt(q: PublicQuestion) -> str:
    lines = [f"Question: {q.question_text}"]
    if q.answer_type == "choice":
        lines.append("\"answer\" must be exactly one of: " + ", ".join(f"\"{o}\"" for o in q.options or ()) + ".")
    elif q.answer_type == "ranking":
        lines.append("\"answer\" must be a JSON list containing each of these exactly once, in the requested order: "
                     + ", ".join(f"\"{o}\"" for o in q.options or ()) + ".")
    elif q.answer_type == "structured":
        schema = dict(q.answer_schema or ())
        desc = ", ".join(f"\"{k}\": {v}" for k, v in schema.items())
        lines.append(f"\"answer\" must be a JSON object with keys {{{desc}}} (values separated by | are the allowed choices).")
    else:
        lines.append(_FORMAT[q.answer_type])
    lines.append("Example shape: " + json.dumps({"answer": "...", "confidence": 0.7, "evidence_bbox": [0.1, 0.2, 0.3, 0.4],
                                                 "evidence_description": "..."}))
    return "\n".join(lines)
