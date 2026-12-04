"""Analytics queries that power the dashboard. Everything is computed from stored records."""
from __future__ import annotations

from collections import Counter, defaultdict

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.entities import (
    Dataset, DefectAnnotationRow, EvaluationRun, EvaluationScore, ImageSample, ModelConfiguration, ModelResponse, Question, ReferenceAnswer,
)

LEADER_CAPS = ["object_recognition", "defect_detection", "counting", "localization", "orientation", "spatial_reasoning",
               "comparative_reasoning", "multi_step_reasoning"]


def overview(db: Session) -> dict:
    n_img = db.query(func.count(ImageSample.id)).scalar()
    n_q = db.query(func.count(Question.id)).scalar()
    runs = db.query(EvaluationRun).order_by(EvaluationRun.created_at.desc()).all()
    completed = [r for r in runs if r.status == "completed"]
    evaluated_models = {m for r in completed for m in r.model_ids}
    real_models = {m for m in evaluated_models if not (db.get(ModelConfiguration, m) and db.get(ModelConfiguration, m).is_mock)}
    q_caps = dict(db.query(Question.capability, func.count()).group_by(Question.capability).all())
    q_diff = dict(db.query(Question.difficulty, func.count()).group_by(Question.difficulty).all())
    defects = dict(db.query(DefectAnnotationRow.category, func.count()).group_by(DefectAnnotationRow.category).all())
    datasets = db.query(Dataset).order_by(Dataset.created_at.desc()).all()
    activity = Counter()
    for r in runs:
        activity[(r.created_at.date().isoformat() if r.created_at else "?")] += r.processed
    latest = completed[0] if completed else None
    return {
        "total_images": n_img, "total_questions": n_q, "total_datasets": len(datasets),
        "evaluated_models": len(evaluated_models), "evaluated_real_models": len(real_models),
        "completed_runs": len(completed), "total_runs": len(runs),
        "total_responses": db.query(func.count(ModelResponse.id)).scalar(),
        "question_distribution": q_caps, "difficulty_distribution": q_diff, "defect_distribution": defects,
        "datasets": [{"id": d.id, "name": d.name, "version": d.version, "status": d.status, "images": (d.stats or {}).get("images"),
                      "questions": (d.stats or {}).get("questions"), "created_at": d.created_at} for d in datasets],
        "activity": [{"date": k, "responses": v} for k, v in sorted(activity.items())],
        "latest_run": None if not latest else {"id": latest.id, "dataset_id": latest.dataset_id, "models": latest.model_ids,
                                               "completed_at": latest.completed_at, "is_mock": latest.is_mock, "processed": latest.processed},
    }


def latest_scores(db: Session, dataset_id: str | None = None) -> list[tuple[EvaluationRun, EvaluationScore, ModelConfiguration]]:
    q = (db.query(EvaluationRun, EvaluationScore).join(EvaluationScore, EvaluationScore.run_id == EvaluationRun.id)
         .filter(EvaluationRun.status == "completed", EvaluationScore.scope == "overall"))
    if dataset_id:
        q = q.filter(EvaluationRun.dataset_id == dataset_id)
    best: dict[tuple[str, str], tuple] = {}
    for run, sc in q.order_by(EvaluationRun.completed_at.asc()).all():
        best[(run.dataset_id, sc.model_config_id)] = (run, sc)   # later runs overwrite -> latest
    out = []
    for (_, mid), (run, sc) in best.items():
        out.append((run, sc, db.get(ModelConfiguration, mid)))
    return out


def leaderboard(db: Session, dataset_id: str | None = None, include_mock: bool = True) -> dict:
    rows = []
    for run, sc, mc in latest_scores(db, dataset_id):
        if mc is None:
            continue
        m = sc.metrics
        if not m.get("n_items"):
            continue
        if mc.is_mock and not include_mock:
            continue
        caps = m.get("capabilities", {})
        rob = (m.get("robustness") or {}).get("mean_retention")
        rows.append({
            "model_config_id": mc.id, "provider": mc.provider, "model": mc.display_name, "model_id": mc.model_id, "is_mock": mc.is_mock,
            "run_id": run.id, "dataset_id": run.dataset_id, "overall_score": m.get("overall_score"), "overall_ci95": m.get("overall_ci95"),
            "n_items": m.get("n_items"), "invalid_rate": m.get("invalid_rate"), "api_failure_rate": m.get("api_failure_rate"),
            "missing_capabilities": m.get("missing_capabilities", []),
            **{c: (caps.get(c) or {}).get("score") for c in LEADER_CAPS}, "robustness": rob,
            "pcb_score": (m.get("domain_scores") or {}).get("pcb"), "chart_score": (m.get("domain_scores") or {}).get("chart"),
            "completed_at": run.completed_at,
        })
    real = sorted([r for r in rows if not r["is_mock"] and r["overall_score"] is not None], key=lambda r: -r["overall_score"])
    for i, r in enumerate(real, 1):
        r["rank"] = i
    for r in rows:
        r.setdefault("rank", None)  # mock baselines are reference points, never ranked
    rows.sort(key=lambda r: (r["is_mock"], r["rank"] or 10_000, -(r["overall_score"] or 0)))
    return {"rows": rows, "ranked_models": len(real),
            "note": "Ranks are assigned only to non-mock models with completed evaluation results. Mock baselines are shown for reference."}


def capabilities(db: Session, dataset_id: str | None = None) -> dict:
    out = []
    for run, sc, mc in latest_scores(db, dataset_id):
        if mc is None:
            continue
        m = sc.metrics
        out.append({"model_config_id": mc.id, "model": mc.display_name, "is_mock": mc.is_mock, "run_id": run.id,
                    "capabilities": m.get("capabilities"), "by_difficulty": m.get("by_difficulty"), "calibration": m.get("calibration"),
                    "count_error_distribution": m.get("count_error_distribution"), "iou_values": m.get("iou_values"),
                    "defect_confusion": m.get("defect_confusion"), "recognition_confusion": m.get("recognition_confusion"),
                    "failures": m.get("failures"), "counterfactual": m.get("counterfactual"), "robustness": m.get("robustness"),
                    "overall_score": m.get("overall_score"), "domain_scores": m.get("domain_scores"), "by_domain": m.get("by_domain"),
                    "by_template": m.get("by_template"), "by_chart_type": m.get("by_chart_type"),
                    "chart_template_by_type": m.get("chart_template_by_type")})
    return {"models": out}


def robustness(db: Session, dataset_id: str | None = None) -> dict:
    return {"models": [{"model_config_id": mc.id, "model": mc.display_name, "is_mock": mc.is_mock, "robustness": sc.metrics.get("robustness"),
                        "counterfactual": sc.metrics.get("counterfactual")}
                       for run, sc, mc in latest_scores(db, dataset_id) if mc]}


def failures(db: Session, run_id: str | None = None, model_id: str | None = None, capability: str | None = None,
             failure_category: str | None = None, limit: int = 60, offset: int = 0) -> dict:
    q = (db.query(ModelResponse, Question, ReferenceAnswer, ImageSample)
         .join(Question, Question.id == ModelResponse.question_id)
         .join(ReferenceAnswer, ReferenceAnswer.question_id == Question.id)
         .join(ImageSample, ImageSample.id == Question.sample_id)
         .filter(ModelResponse.is_correct.is_(False)))
    if run_id:
        q = q.filter(ModelResponse.run_id == run_id)
    if model_id:
        q = q.filter(ModelResponse.model_config_id == model_id)
    if capability:
        q = q.filter(Question.capability == capability)
    if failure_category:
        q = q.filter(ModelResponse.failure_category == failure_category)
    total = q.count()
    items = []
    for r, qq, ref, s in q.order_by(ModelResponse.id.desc()).offset(offset).limit(limit).all():
        items.append({"response_id": r.id, "run_id": r.run_id, "model_config_id": r.model_config_id, "question_id": qq.id,
                      "sample_id": s.id, "board_id": s.board_id, "capability": qq.capability, "template_id": qq.template_id,
                      "question_text": qq.question_text, "answer_type": qq.answer_type, "gold_answer": ref.gold_answer,
                      "model_answer": r.parsed_answer, "raw_response": (r.raw_response or "")[:1000], "status": r.status,
                      "failure_category": r.failure_category, "evidence_bbox": ref.evidence_bbox, "model_evidence_bbox": r.evidence_bbox,
                      "iou": r.iou, "difficulty": qq.difficulty, "width": s.width, "height": s.height, "domain": s.domain or "pcb",
                      "chart_type": (ref.tags or {}).get("chart_type")})
    return {"total": total, "items": items}


def compare_question(db: Session, question_id: str) -> dict:
    q = db.get(Question, question_id)
    if not q:
        return {}
    ref = db.get(ReferenceAnswer, question_id)
    rs = db.query(ModelResponse).filter(ModelResponse.question_id == question_id).order_by(ModelResponse.created_at.desc()).all()
    seen = set()
    out = []
    for r in rs:
        key = (r.model_config_id, r.repeat_index)
        if key in seen:
            continue
        seen.add(key)
        mc = db.get(ModelConfiguration, r.model_config_id)
        out.append({"model_config_id": r.model_config_id, "model": mc.display_name if mc else r.model_config_id, "is_mock": bool(mc and mc.is_mock),
                    "repeat": r.repeat_index, "answer": r.parsed_answer, "raw_response": (r.raw_response or "")[:800], "is_correct": r.is_correct,
                    "failure_category": r.failure_category, "confidence": r.confidence, "evidence_bbox": r.evidence_bbox, "run_id": r.run_id})
    return {"question": {"id": q.id, "text": q.question_text, "capability": q.capability, "answer_type": q.answer_type,
                         "sample_id": q.sample_id}, "gold_answer": ref.gold_answer if ref else None,
            "evidence_bbox": ref.evidence_bbox if ref else None, "responses": out}


def difficulty_vs_accuracy(db: Session, dataset_id: str | None = None) -> list[dict]:
    out = []
    for run, sc, mc in latest_scores(db, dataset_id):
        if not mc:
            continue
        for d, v in (sc.metrics.get("by_difficulty") or {}).items():
            out.append({"model": mc.display_name, "difficulty": d, "accuracy": v["accuracy"], "n": v["n"], "is_mock": mc.is_mock})
    return out
