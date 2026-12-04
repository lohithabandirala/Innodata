"""Research report generation (Markdown + JSON). Every number comes from stored results."""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.evaluation.scoring import scoring_policy
from app.models.entities import Dataset, EvaluationRun, EvaluationScore, ExperimentReport, ModelConfiguration

CAP_NAMES = {
    "object_recognition": "Object recognition", "defect_detection": "Defect detection", "counting": "Counting",
    "localization": "Localization", "orientation": "Orientation", "spatial_reasoning": "Spatial reasoning",
    "comparative_reasoning": "Comparative reasoning", "multi_step_reasoning": "Multi-step reasoning",
}

LIMITATIONS = [
    "All images are procedurally rendered by a 2.5D Pillow/OpenCV renderer. Results measure visual understanding of this synthetic "
    "domain and are NOT equivalent to industrial AOI deployment performance.",
    "The renderer models solder-mask texture, lighting gradients, glare, shadows, perspective, blur, noise, resolution loss and occlusion, "
    "but not true 3D geometry, subsurface materials or real optics.",
    "Question templates are deterministic; models could in principle learn template-specific priors. Splits are by board design to limit leakage.",
    "Difficulty levels are computed from measured visual properties with documented thresholds; they are a benchmark policy, not a universal scale.",
    "Capability weights in the overall score are the benchmark's chosen policy (configurable), not a scientifically universal weighting.",
    "Small per-capability sample sizes give wide confidence intervals; treat differences inside overlapping 95% CIs as inconclusive.",
]
FUTURE = [
    "Blender/BlenderProc photorealistic backend with physically based materials and depth maps.",
    "Larger hidden test split with periodic rotation of templates to resist overfitting.",
    "Real-image transfer evaluation on licensed public datasets (e.g. VisA PCB1-4) using only their official annotations.",
    "Additional image families (connectors close-ups, BGA X-ray, through-hole boards) and question types (measurement, reading part codes).",
    "Human baseline accuracy on the same stratified sample.",
]


def _fmt(v, pct=False):
    if v is None:
        return "—"
    return f"{v * 100:.1f}%" if pct else (f"{v:.2f}" if isinstance(v, float) else str(v))


def build_report(db: Session, run_id: str) -> tuple[str, dict]:
    run = db.get(EvaluationRun, run_id)
    if run is None:
        raise KeyError(run_id)
    ds = db.get(Dataset, run.dataset_id)
    scores = db.query(EvaluationScore).filter(EvaluationScore.run_id == run_id, EvaluationScore.scope == "overall").all()
    models = {s.model_config_id: db.get(ModelConfiguration, s.model_config_id) for s in scores}
    policy = scoring_policy()
    stats = ds.stats or {}
    data = {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "run_id": run.id, "dataset_id": ds.id, "dataset_version": ds.version,
        "generator_version": ds.generator_version, "question_template_version": ds.question_template_version,
        "run_status": run.status, "run_settings": run.settings, "versions": run.versions, "is_mock_run": run.is_mock,
        "dataset_stats": stats, "scoring_policy": policy,
        "models": [{"model_config_id": s.model_config_id, "display_name": models[s.model_config_id].display_name if models[s.model_config_id] else s.model_config_id,
                    "is_mock": bool(models[s.model_config_id] and models[s.model_config_id].is_mock), "metrics": s.metrics} for s in scores],
        "limitations": LIMITATIONS, "future_improvements": FUTURE,
    }
    L = []
    L.append("# BoardSight-Bench Research Report")
    L.append(f"_Run `{run.id}` on dataset `{ds.name}` v{ds.version} (`{ds.id}`), generated {data['generated_at']}._\n")
    if run.is_mock or any(m["is_mock"] for m in data["models"]):
        L.append("> **Demo-mode notice:** this run includes MOCK baselines (random/constant answer generators that never see the image). "
                 "Their numbers are chance-level references, not frontier-model results.\n")
    L.append("## 1. Objective")
    L.append("Measure whether multimodal models genuinely understand complex industrial images (PCB inspection) — exact counting, "
             "fine-grained defect identification, spatial relations, orientation, localization and multi-step reasoning — rather than "
             "recognising familiar objects.\n")
    L.append("## 2. Methodology")
    L.append("- Scenes are procedurally generated from seeded scene specifications; defects are injected under explicit feasibility rules.\n"
             "- Rendering pushes instance/defect masks through the same camera homography as the image; occluders are subtracted.\n"
             "- Reference answers are computed by a deterministic ground-truth engine from the scene graph and rendered masks — no model is consulted.\n"
             "- Questions come from deterministic templates; candidates whose answer is not uniquely supported by visible evidence are rejected.\n"
             f"- Models receive only the image and the question text, at temperature 0 where supported, and must answer in JSON.\n"
             f"- Overall score = weighted macro-average of capability accuracies (weights: "
             + ", ".join(f"{CAP_NAMES[k]} {v:.0%}" for k, v in policy['weights'].items()) + "); 95% CIs by bootstrap.\n")
    L.append("## 3. Dataset characteristics")
    L.append(f"- Images: {stats.get('images')} ({stats.get('defective_images')} defective, {stats.get('normal_images')} defect-free controls)")
    L.append(f"- Questions: {stats.get('questions')} — by capability: " + ", ".join(f"{k}: {v}" for k, v in (stats.get('by_capability') or {}).items()))
    L.append(f"- Question difficulty: " + ", ".join(f"{k}: {v}" for k, v in (stats.get('by_difficulty') or {}).items()))
    L.append(f"- Defects injected: " + ", ".join(f"{k}: {v}" for k, v in (stats.get('defects_by_category') or {}).items()))
    L.append(f"- Counterfactual pairs: {stats.get('counterfactual_pairs')}; robustness groups: {stats.get('robustness_groups')}; "
             f"rejected question candidates: {stats.get('rejected_candidates')}")
    L.append(f"- Questions evaluated in this run: {run.total // max(1, len(run.model_ids) * run.settings.get('repeats', 1))} per model\n")
    L.append("## 4. Visual capabilities evaluated")
    L.append(", ".join(CAP_NAMES.values()) + ".\n")
    L.append("## 5. Model comparison")
    if not data["models"]:
        L.append("_No scored models in this run._\n")
    else:
        hdr = "| Model | Overall (0-100) | 95% CI | " + " | ".join(CAP_NAMES.values()) + " | Invalid | API fail |"
        L.append(hdr)
        L.append("|" + "---|" * (hdr.count("|") - 1))
        for m in sorted(data["models"], key=lambda m: -(m["metrics"].get("overall_score") or 0)):
            mm = m["metrics"]
            caps = mm.get("capabilities", {})
            name = m["display_name"] + (" (mock)" if m["is_mock"] else "")
            ci = mm.get("overall_ci95")
            L.append(f"| {name} | {_fmt(mm.get('overall_score'))} | {('%.1f–%.1f' % tuple(ci)) if ci else '—'} | "
                     + " | ".join(_fmt((caps.get(c) or {}).get('score'), True) for c in CAP_NAMES) +
                     f" | {_fmt(mm.get('invalid_rate'), True)} | {_fmt(mm.get('api_failure_rate'), True)} |")
        L.append("")
    L.append("## 6. Category-wise findings")
    for m in data["models"]:
        mm = m["metrics"]
        caps = mm.get("capabilities", {})
        L.append(f"### {m['display_name']}{' (mock)' if m['is_mock'] else ''}")
        for c, name in CAP_NAMES.items():
            cm = caps.get(c)
            if not cm:
                L.append(f"- {name}: no questions in this run")
                continue
            extra = []
            if c == "counting" and cm.get("mae") is not None:
                extra.append(f"MAE {cm['mae']:.2f}")
            if c == "localization":
                if cm.get("mean_iou") is not None:
                    extra.append(f"mean IoU {cm['mean_iou']:.3f}")
                if cm.get("region_accuracy") is not None:
                    extra.append(f"region acc {cm['region_accuracy']:.1%}")
            if c == "defect_detection" and cm.get("binary_f1") is not None:
                extra.append(f"binary P/R/F1 {cm['binary_precision']:.2f}/{cm['binary_recall']:.2f}/{cm['binary_f1']:.2f}")
            if c == "object_recognition" and cm.get("f1") is not None:
                extra.append(f"macro F1 {cm['f1']:.2f}")
            ci = cm.get("ci95")
            L.append(f"- {name}: accuracy {cm['accuracy']:.1%} (n={cm['n']}{', CI ' + format(ci[0], '.0%') + '–' + format(ci[1], '.0%') if ci else ''})"
                     + (f"; {', '.join(extra)}" if extra else ""))
        bd = mm.get("by_difficulty") or {}
        if bd:
            L.append("- By difficulty: " + ", ".join(f"{k} {v['accuracy']:.1%} (n={v['n']})" for k, v in sorted(bd.items())))
        cal = mm.get("calibration")
        if cal:
            L.append(f"- Calibration: Brier {cal['brier']:.3f}, ECE {cal['ece']:.3f} (n={cal['n']})")
        L.append("")
    chart_models = [m for m in data["models"] if (m["metrics"].get("by_chart_type") or {})]
    if chart_models:
        L.append("## 6b. Chart understanding (domain = chart)")
        L.append("Reference answers for charts are computed from the chart specification (exact data values); numeric answers are scored "
                 "with the tolerance in config/charts.yaml.\n")
        for m in chart_models:
            mm = m["metrics"]
            L.append(f"### {m['display_name']}{' (mock)' if m['is_mock'] else ''} — chart score {_fmt((mm.get('domain_scores') or {}).get('chart'))}")
            L.append("- By chart type: " + ", ".join(f"{k} {v['accuracy']:.1%} (n={v['n']})" for k, v in mm["by_chart_type"].items()))
            tpl = {k: v for k, v in (mm.get("by_template") or {}).items() if k.startswith("chart_")}
            L.append("- By template: " + ", ".join(f"{k.removeprefix('chart_')} {v['accuracy']:.0%} (n={v['n']})" for k, v in tpl.items()))
            for c, cm in (mm.get("capabilities") or {}).items():
                if c.startswith("chart_") and cm.get("mean_abs_error") is not None:
                    L.append(f"- {c}: mean absolute error {cm['mean_abs_error']:.2f}" +
                             (f", mean relative error {cm['mean_rel_error']:.1%}" if cm.get("mean_rel_error") is not None else ""))
        L.append("")
    L.append("## 7. Failure analysis")
    for m in data["models"]:
        f = m["metrics"].get("failures") or {}
        if f:
            L.append(f"- {m['display_name']}: " + ", ".join(f"{k.replace('_', ' ')} {v}" for k, v in sorted(f.items(), key=lambda kv: -kv[1])))
    L.append("")
    L.append("## 8. Robustness and counterfactual findings")
    for m in data["models"]:
        rob = m["metrics"].get("robustness")
        cf = m["metrics"].get("counterfactual")
        if rob:
            L.append(f"- {m['display_name']} robustness (accuracy, retention vs original): " + ", ".join(
                f"{k} {v['accuracy']:.0%}/{_fmt(v['retention'])}" for k, v in rob["conditions"].items()))
        if cf:
            L.append(f"- {m['display_name']} counterfactual: pair accuracy {cf['pair_accuracy']:.0%}, sensitivity {cf['sensitivity']:.0%} over {cf['pairs']} pairs")
    if not any(m["metrics"].get("robustness") or m["metrics"].get("counterfactual") for m in data["models"]):
        L.append("- No robustness or counterfactual questions were included in this run.")
    L.append("")
    L.append("## 9. Limitations")
    L.extend(f"- {x}" for x in LIMITATIONS)
    L.append("\n## 10. Future improvements")
    L.extend(f"- {x}" for x in FUTURE)
    md = "\n".join(L) + "\n"
    db.add(ExperimentReport(run_id=run_id, markdown=md, data=data))
    db.commit()
    return md, data
