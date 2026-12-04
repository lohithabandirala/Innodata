"""Dataset generation, persistence, splitting and versioning."""
from __future__ import annotations

import hashlib
import json
import random
import threading
import traceback
import uuid
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import cv2
import numpy as np
from sqlalchemy.orm import Session

from app.core.config import ANNOTATION_VERSION, GENERATOR_VERSION, QUESTION_TEMPLATE_VERSION, settings
from app.core.logging import get_logger, log_event
from app.database.session import SessionLocal
from app.dataset_management.pipeline import (
    GeneratedSample, annotate_questions, derive_seed, make_counterfactual_pair, make_robustness_set, make_standard_sample,
)
from app.chart_generator.pipeline import ChartSample, make_chart_robustness_set, make_chart_sample
from app.chart_generator.questions import annotate_chart_questions
from app.models.entities import (
    ComponentAnnotationRow, Dataset, DefectAnnotationRow, ImageSample, Question, ReferenceAnswer, SceneSpecification,
)
from app.schemas.dataset import GenerationConfig
from app.synthetic_generator.renderers import get_renderer

log = get_logger("dataset")


def dataset_dir(dataset_id: str) -> Path:
    p = settings.data_dir / "datasets" / dataset_id
    p.mkdir(parents=True, exist_ok=True)
    return p


def safe_data_path(rel: str) -> Path:
    """Resolve a stored relative path and refuse anything that escapes the data directory."""
    root = settings.data_dir.resolve()
    p = (root / rel).resolve()
    if root not in p.parents and p != root:
        raise PermissionError("path escapes data directory")
    return p


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def assign_splits(group_ids: list[str], cfg: GenerationConfig) -> dict[str, str]:
    """Group-level split: all variants/counterfactuals of a design land in the same split."""
    groups = sorted(set(group_ids))
    rng = random.Random(derive_seed(cfg.seed, "splits"))
    rng.shuffle(groups)
    n = len(groups)
    n_train = int(round(cfg.splits.train * n))
    n_val = int(round(cfg.splits.validation * n))
    if n >= 3:
        n_train = max(1, min(n_train, n - 2))
        n_val = max(1, min(n_val, n - n_train - 1))
    out = {}
    for i, g in enumerate(groups):
        out[g] = "train" if i < n_train else ("validation" if i < n_train + n_val else "test")
    return out


def _persist_sample(db: Session, ds: Dataset, gs: GeneratedSample, group_id: str, split: str) -> int:
    sid = f"{ds.id}_{gs.scene.board_id}"
    rel_dir = Path("datasets") / ds.id / "samples" / gs.scene.board_id
    out_dir = settings.data_dir / rel_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    img_p = out_dir / "image.png"
    cv2.imwrite(str(img_p), cv2.cvtColor(gs.render.image, cv2.COLOR_RGB2BGR))
    cv2.imwrite(str(out_dir / "instance_mask.png"), gs.render.instance_mask.astype(np.uint16))
    cv2.imwrite(str(out_dir / "defect_mask.png"), gs.render.defect_mask.astype(np.uint16))
    (out_dir / "scene.json").write_text(gs.scene.model_dump_json(indent=2))
    (out_dir / "annotations.json").write_text(gs.render.annotations.model_dump_json(indent=2))
    ann = gs.render.annotations
    obs = [d for d in ann.defects if d.observable]
    sample = ImageSample(
        id=sid, dataset_id=ds.id, board_id=gs.scene.board_id, design_id=gs.scene.design_id, group_id=group_id,
        variant=gs.scene.variant, split=split, seed=gs.scene.seed, width=ann.width, height=ann.height,
        image_path=str(rel_dir / "image.png"), instance_mask_path=str(rel_dir / "instance_mask.png"),
        defect_mask_path=str(rel_dir / "defect_mask.png"), checksum=sha256_file(img_p), is_defective=bool(gs.scene.defects),
        defect_categories=sorted({d.category for d in ann.defects}), difficulty=gs.difficulty, visual_difficulty=gs.visual_difficulty,
        quality_metrics=ann.quality_metrics, pair_id=gs.pair_id, pair_role=gs.pair_role,
    )
    db.add(sample)
    db.add(SceneSpecification(sample_id=sid, spec=json.loads(gs.scene.model_dump_json()), render_annotations=json.loads(ann.model_dump_json())))
    for c in ann.components:
        db.add(ComponentAnnotationRow(sample_id=sid, instance_id=c.id, designator=c.designator, category=c.type, bbox=c.bbox,
                                      rotation=c.actual_rotation, expected_orientation=c.expected_rotation,
                                      actual_orientation=c.actual_rotation, visible_fraction=c.visible_fraction, present=c.present,
                                      mask_value=c.mask_value))
    for d in ann.defects:
        db.add(DefectAnnotationRow(sample_id=sid, defect_id=d.id, category=d.category, group=d.group,
                                   affected_component_ids=d.affected_component_ids, bbox=d.bbox, severity=d.severity,
                                   observable=d.observable, visible_fraction=d.visible_fraction, rejection_reason=d.rejection_reason,
                                   mask_value=d.mask_value))
    n = 0
    indexed = [(i, q) for i, q in enumerate(gs.questions) if q is not None]
    annotated = annotate_questions([q for _, q in indexed], gs.gt)
    for (i, _), (q, level, score) in zip(indexed, annotated):
        qid = f"{sid}_Q{i:02d}"
        db.add(Question(id=qid, sample_id=sid, dataset_id=ds.id, template_id=q.template_id, template_version=QUESTION_TEMPLATE_VERSION,
                        capability=q.capability, difficulty=level, difficulty_score=score, question_text=q.question_text,
                        answer_type=q.answer_type, options=q.options, answer_schema=q.answer_schema, evaluation_method=q.evaluation_method,
                        reasoning_steps=q.reasoning_steps, split=split, set_kind=gs.set_kind, pair_key=gs.pair_keys.get(i)))
        db.add(ReferenceAnswer(question_id=qid, gold_answer=q.gold_answer, evidence_instances=q.evidence_instances,
                               evidence_bbox=q.evidence_bbox, tags=_jsonable(q.tags)))
        n += 1
    return n


def _persist_chart_sample(db: Session, ds: Dataset, cs: ChartSample, group_id: str, split: str) -> int:
    spec, ann = cs.spec, cs.render.annotations
    sid = f"{ds.id}_{spec.chart_id}"
    rel_dir = Path("datasets") / ds.id / "samples" / spec.chart_id
    out_dir = settings.data_dir / rel_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    img_p = out_dir / "image.png"
    cv2.imwrite(str(img_p), cv2.cvtColor(cs.render.image, cv2.COLOR_RGB2BGR))
    (out_dir / "scene.json").write_text(spec.model_dump_json(indent=2))
    (out_dir / "annotations.json").write_text(ann.model_dump_json(indent=2))
    db.add(ImageSample(
        id=sid, dataset_id=ds.id, board_id=spec.chart_id, design_id=spec.design_id, group_id=group_id, variant=spec.variant, domain="chart",
        split=split, seed=spec.seed, width=ann.width, height=ann.height, image_path=str(rel_dir / "image.png"), instance_mask_path=None,
        defect_mask_path=None, checksum=sha256_file(img_p), is_defective=False, defect_categories=[], difficulty=cs.difficulty,
        visual_difficulty=cs.visual_difficulty, quality_metrics=ann.quality_metrics, pair_id=cs.pair_id, pair_role=cs.pair_role,
    ))
    db.add(SceneSpecification(sample_id=sid, spec=json.loads(spec.model_dump_json()), render_annotations=json.loads(ann.model_dump_json())))
    n = 0
    for i, (q, level, score) in enumerate(annotate_chart_questions(cs.questions, spec)):
        qid = f"{sid}_Q{i:02d}"
        db.add(Question(id=qid, sample_id=sid, dataset_id=ds.id, template_id=q.template_id, template_version=QUESTION_TEMPLATE_VERSION,
                        capability=q.capability, difficulty=level, difficulty_score=score, question_text=q.question_text,
                        answer_type=q.answer_type, options=q.options, answer_schema=q.answer_schema, evaluation_method=q.evaluation_method,
                        reasoning_steps=q.reasoning_steps, split=split, set_kind=cs.set_kind, pair_key=cs.pair_keys.get(i)))
        db.add(ReferenceAnswer(question_id=qid, gold_answer=q.gold_answer, evidence_instances=q.evidence_instances,
                               evidence_bbox=q.evidence_bbox, tags=_jsonable(q.tags), derivation="chart_spec_ground_truth"))
        n += 1
    return n


def _jsonable(x):
    return json.loads(json.dumps(x, default=str))


def create_dataset_record(db: Session, cfg: GenerationConfig) -> Dataset:
    ds_id = f"ds_{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}_{uuid.uuid4().hex[:6]}"
    existing = db.query(Dataset).filter(Dataset.name == cfg.name).count()
    ds = Dataset(id=ds_id, name=cfg.name, version=str(existing + 1), generator_version=GENERATOR_VERSION,
                 question_template_version=QUESTION_TEMPLATE_VERSION, annotation_version=ANNOTATION_VERSION, seed=cfg.seed,
                 renderer=cfg.renderer, config=json.loads(cfg.model_dump_json()), status="pending", stats={})
    db.add(ds)
    db.commit()
    return ds


def run_generation(dataset_id: str) -> None:
    db = SessionLocal()
    try:
        ds = db.get(Dataset, dataset_id)
        cfg = GenerationConfig(**ds.config)
        ds.status = "running"
        db.commit()
        do_pcb = cfg.domain in ("pcb", "both")
        n_charts = cfg.n_charts
        renderer = get_renderer(cfg.renderer, {"min_visible_fraction": cfg.min_visible_fraction}) if do_pcb else None
        n_robust_imgs = 8 * cfg.robustness_boards
        n_base = max(1, cfg.image_count - 2 * cfg.counterfactual_pairs - n_robust_imgs) if do_pcb else 0
        n_cf = cfg.counterfactual_pairs if do_pcb else 0
        n_rb = cfg.robustness_boards if do_pcb else 0
        n_crb = cfg.chart.robustness_sets if n_charts else 0
        n_chart_base = max(1, n_charts - 5 * n_crb) if n_charts else 0
        produced: list[tuple[GeneratedSample | ChartSample, str]] = []
        rejections: Counter = Counter()
        total_steps = max(1, n_base + n_cf + n_rb + n_chart_base + n_crb)
        step = 0

        def tick(msg: str):
            nonlocal step
            step += 1
            ds.progress = round(step / total_steps * 0.95, 4)
            ds.message = msg
            db.commit()

        for i in range(n_base):
            gs = make_standard_sample(cfg, i, renderer)
            rejections.update(gs.rejections)
            produced.append((gs, gs.scene.design_id))
            tick(f"rendered board {i + 1}/{n_base}")
        for j in range(n_cf):
            pair = make_counterfactual_pair(cfg, j, renderer)
            if pair:
                for gs in pair:
                    produced.append((gs, gs.pair_id))
            else:
                rejections["counterfactual_pair_rejected"] += 1
            tick(f"counterfactual pair {j + 1}/{n_cf}")
        for b in range(n_rb):
            rs = make_robustness_set(cfg, b, renderer)
            if not rs:
                rejections["robustness_set_rejected"] += 1
            for gs in rs:
                produced.append((gs, gs.pair_id))
            tick(f"robustness board {b + 1}/{n_rb}")
        for i in range(n_chart_base):
            cs = make_chart_sample(cfg, i)
            rejections.update(cs.rejections)
            produced.append((cs, cs.spec.design_id))
            tick(f"rendered chart {i + 1}/{n_chart_base}")
        for b in range(n_crb):
            rs = make_chart_robustness_set(cfg, b)
            if not rs:
                rejections["chart_robustness_set_rejected"] += 1
            for cs in rs:
                produced.append((cs, cs.pair_id))
            tick(f"chart robustness set {b + 1}/{n_crb}")

        splits = assign_splits([g for _, g in produced], cfg)
        nq = 0
        for gs, gid in produced:
            if isinstance(gs, ChartSample):
                nq += _persist_chart_sample(db, ds, gs, gid, splits[gid])
            else:
                nq += _persist_sample(db, ds, gs, gid, splits[gid])
        db.commit()
        ds.stats = compute_dataset_stats(db, ds.id) | {"rejections": dict(rejections.most_common(40)),
                                                       "rejected_candidates": int(sum(rejections.values()))}
        ds.status = "completed"
        ds.progress = 1.0
        ds.message = f"{len(produced)} images, {nq} questions"
        ds.completed_at = datetime.now(timezone.utc)
        db.commit()
        write_manifest(db, ds.id)
        log_event(log, "dataset_completed", dataset_id=ds.id, images=len(produced), questions=nq)
    except Exception as e:  # pragma: no cover - surfaced to UI
        db.rollback()
        ds = db.get(Dataset, dataset_id)
        if ds:
            ds.status = "failed"
            ds.message = f"{type(e).__name__}: {e}"
            db.commit()
        log.error("dataset_failed %s\n%s", dataset_id, traceback.format_exc())
    finally:
        db.close()


def start_generation_async(dataset_id: str) -> threading.Thread:
    t = threading.Thread(target=run_generation, args=(dataset_id,), daemon=True, name=f"gen-{dataset_id}")
    t.start()
    return t


def compute_dataset_stats(db: Session, dataset_id: str) -> dict:
    samples = db.query(ImageSample).filter(ImageSample.dataset_id == dataset_id).all()
    qs = db.query(Question).filter(Question.dataset_id == dataset_id).all()
    defects = db.query(DefectAnnotationRow).join(ImageSample, ImageSample.id == DefectAnnotationRow.sample_id) \
        .filter(ImageSample.dataset_id == dataset_id).all()
    comps = db.query(ComponentAnnotationRow).join(ImageSample, ImageSample.id == ComponentAnnotationRow.sample_id) \
        .filter(ImageSample.dataset_id == dataset_id).all()
    return {
        "images": len(samples),
        "questions": len(qs),
        "defective_images": sum(s.is_defective for s in samples),
        "normal_images": sum(not s.is_defective for s in samples if s.domain != "chart"),
        "by_split_images": dict(Counter(s.split for s in samples)),
        "by_split_questions": dict(Counter(q.split for q in qs)),
        "by_capability": dict(Counter(q.capability for q in qs)),
        "by_difficulty": dict(Counter(q.difficulty for q in qs)),
        "image_difficulty": dict(Counter(s.difficulty for s in samples)),
        "by_answer_type": dict(Counter(q.answer_type for q in qs)),
        "by_set_kind": dict(Counter(q.set_kind for q in qs)),
        "defects_by_category": dict(Counter(d.category for d in defects)),
        "observable_defects": sum(d.observable for d in defects),
        "unobservable_defects": sum(not d.observable for d in defects),
        "components_by_type": dict(Counter(c.category for c in comps if c.present)),
        "counterfactual_pairs": len({s.pair_id for s in samples if s.pair_role and s.pair_role.startswith(("A_", "B_"))}),
        "robustness_groups": len({s.pair_id for s in samples if s.pair_id and s.pair_id.startswith("RB_")}),
        "by_domain_images": dict(Counter(s.domain or "pcb" for s in samples)),
        "by_domain_questions": dict(Counter("chart" if q.capability.startswith("chart_") else "pcb" for q in qs)),
        "by_chart_type_images": dict(Counter((s.quality_metrics or {}).get("chart_type") for s in samples if s.domain == "chart")),
        "by_template": dict(Counter(q.template_id for q in qs)),
        "chart_robustness_groups": len({s.pair_id for s in samples if s.pair_id and s.pair_id.startswith("CRB_")}),
    }


def write_manifest(db: Session, dataset_id: str) -> Path:
    ds = db.get(Dataset, dataset_id)
    samples = db.query(ImageSample).filter(ImageSample.dataset_id == dataset_id).order_by(ImageSample.id).all()
    manifest = {
        "dataset_id": ds.id, "name": ds.name, "version": ds.version, "generator_version": ds.generator_version,
        "question_template_version": ds.question_template_version, "annotation_version": ds.annotation_version,
        "seed": ds.seed, "renderer": ds.renderer, "config": ds.config,
        "created_at": ds.created_at.isoformat() if ds.created_at else None,
        "stats": ds.stats,
        "images": [{"sample_id": s.id, "board_id": s.board_id, "split": s.split, "group_id": s.group_id, "variant": s.variant,
                    "seed": s.seed, "sha256": s.checksum, "image": s.image_path, "domain": s.domain} for s in samples],
        "disclaimer": "Synthetic benchmark. Results on these images are not equivalent to industrial deployment performance.",
        "domains": sorted({s.domain or "pcb" for s in samples}),
    }
    p = dataset_dir(dataset_id) / "manifest.json"
    p.write_text(json.dumps(manifest, indent=2, default=str))
    return p
