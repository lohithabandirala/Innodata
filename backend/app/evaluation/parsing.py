"""Tolerant response parsing and answer normalisation.

Raw text is always stored unchanged; this module only produces a normalised candidate answer.
Anything that cannot be mapped unambiguously onto the answer type becomes `invalid_format` —
an invalid answer is never coerced into a correct one.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from app.synthetic_generator.components.library import DISPLAY_NAME

REFUSAL_PATTERNS = re.compile(r"\b(i can(?:no|')t|i am unable|i'm unable|cannot assist|can't help|not able to (?:analy|determine|answer)|refusal)\b", re.I)
NUM_WORDS = {"zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
             "ten": 10, "eleven": 11, "twelve": 12, "none": 0, "no": 0}

SYNONYMS: dict[str, str] = {}
for k, v in DISPLAY_NAME.items():
    SYNONYMS[v.lower()] = k
    SYNONYMS[k] = k
SYNONYMS.update({
    "integrated circuit": "ic", "chip": "ic", "ic": "ic", "electrolytic capacitor": "capacitor", "cap": "capacitor",
    "capacitor": "capacitor", "inductor": "smd_inductor", "smd inductor": "smd_inductor", "shielded inductor": "smd_inductor",
    "connector": "connector", "header": "connector", "pin header": "connector", "transistor": "transistor", "sot-23": "transistor",
    "resistor": "resistor", "diode": "diode",
    "top-left": "upper_left", "top left": "upper_left", "upper left": "upper_left", "upper-left": "upper_left",
    "top-right": "upper_right", "top right": "upper_right", "upper right": "upper_right", "upper-right": "upper_right",
    "bottom-left": "lower_left", "bottom left": "lower_left", "lower left": "lower_left", "lower-left": "lower_left",
    "bottom-right": "lower_right", "bottom right": "lower_right", "lower right": "lower_right", "lower-right": "lower_right",
    "top": "up", "upward": "up", "upwards": "up", "bottom": "down", "downward": "down", "downwards": "down",
})


@dataclass
class ParsedAnswer:
    status: str                      # ok | invalid_format | refusal
    answer: object = None
    confidence: float | None = None
    evidence_bbox: list[float] | None = None
    evidence_description: str | None = None
    notes: list[str] = field(default_factory=list)


def _strip_fences(text: str) -> str:
    m = re.search(r"```(?:json)?\s*(.*?)```", text, re.S | re.I)
    return m.group(1) if m else text


def extract_json(text: str):
    t = _strip_fences(text).strip()
    try:
        return json.loads(t)
    except Exception:
        pass
    # first balanced {...}
    start = t.find("{")
    while start != -1:
        depth = 0
        in_str = False
        esc = False
        for i in range(start, len(t)):
            ch = t[i]
            if in_str:
                if esc:
                    esc = False
                elif ch == "\\":
                    esc = True
                elif ch == '"':
                    in_str = False
                continue
            if ch == '"':
                in_str = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    cand = t[start:i + 1]
                    try:
                        return json.loads(cand)
                    except Exception:
                        try:
                            return json.loads(re.sub(r",\s*}", "}", cand.replace("'", '"')))
                        except Exception:
                            break
        start = t.find("{", start + 1)
    return None


def _norm_token(s: str) -> str:
    return re.sub(r"\s+", " ", str(s).strip().strip(".").strip("\"'").lower())


def norm_integer(v):
    if isinstance(v, bool):
        return None
    if isinstance(v, int):
        return v
    if isinstance(v, float):
        return int(round(v)) if abs(v - round(v)) < 1e-6 else None
    if isinstance(v, str):
        s = _norm_token(v)
        m = re.fullmatch(r"[-+]?\d+", s)
        if m:
            return int(s)
        m = re.findall(r"[-+]?\d+", s)
        if len(m) == 1:
            return int(m[0])
        if s in NUM_WORDS:
            return NUM_WORDS[s]
    return None


def norm_yes_no(v):
    if isinstance(v, bool):
        return "yes" if v else "no"
    if isinstance(v, str):
        s = _norm_token(v)
        if s in ("yes", "y", "true", "correct"):
            return "yes"
        if s in ("no", "n", "false", "incorrect"):
            return "no"
        m = re.match(r"^(yes|no)\b", s)
        if m:
            return m.group(1)
    return None


def norm_choice(v, options):
    if not isinstance(v, str) or not options:
        return None
    s = _norm_token(v)
    opts = list(options)
    lower = {o.lower(): o for o in opts}
    if s in lower:
        return lower[s]
    s2 = s.replace("-", "_").replace(" ", "_")
    if s2 in lower:
        return lower[s2]
    if s in SYNONYMS and SYNONYMS[s] in lower:
        return lower[SYNONYMS[s]]
    hits = {o for o in opts if re.search(rf"\b{re.escape(o.replace('_', ' '))}\b", s.replace("_", " "), re.I)}
    hits |= {SYNONYMS[k] for k in SYNONYMS if SYNONYMS[k] in lower and re.search(rf"\b{re.escape(k)}\b", s)}
    if len(hits) == 1:
        return lower[next(iter(hits)).lower()] if next(iter(hits)).lower() in lower else None
    return None


def norm_label(v):
    if not isinstance(v, str):
        return None
    s = v.strip().strip("\"'.").upper().replace(" ", "")
    m = re.fullmatch(r"[A-Z]{1,2}\d{1,3}", s)
    if m:
        return s
    found = re.findall(r"\b[A-Z]{1,2}\d{1,3}\b", v.upper())
    return found[0] if len(set(found)) == 1 else None


def norm_bbox(v, width: int | None = None, height: int | None = None):
    if isinstance(v, dict):
        keys = [("x1", "y1", "x2", "y2"), ("xmin", "ymin", "xmax", "ymax")]
        for ks in keys:
            if all(k in v for k in ks):
                v = [v[k] for k in ks]
                break
    if isinstance(v, str):
        nums = re.findall(r"[-+]?\d*\.?\d+", v)
        v = [float(n) for n in nums] if len(nums) == 4 else None
    if not isinstance(v, (list, tuple)) or len(v) != 4:
        return None
    try:
        b = [float(x) for x in v]
    except (TypeError, ValueError):
        return None
    if max(b) > 1.5 and width and height:  # pixel coordinates -> normalize
        b = [b[0] / width, b[1] / height, b[2] / width, b[3] / height]
    if max(b) > 1.5 or min(b) < -0.05:
        return None
    x1, x2 = sorted((b[0], b[2]))
    y1, y2 = sorted((b[1], b[3]))
    if x2 - x1 <= 0 or y2 - y1 <= 0:
        return None
    return [round(max(0, x1), 4), round(max(0, y1), 4), round(min(1, x2), 4), round(min(1, y2), 4)]


def norm_structured(v, schema: dict):
    if not isinstance(v, dict) or not schema:
        return None
    out = {}
    lowered = {str(k).lower().strip(): val for k, val in v.items()}
    for key, kind in schema.items():
        if key.lower() not in lowered:
            return None
        val = lowered[key.lower()]
        if kind == "integer":
            nv = norm_integer(val)
        elif kind == "yes|no":
            nv = norm_yes_no(val)
        else:
            nv = norm_choice(val if isinstance(val, str) else str(val), kind.split("|"))
        if nv is None:
            return None
        out[key] = nv
    return out


_NUM_RE = re.compile(r"[-+]?\d*\.?\d+(?:[eE][-+]?\d+)?")


def norm_number(v):
    """Parse one real number. Accepts '1,234.5', '42%', '$12', '−3' (unicode minus); rejects ranges/several numbers."""
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v) if v == v and abs(v) != float("inf") else None
    if isinstance(v, str):
        s = v.strip().replace("\u2212", "-").replace("\u2013", "-")
        s = re.sub(r"(?<=\d),(?=\d{3}\b)", "", s)
        nums = _NUM_RE.findall(s)
        if len(nums) == 1:
            return float(nums[0])
        w = _norm_token(s)
        if w in NUM_WORDS:
            return float(NUM_WORDS[w])
    return None


def norm_text(v):
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        v = str(v)
    if not isinstance(v, str) or not v.strip():
        return None
    return v.strip()


def canonical_text(s) -> str:
    """Normalisation used to compare free-text labels: case, quotes, punctuation, whitespace, '&' vs 'and'."""
    t = str(s).lower().replace("&", " and ")
    t = re.sub(r"^\s*(the\s+)?(chart\s+)?title\s*(is)?\s*[:\-]?\s*", "", t)
    t = re.sub(r"[\"'`\u2018\u2019\u201c\u201d]", "", t)
    t = re.sub(r"[^\w%$°()]+", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def norm_ranking(v, options):
    if not options:
        return None
    if isinstance(v, str):
        j = None
        try:
            j = json.loads(v)
        except Exception:
            pass
        v = j if isinstance(j, list) else [x for x in re.split(r"\s*(?:,|;|>|\n|\bthen\b|→|->)\s*", v) if x.strip()]
    if not isinstance(v, (list, tuple)):
        return None
    out = []
    for item in v:
        c = norm_choice(str(item), options)
        if c is None:
            return None
        out.append(c)
    if len(out) != len(options) or len(set(out)) != len(out):
        return None
    return out


def normalize_answer(value, answer_type: str, options=None, schema=None, width=None, height=None):
    if answer_type == "integer":
        return norm_integer(value)
    if answer_type == "yes_no":
        return norm_yes_no(value)
    if answer_type == "choice":
        return norm_choice(value, options)
    if answer_type == "label":
        return norm_label(value)
    if answer_type == "bbox":
        return norm_bbox(value, width, height)
    if answer_type == "number":
        return norm_number(value)
    if answer_type == "text":
        return norm_text(value)
    if answer_type == "ranking":
        return norm_ranking(value, options)
    if answer_type == "structured":
        if isinstance(value, str):
            j = extract_json(value)
            value = j if isinstance(j, dict) else value
        return norm_structured(value, schema or {})
    return None


def parse_response(raw: str | None, answer_type: str, options=None, schema=None, width=None, height=None) -> ParsedAnswer:
    if raw is None or not str(raw).strip():
        return ParsedAnswer("invalid_format", notes=["empty response"])
    text = str(raw)
    obj = extract_json(text)
    if isinstance(obj, dict) and "answer" in obj:
        ans = normalize_answer(obj.get("answer"), answer_type, options, schema, width, height)
        conf = obj.get("confidence")
        try:
            conf = float(conf) if conf is not None else None
            if conf is not None and 1 < conf <= 100:
                conf = conf / 100
            if conf is not None and not (0 <= conf <= 1):
                conf = None
        except (TypeError, ValueError):
            conf = None
        ev = norm_bbox(obj.get("evidence_bbox"), width, height) if obj.get("evidence_bbox") is not None else None
        desc = obj.get("evidence_description")
        if ans is None:
            return ParsedAnswer("invalid_format", None, conf, ev, desc if isinstance(desc, str) else None,
                                notes=["answer field could not be normalised"])
        return ParsedAnswer("ok", ans, conf, ev, desc if isinstance(desc, str) else None)
    if answer_type == "structured" and isinstance(obj, dict):
        ans = norm_structured(obj, schema or {})
        if ans is not None:
            return ParsedAnswer("ok", ans, notes=["structured object without answer wrapper"])
    if REFUSAL_PATTERNS.search(text) or text.startswith("REFUSAL"):
        return ParsedAnswer("refusal", notes=["refusal detected"])
    # fallback: free-text answer (only when exactly one candidate can be read)
    cand = None
    t = _strip_fences(text)
    m = re.search(r"answer\s*[:=]\s*(.+)", t, re.I)
    body = m.group(1).strip().splitlines()[0] if m else t.strip()
    if answer_type in ("integer", "yes_no", "choice", "label", "bbox", "number", "text", "ranking"):
        cand = normalize_answer(body, answer_type, options, schema, width, height)
        if cand is None and answer_type == "yes_no":
            words = set(re.findall(r"\b(yes|no)\b", t.lower()))
            cand = words.pop() if len(words) == 1 else None
    if cand is not None:
        return ParsedAnswer("ok", cand, notes=["fallback_text_parse"])
    return ParsedAnswer("invalid_format", notes=["no parseable answer"])
