from __future__ import annotations

import csv
import io

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import PlainTextResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import get_db, require_inspector
from app.evaluation.registry import PROVIDER_KEY_ENV, key_present, provider_status, sync_registry
from app.evaluation.providers.adapters import PROVIDERS
from app.evaluation.runner import RunRequest, cancel_run, create_run, start_run_async
from app.models.entities import EvaluationRun, EvaluationScore, ModelConfiguration, ModelResponse, Question, ReferenceAnswer
from app.services import analytics
from app.services.exports import dataset_zip, evaluation_export
from app.services.report import build_report

router = APIRouter(prefix="/api", tags=["evaluation"])


# ---------------------------------------------------------------- models
def _mc(m: ModelConfiguration) -> dict:
    return {"id": m.id, "provider": m.provider, "model_id": m.model_id, "display_name": m.display_name, "base_url": m.base_url,
            "api_key_env": m.api_key_env, "settings": m.settings, "is_mock": m.is_mock, "enabled": m.enabled, "ready": key_present(m) and m.enabled}


@router.get("/models")
def list_models(db: Session = Depends(get_db)):
    return [_mc(m) for m in db.query(ModelConfiguration).order_by(ModelConfiguration.is_mock, ModelConfiguration.provider).all()]


class ModelConfigIn(BaseModel):
    provider: str
    model_id: str = Field(..., min_length=1, max_length=128)
    display_name: str | None = None
    base_url: str | None = None
    api_key_env: str | None = Field(None, pattern=r"^[A-Z][A-Z0-9_]{1,63}$")
    settings: dict = Field(default_factory=dict)
    enabled: bool = True


@router.post("/models/configure")
def configure_model(body: ModelConfigIn, db: Session = Depends(get_db)):
    """Register or update a model. API keys are never accepted here: name the backend env var instead."""
    if body.provider not in PROVIDERS:
        raise HTTPException(400, f"provider must be one of {sorted(PROVIDERS)}")
    if any(k.lower() in ("api_key", "key", "token", "secret") for k in body.settings):
        raise HTTPException(400, "do not send secrets; set them as backend environment variables")
    if body.base_url and not body.base_url.startswith(("http://", "https://")):
        raise HTTPException(400, "base_url must be http(s)")
    mid = f"{body.provider}:{body.model_id}"
    row = db.get(ModelConfiguration, mid) or ModelConfiguration(id=mid)
    row.provider, row.model_id = body.provider, body.model_id
    row.display_name = body.display_name or body.model_id
    row.base_url = body.base_url
    row.api_key_env = body.api_key_env or PROVIDER_KEY_ENV.get(body.provider)
    row.settings, row.enabled, row.is_mock = body.settings, body.enabled, body.provider.startswith("mock")
    db.merge(row)
    db.commit()
    return _mc(db.get(ModelConfiguration, mid))


@router.get("/providers/status")
def providers(db: Session = Depends(get_db)):
    return provider_status(db)


@router.post("/models/reload")
def reload_models(db: Session = Depends(get_db)):
    sync_registry(db)
    return list_models(db)


# ---------------------------------------------------------------- evaluations
def _run(r: EvaluationRun) -> dict:
    return {"id": r.id, "dataset_id": r.dataset_id, "model_ids": r.model_ids, "settings": r.settings, "status": r.status, "total": r.total,
            "processed": r.processed, "correct": r.correct, "incorrect": r.incorrect, "failed": r.failed, "input_tokens": r.input_tokens,
            "output_tokens": r.output_tokens, "estimated_cost_usd": round(r.estimated_cost_usd, 4), "is_mock": r.is_mock, "message": r.message,
            "versions": r.versions, "started_at": r.started_at, "completed_at": r.completed_at, "created_at": r.created_at,
            "duration_s": (r.completed_at - r.started_at).total_seconds() if r.completed_at and r.started_at else None}


@router.post("/evaluations/run", status_code=202)
def run_evaluation(req: RunRequest, db: Session = Depends(get_db)):
    try:
        run, created = create_run(db, req)
    except ValueError as e:
        raise HTTPException(400, str(e))
    if created:
        start_run_async(run.id)
    return {**_run(run), "created": created}


@router.get("/evaluations")
def list_runs(db: Session = Depends(get_db)):
    return [_run(r) for r in db.query(EvaluationRun).order_by(EvaluationRun.created_at.desc()).all()]


@router.get("/evaluations/{run_id}")
def get_run(run_id: str, db: Session = Depends(get_db)):
    r = db.get(EvaluationRun, run_id)
    if not r:
        raise HTTPException(404, "run not found")
    scores = db.query(EvaluationScore).filter(EvaluationScore.run_id == run_id).all()
    models = {m.id: _mc(m) for m in db.query(ModelConfiguration).filter(ModelConfiguration.id.in_(r.model_ids)).all()}
    return {**_run(r), "models": models, "scores": [{"model_config_id": s.model_config_id, "scope": s.scope, "metrics": s.metrics} for s in scores]}


@router.get("/evaluations/{run_id}/progress")
def run_progress(run_id: str, db: Session = Depends(get_db)):
    r = db.get(EvaluationRun, run_id)
    if not r:
        raise HTTPException(404, "run not found")
    return {k: v for k, v in _run(r).items() if k in ("id", "status", "total", "processed", "correct", "incorrect", "failed", "input_tokens",
                                                      "output_tokens", "estimated_cost_usd", "message", "started_at", "duration_s")}


@router.post("/evaluations/{run_id}/cancel")
def cancel(run_id: str, db: Session = Depends(get_db)):
    r = db.get(EvaluationRun, run_id)
    if not r:
        raise HTTPException(404, "run not found")
    cancel_run(run_id)
    return {"cancelling": run_id}


@router.get("/evaluations/{run_id}/results", dependencies=[Depends(require_inspector)])
def run_results(run_id: str, model_id: str | None = None, only_incorrect: bool = False, limit: int = Query(200, le=2000), offset: int = 0,
                db: Session = Depends(get_db)):
    q = (db.query(ModelResponse, Question, ReferenceAnswer).join(Question, Question.id == ModelResponse.question_id)
         .join(ReferenceAnswer, ReferenceAnswer.question_id == Question.id).filter(ModelResponse.run_id == run_id))
    if model_id:
        q = q.filter(ModelResponse.model_config_id == model_id)
    if only_incorrect:
        q = q.filter(ModelResponse.is_correct.is_(False))
    total = q.count()
    items = []
    for r, qq, ref in q.order_by(ModelResponse.id).offset(offset).limit(limit).all():
        items.append({"id": r.id, "model_config_id": r.model_config_id, "repeat": r.repeat_index, "question_id": qq.id, "sample_id": qq.sample_id,
                      "capability": qq.capability, "difficulty": qq.difficulty, "question_text": qq.question_text, "gold_answer": ref.gold_answer,
                      "parsed_answer": r.parsed_answer, "raw_response": r.raw_response, "status": r.status, "is_correct": r.is_correct,
                      "score": r.score, "iou": r.iou, "abs_error": r.abs_error, "confidence": r.confidence, "failure_category": r.failure_category,
                      "latency_ms": r.latency_ms, "error": r.error})
    return {"total": total, "items": items}


# ---------------------------------------------------------------- analytics
@router.get("/analytics/overview")
def a_overview(db: Session = Depends(get_db)):
    return analytics.overview(db)


@router.get("/analytics/leaderboard")
def a_leaderboard(dataset_id: str | None = None, include_mock: bool = True, db: Session = Depends(get_db)):
    return analytics.leaderboard(db, dataset_id, include_mock)


@router.get("/analytics/leaderboard.csv")
def a_leaderboard_csv(dataset_id: str | None = None, include_mock: bool = True, db: Session = Depends(get_db)):
    lb = analytics.leaderboard(db, dataset_id, include_mock)
    out = io.StringIO()
    cols = ["rank", "provider", "model", "model_id", "is_mock", "overall_score", "overall_ci95"] + analytics.LEADER_CAPS + ["robustness", "n_items", "run_id", "dataset_id"]
    w = csv.writer(out)
    w.writerow(cols)
    for r in lb["rows"]:
        w.writerow([r.get(c) for c in cols])
    return PlainTextResponse(out.getvalue(), media_type="text/csv", headers={"Content-Disposition": "attachment; filename=leaderboard.csv"})


@router.get("/analytics/capabilities")
def a_caps(dataset_id: str | None = None, db: Session = Depends(get_db)):
    return analytics.capabilities(db, dataset_id)


@router.get("/analytics/failures", dependencies=[Depends(require_inspector)])
def a_failures(run_id: str | None = None, model_id: str | None = None, capability: str | None = None, failure_category: str | None = None,
               limit: int = Query(60, le=500), offset: int = 0, db: Session = Depends(get_db)):
    return analytics.failures(db, run_id, model_id, capability, failure_category, limit, offset)


@router.get("/analytics/robustness")
def a_robust(dataset_id: str | None = None, db: Session = Depends(get_db)):
    return analytics.robustness(db, dataset_id)


@router.get("/analytics/difficulty")
def a_diff(dataset_id: str | None = None, db: Session = Depends(get_db)):
    return analytics.difficulty_vs_accuracy(db, dataset_id)


@router.get("/analytics/compare/{question_id}", dependencies=[Depends(require_inspector)])
def a_compare(question_id: str, db: Session = Depends(get_db)):
    out = analytics.compare_question(db, question_id)
    if not out:
        raise HTTPException(404, "question not found")
    return out


# ---------------------------------------------------------------- export
@router.get("/export/dataset/{dataset_id}", dependencies=[Depends(require_inspector)])
def export_dataset(dataset_id: str, include_gold: bool = True, db: Session = Depends(get_db)):
    from app.models.entities import Dataset
    if not db.get(Dataset, dataset_id):
        raise HTTPException(404, "dataset not found")
    data = dataset_zip(db, dataset_id, include_gold)
    return Response(data, media_type="application/zip", headers={"Content-Disposition": f"attachment; filename={dataset_id}.zip"})


@router.get("/export/evaluation/{run_id}", dependencies=[Depends(require_inspector)])
def export_eval(run_id: str, db: Session = Depends(get_db)):
    if not db.get(EvaluationRun, run_id):
        raise HTTPException(404, "run not found")
    return Response(evaluation_export(db, run_id), media_type="application/zip", headers={"Content-Disposition": f"attachment; filename={run_id}.zip"})


@router.get("/export/report/{run_id}")
def export_report(run_id: str, format: str = "markdown", db: Session = Depends(get_db)):
    r = db.get(EvaluationRun, run_id)
    if not r:
        raise HTTPException(404, "run not found")
    if r.status != "completed":
        raise HTTPException(409, "report is available once the run has completed")
    md, data = build_report(db, run_id)
    if format == "json":
        return data
    return PlainTextResponse(md, media_type="text/markdown", headers={"Content-Disposition": f"attachment; filename=report_{run_id}.md"})
