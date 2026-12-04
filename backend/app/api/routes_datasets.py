from __future__ import annotations

import json
import random

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.api.deps import get_db, inspector_allowed, require_inspector
from app.core.config import QUESTION_TEMPLATE_VERSION, load_yaml_config
from app.dataset_management.pipeline import annotate_questions, derive_seed
from app.dataset_management.service import create_dataset_record, safe_data_path, start_generation_async
from app.ground_truth.engine import GroundTruth, GTConfig
from app.models.entities import Dataset, HumanReview, ImageSample, Question, ReferenceAnswer, SceneSpecification
from app.question_generation.generator import QuestionGenerator
from app.schemas.dataset import GenerationConfig
from app.schemas.scene import RenderAnnotations, SceneSpec
from app.services.exports import overlay_png, public_question
from app.synthetic_generator.renderers import renderer_status

router = APIRouter(prefix="/api", tags=["datasets"])


def _ds(d: Dataset) -> dict:
    return {"id": d.id, "name": d.name, "version": d.version, "kind": d.kind, "generator_version": d.generator_version,
            "question_template_version": d.question_template_version, "annotation_version": d.annotation_version, "seed": d.seed,
            "renderer": d.renderer, "config": d.config, "status": d.status, "progress": d.progress, "message": d.message,
            "stats": d.stats, "created_at": d.created_at, "completed_at": d.completed_at}


@router.get("/generation/defaults")
def generation_defaults():
    base = GenerationConfig(**{k: v for k, v in load_yaml_config("generation.yaml").items()})
    return {"config": json.loads(base.model_dump_json()), "renderers": renderer_status()}


@router.post("/datasets/generate", status_code=202)
def generate_dataset(cfg: GenerationConfig, db: Session = Depends(get_db)):
    st = renderer_status()
    if not st[cfg.renderer]["available"]:
        raise HTTPException(400, f"renderer '{cfg.renderer}' is not available in this environment")
    running = db.query(Dataset).filter(Dataset.status.in_(["pending", "running"])).count()
    if running >= 2:
        raise HTTPException(429, "two dataset generations are already running; wait for them to finish")
    ds = create_dataset_record(db, cfg)
    start_generation_async(ds.id)
    return _ds(ds)


@router.get("/datasets")
def list_datasets(db: Session = Depends(get_db)):
    return [_ds(d) for d in db.query(Dataset).order_by(Dataset.created_at.desc()).all()]


@router.get("/datasets/{dataset_id}")
def get_dataset(dataset_id: str, db: Session = Depends(get_db)):
    d = db.get(Dataset, dataset_id)
    if not d:
        raise HTTPException(404, "dataset not found")
    return _ds(d)


@router.delete("/datasets/{dataset_id}")
def delete_dataset(dataset_id: str, db: Session = Depends(get_db)):
    d = db.get(Dataset, dataset_id)
    if not d:
        raise HTTPException(404, "dataset not found")
    if d.status == "running":
        raise HTTPException(409, "dataset is still generating")
    db.delete(d)
    db.commit()
    return {"deleted": dataset_id}


def _sample(s: ImageSample, n_q: int | None = None) -> dict:
    return {"id": s.id, "dataset_id": s.dataset_id, "board_id": s.board_id, "design_id": s.design_id, "group_id": s.group_id,
            "variant": s.variant, "split": s.split, "seed": s.seed, "width": s.width, "height": s.height, "checksum": s.checksum,
            "is_defective": s.is_defective, "defect_categories": s.defect_categories, "difficulty": s.difficulty,
            "visual_difficulty": s.visual_difficulty, "quality_metrics": s.quality_metrics, "pair_id": s.pair_id, "pair_role": s.pair_role,
            "image_url": f"/api/samples/{s.id}/image", "question_count": n_q, "domain": s.domain or "pcb",
            "chart_type": (s.quality_metrics or {}).get("chart_type") if s.domain == "chart" else None}


@router.get("/datasets/{dataset_id}/samples")
def list_samples(dataset_id: str, split: str | None = None, defect: str | None = None, difficulty: str | None = None,
                 capability: str | None = None, defective: bool | None = None, search: str | None = None, set_kind: str | None = None,
                 domain: str | None = None, chart_type: str | None = None, limit: int = Query(60, le=500), offset: int = 0, db: Session = Depends(get_db)):
    q = db.query(ImageSample).filter(ImageSample.dataset_id == dataset_id)
    if split:
        q = q.filter(ImageSample.split == split)
    if difficulty:
        q = q.filter(ImageSample.difficulty == difficulty)
    if defective is not None:
        q = q.filter(ImageSample.is_defective.is_(defective))
    if search:
        q = q.filter(or_(ImageSample.board_id.contains(search), ImageSample.id.contains(search)))
    if domain:
        q = q.filter(ImageSample.domain == domain)
    if capability or set_kind:
        sub = db.query(Question.sample_id).filter(Question.dataset_id == dataset_id)
        if capability:
            sub = sub.filter(Question.capability == capability)
        if set_kind:
            sub = sub.filter(Question.set_kind == set_kind)
        q = q.filter(ImageSample.id.in_(sub))
    items = q.order_by(ImageSample.board_id).all()
    if defect:
        items = [s for s in items if defect in (s.defect_categories or [])]
    if chart_type:
        items = [s for s in items if (s.quality_metrics or {}).get("chart_type") == chart_type]
    total = len(items)
    page = items[offset: offset + limit]
    counts = {}
    for sid, in db.query(Question.sample_id).filter(Question.sample_id.in_([s.id for s in page])).all():
        counts[sid] = counts.get(sid, 0) + 1
    return {"total": total, "items": [_sample(s, counts.get(s.id, 0)) for s in page]}


@router.get("/samples/{sample_id}")
def get_sample(sample_id: str, db: Session = Depends(get_db), inspect: bool = Depends(inspector_allowed)):
    s = db.get(ImageSample, sample_id)
    if not s:
        raise HTTPException(404, "sample not found")
    out = _sample(s, len(s.questions))
    if inspect and s.scene:
        out["scene_spec"] = s.scene.spec
        out["render_annotations"] = s.scene.render_annotations
    return out


@router.get("/samples/{sample_id}/image")
def sample_image(sample_id: str, kind: str = "image", layers: str = "component_boxes,defect_boxes", db: Session = Depends(get_db),
                 inspect: bool = Depends(inspector_allowed)):
    s = db.get(ImageSample, sample_id)
    if not s:
        raise HTTPException(404, "sample not found")
    if kind == "image":
        return Response(safe_data_path(s.image_path).read_bytes(), media_type="image/png", headers={"Cache-Control": "max-age=3600"})
    if not inspect:
        raise HTTPException(403, "annotation layers require inspector access")
    if kind == "overlay":
        allowed = {"component_boxes", "defect_boxes", "instance_masks", "defect_masks"}
        ls = {x for x in layers.split(",") if x in allowed}
        return Response(overlay_png(db, sample_id, ls), media_type="image/png")
    if kind in ("instance_mask", "defect_mask"):
        p = s.instance_mask_path if kind == "instance_mask" else s.defect_mask_path
        if not p:
            raise HTTPException(404, "mask not available")
        return Response(safe_data_path(p).read_bytes(), media_type="image/png")
    raise HTTPException(400, "kind must be image|overlay|instance_mask|defect_mask")


@router.get("/samples/{sample_id}/questions")
def sample_questions(sample_id: str, include_gold: bool = False, db: Session = Depends(get_db), inspect: bool = Depends(inspector_allowed)):
    s = db.get(ImageSample, sample_id)
    if not s:
        raise HTTPException(404, "sample not found")
    if include_gold and not inspect:
        raise HTTPException(403, "gold answers require inspector access")
    out = []
    for q in sorted(s.questions, key=lambda x: x.id):
        rec = public_question(q)
        if include_gold:
            rec.update({"gold_answer": q.reference.gold_answer, "evidence_instances": q.reference.evidence_instances,
                        "evidence_bbox": q.reference.evidence_bbox, "tags": q.reference.tags,
                        "reviews": [{"verdict": r.verdict, "flags": r.flags, "agrees_with_gold": r.agrees_with_gold} for r in q.reviews]})
        out.append(rec)
    return out


# ---------------------------------------------------------------- questions
class QuestionGenRequest(BaseModel):
    dataset_id: str
    questions_per_image: int = Field(3, ge=1, le=20)
    seed: int = 7
    capabilities: list[str] | None = None


@router.post("/questions/generate")
def generate_questions(req: QuestionGenRequest, db: Session = Depends(get_db)):
    """Append additional template questions to an existing dataset, recomputed from stored scenes."""
    ds = db.get(Dataset, req.dataset_id)
    if not ds or ds.status != "completed":
        raise HTTPException(400, "dataset not found or not completed")
    if ds.kind != "synthetic":
        raise HTTPException(400, "question generation is only supported for synthetic datasets")
    cfg = GenerationConfig(**ds.config)
    added = 0
    for s in db.query(ImageSample).filter(ImageSample.dataset_id == ds.id, ImageSample.pair_id.is_(None)).all():
        if s.domain == "chart":
            added += _extra_chart_questions(db, ds, s, req)
            continue
        spec = SceneSpec(**s.scene.spec)
        ann = RenderAnnotations(**s.scene.render_annotations)
        gt = GroundTruth(spec, ann, GTConfig(min_visible_fraction=cfg.min_visible_fraction))
        gen = QuestionGenerator(gt, random.Random(derive_seed(spec.seed, req.seed, "extra")))
        existing = {q.question_text for q in s.questions}
        drafts = [d for d in gen.generate(req.questions_per_image + 2, req.seed, req.capabilities) if d.question_text not in existing]
        drafts = drafts[: req.questions_per_image]
        for k, (q, level, score) in enumerate(annotate_questions(drafts, gt)):
            qid = f"{s.id}_X{req.seed}_{k:02d}"
            if db.get(Question, qid):
                continue
            db.add(Question(id=qid, sample_id=s.id, dataset_id=ds.id, template_id=q.template_id, template_version=QUESTION_TEMPLATE_VERSION,
                            capability=q.capability, difficulty=level, difficulty_score=score, question_text=q.question_text,
                            answer_type=q.answer_type, options=q.options, answer_schema=q.answer_schema, evaluation_method=q.evaluation_method,
                            reasoning_steps=q.reasoning_steps, split=s.split, set_kind="standard"))
            db.add(ReferenceAnswer(question_id=qid, gold_answer=q.gold_answer, evidence_instances=q.evidence_instances,
                                   evidence_bbox=q.evidence_bbox, tags=json.loads(json.dumps(q.tags, default=str))))
            added += 1
    db.commit()
    from app.dataset_management.service import compute_dataset_stats, write_manifest
    ds.stats = {**(ds.stats or {}), **compute_dataset_stats(db, ds.id)}
    db.commit()
    write_manifest(db, ds.id)
    return {"added": added}


def _extra_chart_questions(db: Session, ds: Dataset, s: ImageSample, req: "QuestionGenRequest") -> int:
    from app.chart_generator.config import chart_config
    from app.chart_generator.ground_truth import ChartGroundTruth
    from app.chart_generator.questions import CHART_CAPABILITIES, ChartQuestionGenerator, annotate_chart_questions
    from app.chart_generator.spec import ChartAnnotations, ChartSpec
    if req.capabilities and not any(c in CHART_CAPABILITIES for c in req.capabilities):
        return 0
    spec, ann = ChartSpec(**s.scene.spec), ChartAnnotations(**s.scene.render_annotations)
    gen = ChartQuestionGenerator(ChartGroundTruth(spec, ann, chart_config()["validation"]), random.Random(derive_seed(spec.seed, req.seed, "extra")))
    existing = {q.question_text for q in s.questions}
    drafts = [d for d in gen.generate(req.questions_per_image + 3) if d.question_text not in existing
              and (not req.capabilities or d.capability in req.capabilities)][: req.questions_per_image]
    added = 0
    for k, (q, level, score) in enumerate(annotate_chart_questions(drafts, spec)):
        qid = f"{s.id}_X{req.seed}_{k:02d}"
        if db.get(Question, qid):
            continue
        db.add(Question(id=qid, sample_id=s.id, dataset_id=ds.id, template_id=q.template_id, template_version=QUESTION_TEMPLATE_VERSION,
                        capability=q.capability, difficulty=level, difficulty_score=score, question_text=q.question_text, answer_type=q.answer_type,
                        options=q.options, answer_schema=q.answer_schema, evaluation_method=q.evaluation_method, reasoning_steps=q.reasoning_steps,
                        split=s.split, set_kind="standard"))
        db.add(ReferenceAnswer(question_id=qid, gold_answer=q.gold_answer, evidence_instances=q.evidence_instances, evidence_bbox=q.evidence_bbox,
                               tags=json.loads(json.dumps(q.tags, default=str)), derivation="chart_spec_ground_truth"))
        added += 1
    return added


@router.get("/charts/templates")
def chart_templates():
    """Chart question templates and their capabilities (public metadata, no gold answers)."""
    from app.chart_generator.questions import CHART_CAPABILITIES, CHART_TEMPLATES
    return {"capabilities": list(CHART_CAPABILITIES),
            "templates": [{"id": t, "capability": c, "chart_types": list(ty), "description": d} for t, (c, ty, d) in CHART_TEMPLATES.items()]}


@router.get("/questions")
def list_questions(dataset_id: str | None = None, capability: str | None = None, difficulty: str | None = None, split: str | None = None,
                   set_kind: str | None = None, limit: int = Query(100, le=1000), offset: int = 0, db: Session = Depends(get_db)):
    q = db.query(Question)
    if dataset_id:
        q = q.filter(Question.dataset_id == dataset_id)
    if capability:
        q = q.filter(Question.capability == capability)
    if difficulty:
        q = q.filter(Question.difficulty == difficulty)
    if split:
        q = q.filter(Question.split == split)
    if set_kind:
        q = q.filter(Question.set_kind == set_kind)
    total = q.count()
    return {"total": total, "items": [public_question(x) for x in q.order_by(Question.id).offset(offset).limit(limit).all()]}


@router.get("/questions/{question_id}")
def get_question(question_id: str, include_gold: bool = False, db: Session = Depends(get_db), inspect: bool = Depends(inspector_allowed)):
    q = db.get(Question, question_id)
    if not q:
        raise HTTPException(404, "question not found")
    rec = public_question(q)
    if include_gold:
        if not inspect:
            raise HTTPException(403, "gold answers require inspector access")
        rec.update({"gold_answer": q.reference.gold_answer, "evidence_instances": q.reference.evidence_instances,
                    "evidence_bbox": q.reference.evidence_bbox})
    return rec


# ---------------------------------------------------------------- human review
class ReviewIn(BaseModel):
    question_id: str
    reviewer: str = Field(..., min_length=1, max_length=64)
    verdict: str = Field(..., pattern="^(ok|flagged)$")
    flags: list[str] = Field(default_factory=list)
    reviewer_answer: object | None = None
    comment: str | None = Field(None, max_length=2000)


REVIEW_FLAGS = ["unclear_image", "incorrect_rendering", "ambiguous_question", "incorrect_annotation", "invisible_defect", "incorrect_reference_answer"]


@router.get("/review/sample", dependencies=[Depends(require_inspector)])
def review_sample(dataset_id: str, n: int = Query(24, le=200), seed: int = 0, db: Session = Depends(get_db)):
    """Stratified sample (by capability x difficulty) of questions for manual review."""
    qs = db.query(Question).filter(Question.dataset_id == dataset_id, Question.set_kind != "real_transfer").all()
    strata = {}
    for q in qs:
        strata.setdefault((q.capability, q.difficulty), []).append(q)
    r = random.Random(seed)
    for v in strata.values():
        r.shuffle(v)
    picked = []
    keys = sorted(strata)
    while len(picked) < n and any(strata.values()):
        for k in keys:
            if strata[k] and len(picked) < n:
                picked.append(strata[k].pop())
    return {"flags": REVIEW_FLAGS, "items": [{**public_question(q), "gold_answer": q.reference.gold_answer,
                                              "evidence_bbox": q.reference.evidence_bbox, "image_url": f"/api/samples/{q.sample_id}/image",
                                              "reviewed": len(q.reviews) > 0} for q in picked]}


@router.post("/review", dependencies=[Depends(require_inspector)])
def submit_review(body: ReviewIn, db: Session = Depends(get_db)):
    q = db.get(Question, body.question_id)
    if not q:
        raise HTTPException(404, "question not found")
    bad = [f for f in body.flags if f not in REVIEW_FLAGS]
    if bad:
        raise HTTPException(400, f"unknown flags {bad}")
    agrees = None
    if body.reviewer_answer is not None:
        agrees = json.dumps(body.reviewer_answer, sort_keys=True).lower() == json.dumps(q.reference.gold_answer, sort_keys=True).lower()
    db.add(HumanReview(question_id=q.id, reviewer=body.reviewer, verdict=body.verdict, flags=body.flags, reviewer_answer=body.reviewer_answer,
                       agrees_with_gold=agrees, comment=body.comment))
    db.commit()
    return {"ok": True, "agrees_with_gold": agrees}


@router.get("/review/summary")
def review_summary(dataset_id: str, db: Session = Depends(get_db)):
    rows = db.query(HumanReview, Question).join(Question, Question.id == HumanReview.question_id).filter(Question.dataset_id == dataset_id).all()
    reviewed = {q.id for _, q in rows}
    flags = {}
    for r, _ in rows:
        for f in r.flags:
            flags[f] = flags.get(f, 0) + 1
    with_ans = [r for r, _ in rows if r.agrees_with_gold is not None]
    return {"reviews": len(rows), "questions_reviewed": len(reviewed), "flagged": sum(1 for r, _ in rows if r.verdict == "flagged"),
            "flags": flags, "answer_agreement": round(sum(r.agrees_with_gold for r in with_ans) / len(with_ans), 4) if with_ans else None,
            "answer_agreement_n": len(with_ans),
            "ok_rate": round(sum(1 for r, _ in rows if r.verdict == "ok") / len(rows), 4) if rows else None}


# ---------------------------------------------------------------- real-image transfer
class RealImportRequest(BaseModel):
    folder_name: str
    max_images: int = Field(200, ge=1, le=5000)
    split_filter: str | None = "test"


@router.post("/datasets/import-real")
def import_real(req: RealImportRequest, db: Session = Depends(get_db)):
    from app.services.real_transfer import import_visa
    try:
        ds = import_visa(db, req.folder_name, req.max_images, req.split_filter)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return _ds(ds)
