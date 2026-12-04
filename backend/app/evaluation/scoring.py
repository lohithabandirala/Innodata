"""Provider-independent scoring, failure classification and aggregate metrics."""
from __future__ import annotations

import math
import random
from collections import Counter, defaultdict
from dataclasses import dataclass

from app.core.config import load_yaml_config
from app.ground_truth.engine import iou

DEFAULT_WEIGHTS = {
    "object_recognition": 0.10, "defect_detection": 0.15, "counting": 0.15, "localization": 0.15,
    "orientation": 0.10, "spatial_reasoning": 0.15, "comparative_reasoning": 0.10, "multi_step_reasoning": 0.10,
}
FAILURE_CATEGORIES = [
    "object_missed", "incorrect_object_type", "counting_error", "defect_not_detected", "incorrect_defect_classification",
    "incorrect_position", "incorrect_orientation", "incorrect_spatial_relation", "reasoning_failure",
    "unsupported_or_hallucinated_observation", "invalid_response_format", "api_failure",
    # chart-understanding failures
    "chart_wrong_element", "chart_value_misread", "chart_order_error", "chart_trend_error", "chart_text_misread",
]
DEFAULT_CHART_WEIGHTS = {"chart_extremum": 0.20, "chart_value_reading": 0.20, "chart_comparison": 0.15, "chart_counting": 0.15,
                         "chart_ranking": 0.10, "chart_trend": 0.10, "chart_text_reading": 0.10}


def is_chart_capability(cap: str) -> bool:
    return str(cap).startswith("chart_")


def chart_scoring() -> dict:
    from app.chart_generator.config import chart_config
    return chart_config()["scoring"]


def numeric_tolerance(gold: float, tags: dict, sc: dict | None = None) -> float:
    """Tolerance for a numeric chart answer: max(rel_tol*|gold|, abs_frac*axis_span*tol_scale); pie percentages use
    an absolute percentage-point band. All knobs live in config/charts.yaml (scoring)."""
    sc = sc or chart_scoring()
    if tags.get("percent"):
        return float(sc["percent_abs_tol"])
    span = float(tags.get("axis_span") or 0)
    return max(float(sc["numeric_rel_tol"]) * abs(float(gold)), float(sc["numeric_abs_tol_frac"]) * span * float(tags.get("tol_scale", 1.0)))


def kendall_tau(gold: list, pred: list) -> float:
    pos = {x: i for i, x in enumerate(pred)}
    n = len(gold)
    if n < 2 or set(gold) != set(pred):
        return -1.0
    conc = disc = 0
    for i in range(n):
        for j in range(i + 1, n):
            if pos[gold[i]] < pos[gold[j]]:
                conc += 1
            else:
                disc += 1
    return (conc - disc) / (n * (n - 1) / 2)


def text_match(gold, pred) -> bool:
    from app.evaluation.parsing import canonical_text
    return canonical_text(gold) == canonical_text(pred)


def scoring_policy() -> dict:
    cfg = load_yaml_config("models.yaml").get("scoring", {})
    w = {**DEFAULT_WEIGHTS, **(cfg.get("weights") or {})}
    try:
        cw = {**DEFAULT_CHART_WEIGHTS, **(chart_scoring().get("weights") or {})}
    except Exception:  # pragma: no cover - config optional
        cw = dict(DEFAULT_CHART_WEIGHTS)
    return {"weights": w, "chart_weights": cw, "iou_threshold": float(cfg.get("iou_threshold", 0.5)),
            "bootstrap_samples": int(cfg.get("bootstrap_samples", 1000))}


@dataclass
class ItemScore:
    is_correct: bool
    score: float
    abs_error: float | None = None
    iou: float | None = None
    failure_category: str | None = None


def score_item(capability: str, template_id: str, answer_type: str, gold, parsed_status: str, pred, tags: dict | None = None,
               iou_threshold: float = 0.5, provider_status: str = "ok") -> ItemScore:
    tags = tags or {}
    if provider_status in ("api_error", "timeout"):
        return ItemScore(False, 0.0, failure_category="api_failure")
    if parsed_status != "ok" or pred is None:
        return ItemScore(False, 0.0, failure_category="invalid_response_format")
    abs_err = None
    iou_v = None
    if answer_type == "bbox":
        iou_v = iou(gold, pred)
        correct = iou_v >= iou_threshold
        score = 1.0 if correct else 0.0
    elif answer_type == "integer":
        abs_err = float(abs(int(pred) - int(gold)))
        correct = abs_err == 0
        score = float(correct)
    elif answer_type == "structured":
        correct = isinstance(pred, dict) and all(pred.get(k) == v for k, v in gold.items())
        score = float(correct)
        if "count" in gold and isinstance(pred, dict) and isinstance(pred.get("count"), int):
            abs_err = float(abs(pred["count"] - gold["count"]))
    elif answer_type == "label":
        correct = str(pred).upper() == str(gold).upper()
        score = float(correct)
    elif answer_type == "number":
        abs_err = abs(float(pred) - float(gold))
        correct = abs_err <= numeric_tolerance(gold, tags) + 1e-9
        score = float(correct)
    elif answer_type == "text":
        correct = text_match(gold, pred)
        score = float(correct)
    elif answer_type == "ranking":
        correct = list(pred) == list(gold)
        score = round((kendall_tau(list(gold), list(pred)) + 1) / 2, 4)
    else:
        correct = pred == gold
        score = float(correct)
    return ItemScore(correct, score, abs_err, iou_v, None if correct else classify_failure(capability, template_id, answer_type, gold, pred, tags))


def classify_failure(capability, template_id, answer_type, gold, pred, tags) -> str:
    if is_chart_capability(capability):
        if capability == "chart_counting":
            if isinstance(pred, int) and isinstance(gold, int) and pred < gold:
                return "object_missed"
            return "counting_error"
        if capability == "chart_ranking":
            return "chart_order_error"
        if capability == "chart_trend":
            return "chart_trend_error"
        if capability == "chart_text_reading":
            return "chart_text_misread"
        if answer_type == "number":
            return "chart_value_misread"
        return "chart_wrong_element"
    if capability == "object_recognition":
        if template_id == "rec_point" or template_id == "rec_label" or template_id == "rec_near_ic":
            return "incorrect_object_type"
    if capability == "defect_detection":
        if answer_type == "yes_no":
            return "defect_not_detected" if gold == "yes" else "unsupported_or_hallucinated_observation"
        return "incorrect_defect_classification"
    if capability == "counting":
        if isinstance(pred, int) and isinstance(gold, int) and pred < gold:
            return "object_missed"
        if isinstance(pred, int) and isinstance(gold, int) and pred > gold and gold == 0:
            return "unsupported_or_hallucinated_observation"
        return "counting_error"
    if capability == "localization":
        return "incorrect_position"
    if capability == "orientation":
        return "incorrect_orientation"
    if capability == "spatial_reasoning":
        return "incorrect_spatial_relation"
    if capability == "multi_step_reasoning":
        if isinstance(gold, dict) and isinstance(pred, dict):
            if "count" in gold and pred.get("count") != gold["count"]:
                return "counting_error"
            if "component_type" in gold and pred.get("component_type") != gold["component_type"]:
                return "incorrect_object_type"
            if "quadrant" in gold and pred.get("quadrant") != gold["quadrant"]:
                return "incorrect_position"
        if answer_type == "yes_no" and gold == "no":
            return "defect_not_detected"
        return "reasoning_failure"
    if capability == "comparative_reasoning":
        return "reasoning_failure"
    return "reasoning_failure"


# ---------------------------------------------------------------------- aggregates
def bootstrap_ci(values: list[float], n: int = 1000, seed: int = 0, alpha: float = 0.05):
    if len(values) < 5:
        return None
    r = random.Random(seed)
    k = len(values)
    means = sorted(sum(values[r.randrange(k)] for _ in range(k)) / k for _ in range(n))
    lo = means[int(alpha / 2 * n)]
    hi = means[min(n - 1, int((1 - alpha / 2) * n))]
    return [round(lo, 4), round(hi, 4)]


def prf(pairs: list[tuple[str, str]], positive: str = "yes"):
    tp = sum(1 for g, p in pairs if g == positive and p == positive)
    fp = sum(1 for g, p in pairs if g != positive and p == positive)
    fn = sum(1 for g, p in pairs if g == positive and p != positive)
    prec = tp / (tp + fp) if tp + fp else 0.0
    rec = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * prec * rec / (prec + rec) if prec + rec else 0.0
    return {"precision": round(prec, 4), "recall": round(rec, 4), "f1": round(f1, 4), "support_positive": tp + fn}


def macro_prf(pairs: list[tuple[str, str]]):
    classes = sorted({g for g, _ in pairs})
    if not classes:
        return {"precision": 0.0, "recall": 0.0, "f1": 0.0}
    ps, rs, fs = [], [], []
    for c in classes:
        m = prf([(("yes" if g == c else "no"), ("yes" if p == c else "no")) for g, p in pairs])
        ps.append(m["precision"]); rs.append(m["recall"]); fs.append(m["f1"])
    return {"precision": round(sum(ps) / len(ps), 4), "recall": round(sum(rs) / len(rs), 4), "f1": round(sum(fs) / len(fs), 4),
            "classes": len(classes)}


def calibration(items: list[tuple[float, bool]], bins: int = 10):
    items = [(c, y) for c, y in items if c is not None]
    if not items:
        return None
    brier = sum((c - (1.0 if y else 0.0)) ** 2 for c, y in items) / len(items)
    table = []
    ece = 0.0
    for b in range(bins):
        lo, hi = b / bins, (b + 1) / bins
        sel = [(c, y) for c, y in items if (lo <= c < hi) or (b == bins - 1 and c == 1.0)]
        if not sel:
            continue
        conf = sum(c for c, _ in sel) / len(sel)
        acc = sum(1 for _, y in sel if y) / len(sel)
        ece += len(sel) / len(items) * abs(conf - acc)
        table.append({"bin": f"{lo:.1f}-{hi:.1f}", "confidence": round(conf, 4), "accuracy": round(acc, 4), "count": len(sel)})
    return {"brier": round(brier, 4), "ece": round(ece, 4), "n": len(items), "bins": table}


def aggregate(rows: list[dict], policy: dict | None = None) -> dict:
    """rows: dicts with capability, template_id, answer_type, gold, pred, is_correct, score, abs_error, iou,
    confidence, difficulty, failure_category, status, set_kind, pair_key, pair_role, question_id."""
    policy = policy or scoring_policy()
    has_pcb = any(not is_chart_capability(r["capability"]) for r in rows)
    has_chart = any(is_chart_capability(r["capability"]) for r in rows)
    # each domain's weights sum to 1; with both domains present they contribute equally after renormalisation
    weights = {**(policy["weights"] if has_pcb or not has_chart else {}),
               **(policy.get("chart_weights", DEFAULT_CHART_WEIGHTS) if has_chart else {})}
    by_cap: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        by_cap[r["capability"]].append(r)
    caps = {}
    for cap, rs in by_cap.items():
        acc_vals = [1.0 if r["is_correct"] else 0.0 for r in rs]
        m = {"n": len(rs), "accuracy": round(sum(acc_vals) / len(rs), 4), "ci95": bootstrap_ci(acc_vals, policy["bootstrap_samples"])}
        if cap == "object_recognition":
            m.update(macro_prf([(str(r["gold"]), str(r["pred"])) for r in rs]))
        if cap == "defect_detection":
            yn = [(r["gold"], r["pred"]) for r in rs if r["answer_type"] == "yes_no"]
            if yn:
                m.update({f"binary_{k}": v for k, v in prf(yn).items()})
            ty = [(str(r["gold"]), str(r["pred"])) for r in rs if r["answer_type"] == "choice"]
            if ty:
                m.update({f"type_macro_{k}": v for k, v in macro_prf(ty).items()})
        if cap == "counting":
            errs = [r["abs_error"] for r in rs if r["abs_error"] is not None]
            m["mae"] = round(sum(errs) / len(errs), 4) if errs else None
            m["exact_count_accuracy"] = m["accuracy"]
        if cap == "localization":
            ious = [r["iou"] for r in rs if r["answer_type"] == "bbox"]
            all_bbox = [r for r in rs if r["answer_type"] == "bbox"]
            m["mean_iou"] = round(sum(i or 0 for i in ious) / len(all_bbox), 4) if all_bbox else None
            reg = [r for r in rs if r["answer_type"] == "choice"]
            m["region_accuracy"] = round(sum(r["is_correct"] for r in reg) / len(reg), 4) if reg else None
            m["iou@0.5"] = round(sum(r["is_correct"] for r in all_bbox) / len(all_bbox), 4) if all_bbox else None
        if is_chart_capability(cap):
            num = [r for r in rs if r["answer_type"] == "number" and r["abs_error"] is not None]
            if num:
                m["mean_abs_error"] = round(sum(r["abs_error"] for r in num) / len(num), 4)
                rel = [r["abs_error"] / abs(float(r["gold"])) for r in num if float(r["gold"]) != 0]
                m["mean_rel_error"] = round(sum(rel) / len(rel), 4) if rel else None
            if cap == "chart_ranking":
                m["mean_kendall_score"] = round(sum(r.get("score", float(r["is_correct"])) for r in rs) / len(rs), 4)
            if cap == "chart_counting":
                errs = [r["abs_error"] for r in rs if r["abs_error"] is not None]
                m["mae"] = round(sum(errs) / len(errs), 4) if errs else None
        m["score"] = m["accuracy"]
        caps[cap] = m
    # macro overall: weighted mean over capabilities that have data; weights renormalised
    present = {c: w for c, w in weights.items() if c in caps}
    wsum = sum(present.values())
    overall = sum(caps[c]["score"] * w for c, w in present.items()) / wsum * 100 if wsum else None
    # bootstrap the overall by resampling within each capability
    ci = None
    if wsum and all(caps[c]["n"] >= 3 for c in present):
        r = random.Random(1)
        vals = []
        cap_vals = {c: [1.0 if x["is_correct"] else 0.0 for x in by_cap[c]] for c in present}
        for _ in range(policy["bootstrap_samples"]):
            s = 0.0
            for c, w in present.items():
                v = cap_vals[c]
                s += w * sum(v[r.randrange(len(v))] for _ in range(len(v))) / len(v)
            vals.append(s / wsum * 100)
        vals.sort()
        ci = [round(vals[int(0.025 * len(vals))], 2), round(vals[int(0.975 * len(vals)) - 1], 2)]
    by_diff = defaultdict(list)
    for r in rows:
        by_diff[r["difficulty"]].append(r["is_correct"])
    fails = Counter(r["failure_category"] for r in rows if r["failure_category"])
    # defect-type confusion (gold vs predicted category) for choice-type defect questions
    conf = Counter()
    for r in rows:
        if r["capability"] == "defect_detection" and r["answer_type"] == "choice":
            conf[(str(r["gold"]), str(r["pred"]) if r["pred"] is not None else "invalid")] += 1
    rec_conf = Counter()
    for r in rows:
        if r["capability"] == "object_recognition":
            rec_conf[(str(r["gold"]), str(r["pred"]) if r["pred"] is not None else "invalid")] += 1
    count_err = Counter()
    for r in rows:
        if r["answer_type"] == "integer" and r["pred"] is not None and r["capability"] in ("counting", "chart_counting"):
            count_err[int(r["pred"]) - int(r["gold"])] += 1
    ious = [round(r["iou"], 3) for r in rows if r["iou"] is not None]

    def _group(key):
        g = defaultdict(list)
        for r in rows:
            k = key(r)
            if k:
                g[k].append(r)
        return {k: {"n": len(v), "accuracy": round(sum(x["is_correct"] for x in v) / len(v), 4),
                    "mean_score": round(sum(x.get("score", float(x["is_correct"])) for x in v) / len(v), 4)} for k, v in sorted(g.items())}

    domain_scores = {}
    for dom, ws in (("pcb", policy["weights"]), ("chart", policy.get("chart_weights", DEFAULT_CHART_WEIGHTS))):
        pres = {c: w for c, w in ws.items() if c in caps}
        if pres:
            domain_scores[dom] = round(sum(caps[c]["score"] * w for c, w in pres.items()) / sum(pres.values()) * 100, 2)
    return {
        "overall_score": round(overall, 2) if overall is not None else None,
        "overall_ci95": ci,
        "weights_used": {c: round(w / wsum, 4) for c, w in present.items()} if wsum else {},
        "missing_capabilities": [c for c in weights if c not in caps],
        "capabilities": caps,
        "n_items": len(rows),
        "raw_accuracy": round(sum(r["is_correct"] for r in rows) / len(rows), 4) if rows else None,
        "by_difficulty": {d: {"n": len(v), "accuracy": round(sum(v) / len(v), 4)} for d, v in by_diff.items()},
        "failures": dict(fails),
        "defect_confusion": [{"gold": g, "pred": p, "count": c} for (g, p), c in sorted(conf.items())],
        "recognition_confusion": [{"gold": g, "pred": p, "count": c} for (g, p), c in sorted(rec_conf.items())],
        "count_error_distribution": {str(k): v for k, v in sorted(count_err.items())},
        "domain_scores": domain_scores,
        "by_domain": _group(lambda r: "chart" if is_chart_capability(r["capability"]) else "pcb"),
        "by_template": _group(lambda r: r.get("template_id")),
        "by_chart_type": _group(lambda r: r.get("chart_type") if is_chart_capability(r["capability"]) else None),
        "chart_template_by_type": _group(lambda r: f"{r.get('chart_type')}|{r.get('template_id')}" if is_chart_capability(r["capability"]) else None),
        "iou_values": ious,
        "calibration": calibration([(r["confidence"], r["is_correct"]) for r in rows]),
        "robustness": robustness(rows),
        "counterfactual": counterfactual(rows),
        "invalid_rate": round(sum(1 for r in rows if r["status"] in ("invalid_format", "refusal")) / len(rows), 4) if rows else None,
        "api_failure_rate": round(sum(1 for r in rows if r["status"] in ("api_error", "timeout")) / len(rows), 4) if rows else None,
    }


def robustness(rows: list[dict]):
    rob = [r for r in rows if r.get("set_kind") == "robustness"]
    if not rob:
        return None
    by_cond = defaultdict(list)
    for r in rob:
        by_cond[r.get("pair_role") or "?"].append(r["is_correct"])
    acc = {c: sum(v) / len(v) for c, v in by_cond.items()}
    base = acc.get("original")
    out = {}
    for c, v in by_cond.items():
        out[c] = {"n": len(v), "accuracy": round(acc[c], 4),
                  "retention": round(acc[c] / base, 4) if base else None}
    mean_ret = [o["retention"] for c, o in out.items() if c != "original" and o["retention"] is not None]
    return {"conditions": out, "mean_retention": round(sum(mean_ret) / len(mean_ret), 4) if mean_ret else None,
            "note": "retention = accuracy(condition) / accuracy(original); undefined when original accuracy is 0"}


def counterfactual(rows: list[dict]):
    cf = [r for r in rows if r.get("set_kind") == "counterfactual" and r.get("pair_key")]
    if not cf:
        return None
    by_key = defaultdict(dict)
    for r in cf:
        by_key[(r["pair_key"], r.get("repeat", 0))][r.get("pair_role")] = r
    both, sensitive, n = 0, 0, 0
    per_kind = defaultdict(lambda: {"pairs": 0, "both_correct": 0, "answer_changed": 0})
    for (key, _), d in by_key.items():
        a, b = d.get("A_original"), d.get("B_counterfactual")
        if not a or not b:
            continue
        n += 1
        kind = key.split(":")[1] if ":" in key else "?"
        pk = per_kind[kind]
        pk["pairs"] += 1
        if a["is_correct"] and b["is_correct"]:
            both += 1
            pk["both_correct"] += 1
        if a["pred"] is not None and b["pred"] is not None and a["pred"] != b["pred"]:
            sensitive += 1
            pk["answer_changed"] += 1
    if not n:
        return None
    return {"pairs": n, "pair_accuracy": round(both / n, 4), "sensitivity": round(sensitive / n, 4), "by_kind": dict(per_kind),
            "note": "pair_accuracy: both images answered correctly; sensitivity: model answer changed when the visual property changed"}
