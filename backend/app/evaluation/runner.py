"""Evaluation orchestration (background thread, resumable, idempotent)."""
from __future__ import annotations

import hashlib
import json
import threading
import traceback
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone

from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.config import GENERATOR_VERSION, QUESTION_TEMPLATE_VERSION, SCORING_POLICY_VERSION
from app.core.logging import get_logger, log_event
from app.database.session import SessionLocal
from app.dataset_management.service import safe_data_path
from app.evaluation.parsing import parse_response
from app.evaluation.prompting import CHART_SYSTEM_PROMPT, SYSTEM_PROMPT, PublicQuestion
from app.evaluation.registry import instantiate, key_present
from app.evaluation.scoring import aggregate, score_item, scoring_policy
from app.models.entities import Dataset, EvaluationRun, EvaluationScore, ImageSample, ModelConfiguration, ModelResponse, Question, ReferenceAnswer

log = get_logger("evaluation")
_CANCEL: set[str] = set()


class RunRequest(BaseModel):
    dataset_id: str
    model_ids: list[str]
    capabilities: list[str] | None = None
    splits: list[str] | None = None
    set_kinds: list[str] | None = None
    domains: list[str] | None = None       # pcb | chart (None = all questions in the dataset)
    max_questions: int | None = Field(None, ge=1)
    repeats: int = Field(1, ge=1, le=10)
    concurrency: int = Field(4, ge=1, le=16)
    force_new: bool = False


def _idem_key(req: RunRequest) -> str:
    payload = req.model_dump(exclude={"force_new", "concurrency"})
    payload["model_ids"] = sorted(payload["model_ids"])
    if payload.get("domains") is None:
        payload.pop("domains", None)   # keeps keys of pre-chart runs stable
    return hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()[:32]


def select_questions(db: Session, req: RunRequest) -> list[Question]:
    q = db.query(Question).filter(Question.dataset_id == req.dataset_id)
    if req.capabilities:
        q = q.filter(Question.capability.in_(req.capabilities))
    if req.splits:
        q = q.filter(Question.split.in_(req.splits))
    if req.set_kinds:
        q = q.filter(Question.set_kind.in_(req.set_kinds))
    qs = q.order_by(Question.id).all()
    if req.domains:
        qs = [x for x in qs if ("chart" if x.capability.startswith("chart_") else "pcb") in req.domains]
    if req.max_questions:
        # stratified truncation: round-robin over capabilities, deterministic
        by = {}
        for x in qs:
            by.setdefault(x.capability, []).append(x)
        out = []
        while len(out) < req.max_questions and any(by.values()):
            for cap in sorted(by):
                if by[cap] and len(out) < req.max_questions:
                    out.append(by[cap].pop(0))
        qs = out
    return qs


def create_run(db: Session, req: RunRequest) -> tuple[EvaluationRun, bool]:
    if not db.get(Dataset, req.dataset_id):
        raise ValueError("dataset not found")
    rows = [db.get(ModelConfiguration, m) for m in req.model_ids]
    missing = [m for m, r in zip(req.model_ids, rows) if r is None]
    if missing:
        raise ValueError(f"unknown model ids: {missing}")
    not_ready = [r.id for r in rows if not key_present(r)]
    if not_ready:
        raise ValueError(f"models without credentials: {not_ready}. Set the API key env var on the backend.")
    key = _idem_key(req)
    if not req.force_new:
        existing = db.query(EvaluationRun).filter(EvaluationRun.idempotency_key == key,
                                                  EvaluationRun.status.in_(["queued", "running", "completed"])).first()
        if existing:
            return existing, False
    qs = select_questions(db, req)
    if not qs:
        raise ValueError("no questions match the selection")
    run = EvaluationRun(
        id=f"run_{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}_{uuid.uuid4().hex[:6]}", dataset_id=req.dataset_id,
        idempotency_key=key, model_ids=req.model_ids, settings=json.loads(req.model_dump_json()), status="queued",
        total=len(qs) * len(rows) * req.repeats, is_mock=all(r.is_mock for r in rows),
        versions={"generator": GENERATOR_VERSION, "question_templates": QUESTION_TEMPLATE_VERSION, "scoring_policy": SCORING_POLICY_VERSION,
                  "system_prompt_sha256": hashlib.sha256(SYSTEM_PROMPT.encode()).hexdigest()[:16],
                  "chart_system_prompt_sha256": hashlib.sha256(CHART_SYSTEM_PROMPT.encode()).hexdigest()[:16],
                  "model_settings": {r.id: {"provider": r.provider, "model_id": r.model_id, **(r.settings or {})} for r in rows}},
    )
    db.add(run)
    db.commit()
    return run, True


def _price(row: ModelConfiguration, tin, tout) -> float:
    p = (row.settings or {}).get("pricing") or {}
    if not p:
        return 0.0
    return (tin or 0) / 1e6 * float(p.get("input_per_mtok", 0)) + (tout or 0) / 1e6 * float(p.get("output_per_mtok", 0))


def execute_run(run_id: str, client=None) -> None:
    db = SessionLocal()
    try:
        run = db.get(EvaluationRun, run_id)
        req = RunRequest(**run.settings)
        run.status = "running"
        run.started_at = run.started_at or datetime.now(timezone.utc)
        db.commit()
        qs = select_questions(db, req)
        samples = {s.id: s for s in db.query(ImageSample).filter(ImageSample.id.in_({q.sample_id for q in qs})).all()}
        images: dict[str, bytes] = {}
        done = {tuple(r) for r in
                db.query(ModelResponse.question_id, ModelResponse.model_config_id, ModelResponse.repeat_index).filter(ModelResponse.run_id == run_id)}
        for mid in req.model_ids:
            row = db.get(ModelConfiguration, mid)
            for rep in range(req.repeats):
                model = instantiate(row, rep, client=client)
                todo = [q for q in qs if (q.id, mid, rep) not in done]

                def call(q: Question):
                    s = samples[q.sample_id]
                    if s.id not in images:
                        images[s.id] = safe_data_path(s.image_path).read_bytes()
                    pub = PublicQuestion.from_orm(q)   # gold answer is not part of PublicQuestion
                    try:
                        res = model.evaluate_question(images[s.id], "image/png", pub)
                    except Exception as e:  # adapter bug -> recorded as API failure, never as an answer
                        from app.evaluation.providers.base import ProviderResult
                        res = ProviderResult("api_error", error=f"{type(e).__name__}: {e}")
                    return q, s, res

                with ThreadPoolExecutor(max_workers=1 if row.is_mock else req.concurrency) as ex:
                    futures = [ex.submit(call, q) for q in todo]
                    for fut in as_completed(futures):
                        if run_id in _CANCEL:
                            ex.shutdown(cancel_futures=True)
                            break
                        q, s, res = fut.result()
                        ref = db.get(ReferenceAnswer, q.id)
                        if res.status == "ok":
                            parsed = parse_response(res.raw_text, q.answer_type, q.options, q.answer_schema, s.width, s.height)
                        else:
                            parsed = None
                        sc = score_item(q.capability, q.template_id, q.answer_type, ref.gold_answer,
                                        parsed.status if parsed else res.status, parsed.answer if parsed else None, ref.tags,
                                        scoring_policy()["iou_threshold"], res.status)
                        status = res.status if res.status != "ok" else parsed.status
                        db.add(ModelResponse(
                            run_id=run_id, question_id=q.id, model_config_id=mid, repeat_index=rep, status=status,
                            raw_response=res.raw_text, parsed_answer=parsed.answer if parsed else None,
                            confidence=parsed.confidence if parsed else None, evidence_bbox=parsed.evidence_bbox if parsed else None,
                            evidence_description=parsed.evidence_description if parsed else None, is_correct=sc.is_correct, score=sc.score,
                            abs_error=sc.abs_error, iou=sc.iou, failure_category=sc.failure_category, latency_ms=res.latency_ms,
                            input_tokens=res.input_tokens, output_tokens=res.output_tokens, provider_settings=res.provider_settings,
                            error=res.error,
                        ))
                        run.processed += 1
                        if status in ("api_error", "timeout"):
                            run.failed += 1
                        elif sc.is_correct:
                            run.correct += 1
                        else:
                            run.incorrect += 1
                        run.input_tokens += res.input_tokens or 0
                        run.output_tokens += res.output_tokens or 0
                        run.estimated_cost_usd += _price(row, res.input_tokens, res.output_tokens)
                        db.commit()
                if run_id in _CANCEL:
                    break
            if run_id in _CANCEL:
                break
        if run_id in _CANCEL:
            run.status = "cancelled"
            _CANCEL.discard(run_id)
        else:
            compute_scores(db, run)
            run.status = "completed"
        run.completed_at = datetime.now(timezone.utc)
        db.commit()
        log_event(log, "run_finished", run_id=run_id, status=run.status, processed=run.processed)
    except Exception as e:
        db.rollback()
        run = db.get(EvaluationRun, run_id)
        if run:
            run.status = "failed"
            run.message = f"{type(e).__name__}: {e}"
            db.commit()
        log.error("run_failed %s\n%s", run_id, traceback.format_exc())
    finally:
        db.close()


def response_rows(db: Session, run_id: str, model_id: str) -> list[dict]:
    rows = (db.query(ModelResponse, Question, ReferenceAnswer, ImageSample)
            .join(Question, Question.id == ModelResponse.question_id)
            .join(ReferenceAnswer, ReferenceAnswer.question_id == Question.id)
            .join(ImageSample, ImageSample.id == Question.sample_id)
            .filter(ModelResponse.run_id == run_id, ModelResponse.model_config_id == model_id).all())
    out = []
    for r, q, ref, s in rows:
        out.append({"question_id": q.id, "capability": q.capability, "template_id": q.template_id, "answer_type": q.answer_type,
                    "gold": ref.gold_answer, "pred": r.parsed_answer, "is_correct": r.is_correct, "score": r.score,
                    "abs_error": r.abs_error, "iou": r.iou, "confidence": r.confidence, "difficulty": q.difficulty,
                    "failure_category": r.failure_category, "status": r.status, "set_kind": q.set_kind, "pair_key": q.pair_key,
                    "pair_role": s.pair_role, "repeat": r.repeat_index,
                    "domain": "chart" if q.capability.startswith("chart_") else "pcb",
                    "chart_type": (ref.tags or {}).get("chart_type"), "tags": ref.tags or {}})
    return out


def compute_scores(db: Session, run: EvaluationRun) -> None:
    db.query(EvaluationScore).filter(EvaluationScore.run_id == run.id).delete()
    policy = scoring_policy()
    for mid in run.model_ids:
        rows = response_rows(db, run.id, mid)
        if not rows:
            continue
        agg = aggregate(rows, policy)
        # repeat variability: per-question agreement across repeats
        if run.settings.get("repeats", 1) > 1:
            byq = {}
            for r in rows:
                byq.setdefault(r["question_id"], []).append(json.dumps(r["pred"], sort_keys=True))
            agree = [len(set(v)) == 1 for v in byq.values()]
            agg["repeat_consistency"] = round(sum(agree) / len(agree), 4) if agree else None
        db.add(EvaluationScore(run_id=run.id, model_config_id=mid, scope="overall", metrics=agg))
    db.commit()


def start_run_async(run_id: str) -> threading.Thread:
    t = threading.Thread(target=execute_run, args=(run_id,), daemon=True, name=f"eval-{run_id}")
    t.start()
    return t


def cancel_run(run_id: str) -> None:
    _CANCEL.add(run_id)
