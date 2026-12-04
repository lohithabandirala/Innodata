"""Dataset / evaluation exports (JSON, JSONL, CSV, COCO, ZIP) and annotation overlays."""
from __future__ import annotations

import csv
import io
import json
import zipfile
from pathlib import Path

import cv2
import numpy as np
from sqlalchemy.orm import Session

from app.dataset_management.service import safe_data_path, write_manifest
from app.models.entities import Dataset, EvaluationRun, EvaluationScore, ImageSample, ModelResponse, Question, ReferenceAnswer, SceneSpecification
from app.schemas.scene import COMPONENT_TYPES, DEFECT_TYPES

TYPE_COLORS = {"resistor": (255, 196, 0), "capacitor": (0, 200, 255), "diode": (255, 90, 200), "ic": (120, 255, 120),
               "connector": (255, 255, 255), "transistor": (255, 140, 60), "smd_inductor": (160, 160, 255)}


def coco_for_dataset(db: Session, dataset_id: str) -> dict:
    cats = [{"id": i + 1, "name": t, "supercategory": "component"} for i, t in enumerate(COMPONENT_TYPES)]
    cats += [{"id": 100 + i, "name": d, "supercategory": "defect"} for i, d in enumerate(DEFECT_TYPES)]
    cat_id = {c["name"]: c["id"] for c in cats}
    images, anns = [], []
    aid = 1
    samples = db.query(ImageSample).filter(ImageSample.dataset_id == dataset_id).order_by(ImageSample.id).all()
    for idx, s in enumerate(samples, 1):
        if s.domain == "chart":
            continue  # chart element boxes are exported in chart_annotations.json
        images.append({"id": idx, "file_name": f"images/{s.board_id}.png", "width": s.width, "height": s.height,
                       "sample_id": s.id, "split": s.split})
        inst = cv2.imread(str(safe_data_path(s.instance_mask_path)), cv2.IMREAD_UNCHANGED)
        dm = cv2.imread(str(safe_data_path(s.defect_mask_path)), cv2.IMREAD_UNCHANGED)
        ra = s.scene.render_annotations
        for c in ra["components"]:
            if not c["present"] or not c["bbox"]:
                continue
            m = (inst == c["mask_value"]).astype(np.uint8)
            anns.append(_coco_ann(aid, idx, cat_id[c["type"]], c["bbox"], m, {"instance_id": c["id"], "designator": c["designator"],
                                                                                   "visible_fraction": c["visible_fraction"]}))
            aid += 1
        for d in ra["defects"]:
            if not d["bbox"]:
                continue
            m = (dm == d["mask_value"]).astype(np.uint8)
            anns.append(_coco_ann(aid, idx, cat_id[d["category"]], d["bbox"], m, {"defect_id": d["id"], "observable": d["observable"],
                                                                                    "severity": d["severity"]}))
            aid += 1
    return {"info": {"description": "BoardSight-Bench synthetic PCB dataset", "dataset_id": dataset_id},
            "images": images, "annotations": anns, "categories": cats}


def _coco_ann(aid, img_id, cat, bbox, mask, extra):
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    seg = [c.flatten().astype(float).tolist() for c in contours if len(c) >= 3]
    x1, y1, x2, y2 = bbox
    return {"id": aid, "image_id": img_id, "category_id": cat, "bbox": [x1, y1, x2 - x1, y2 - y1], "area": int(mask.sum()),
            "segmentation": seg, "iscrowd": 0, **extra}


def dataset_zip(db: Session, dataset_id: str, include_gold: bool = True) -> bytes:
    ds = db.get(Dataset, dataset_id)
    write_manifest(db, dataset_id)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        root = safe_data_path(f"datasets/{dataset_id}")
        z.write(root / "manifest.json", "manifest.json")
        samples = db.query(ImageSample).filter(ImageSample.dataset_id == dataset_id).order_by(ImageSample.id).all()
        for s in samples:
            sd = safe_data_path(str(Path(s.image_path).parent))
            z.write(sd / "image.png", f"images/{s.board_id}.png")
            if s.instance_mask_path:
                z.write(sd / "instance_mask.png", f"masks/instances/{s.board_id}.png")
            if s.defect_mask_path:
                z.write(sd / "defect_mask.png", f"masks/defects/{s.board_id}.png")
            z.write(sd / "scene.json", f"scenes/{s.board_id}.json")
            z.write(sd / "annotations.json", f"annotations/{s.board_id}.json")
        qs = db.query(Question).filter(Question.dataset_id == dataset_id).order_by(Question.id).all()
        jl = io.StringIO()
        rows = []
        for q in qs:
            rec = public_question(q)
            if include_gold:
                rec["gold_answer"] = q.reference.gold_answer
                rec["evidence_instances"] = q.reference.evidence_instances
                rec["image_evidence"] = {"bbox": q.reference.evidence_bbox}
            jl.write(json.dumps(rec) + "\n")
            rows.append(rec)
        z.writestr("questions.jsonl", jl.getvalue())
        z.writestr("questions_public.jsonl", "".join(json.dumps(public_question(q)) + "\n" for q in qs))
        z.writestr("questions.json", json.dumps(rows, indent=1))
        out = io.StringIO()
        w = csv.writer(out)
        w.writerow(["question_id", "image_id", "split", "capability", "difficulty", "answer_type", "evaluation_method", "question_text", "gold_answer"])
        for r in rows:
            w.writerow([r["question_id"], r["image_id"], r["split"], r["capability"], r["difficulty"], r["answer_type"], r["evaluation_method"],
                        r["question_text"], json.dumps(r.get("gold_answer"))])
        z.writestr("questions.csv", out.getvalue())
        z.writestr("annotations_coco.json", json.dumps(coco_for_dataset(db, dataset_id)))
        charts = [s for s in samples if s.domain == "chart"]
        if charts:
            z.writestr("chart_annotations.json", json.dumps([{"sample_id": s.id, "chart_id": s.board_id, "split": s.split,
                                                              "spec": s.scene.spec, "annotations": s.scene.render_annotations}
                                                             for s in charts], indent=1))
        z.writestr("README.txt", f"BoardSight-Bench dataset {ds.name} v{ds.version} ({ds.id}).\nSee manifest.json for seeds, versions and checksums.\n"
                                 "Synthetic data: results are not equivalent to industrial deployment performance.\n")
    return buf.getvalue()


def public_question(q: Question) -> dict:
    return {"question_id": q.id, "image_id": q.sample_id, "capability": q.capability, "difficulty": q.difficulty,
            "difficulty_score": q.difficulty_score, "question_text": q.question_text, "answer_type": q.answer_type, "options": q.options,
            "answer_schema": q.answer_schema, "evaluation_method": q.evaluation_method, "template_id": q.template_id,
            "template_version": q.template_version, "split": q.split, "set_kind": q.set_kind, "pair_key": q.pair_key,
            "reasoning_steps": q.reasoning_steps}


def _chart_overlay(out, ra: dict, layers: set[str]) -> bytes:
    """Chart overlay: element boxes (bars/points/slices) in teal, text boxes green if readable / red if not."""
    if layers & {"component_boxes", "instance_masks"}:
        for e in ra.get("elements", []):
            if e.get("bbox"):
                x1, y1, x2, y2 = map(int, e["bbox"])
                cv2.rectangle(out, (x1, y1), (x2, y2), (180, 200, 20), 1)
    if layers & {"defect_boxes", "defect_masks"}:
        for t in ra.get("texts", []):
            if t.get("bbox"):
                x1, y1, x2, y2 = map(int, t["bbox"])
                cv2.rectangle(out, (x1, y1), (x2, y2), (60, 170, 60) if t.get("visible") else (40, 40, 230), 1)
    ok, buf = cv2.imencode(".png", out)
    return buf.tobytes()


def evaluation_export(db: Session, run_id: str) -> bytes:
    run = db.get(EvaluationRun, run_id)
    resp = (db.query(ModelResponse, Question, ReferenceAnswer).join(Question, Question.id == ModelResponse.question_id)
            .join(ReferenceAnswer, ReferenceAnswer.question_id == Question.id).filter(ModelResponse.run_id == run_id).all())
    scores = db.query(EvaluationScore).filter(EvaluationScore.run_id == run_id).all()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        meta = {"run_id": run.id, "dataset_id": run.dataset_id, "status": run.status, "model_ids": run.model_ids, "settings": run.settings,
                "versions": run.versions, "is_mock": run.is_mock, "created_at": str(run.created_at), "completed_at": str(run.completed_at),
                "totals": {"total": run.total, "processed": run.processed, "correct": run.correct, "incorrect": run.incorrect, "failed": run.failed,
                           "input_tokens": run.input_tokens, "output_tokens": run.output_tokens, "estimated_cost_usd": run.estimated_cost_usd}}
        z.writestr("experiment.json", json.dumps(meta, indent=2))
        z.writestr("scores.json", json.dumps([{"model_config_id": s.model_config_id, "scope": s.scope, "metrics": s.metrics} for s in scores], indent=1))
        out = io.StringIO()
        w = csv.writer(out)
        w.writerow(["model_config_id", "repeat", "question_id", "capability", "template_id", "status", "gold_answer", "parsed_answer",
                    "is_correct", "score", "abs_error", "iou", "confidence", "failure_category", "latency_ms", "input_tokens", "output_tokens", "raw_response"])
        jl = io.StringIO()
        for r, q, ref in resp:
            w.writerow([r.model_config_id, r.repeat_index, q.id, q.capability, q.template_id, r.status, json.dumps(ref.gold_answer),
                        json.dumps(r.parsed_answer), r.is_correct, r.score, r.abs_error, r.iou, r.confidence, r.failure_category, r.latency_ms,
                        r.input_tokens, r.output_tokens, (r.raw_response or "").replace("\n", " ")[:2000]])
            jl.write(json.dumps({"model_config_id": r.model_config_id, "repeat": r.repeat_index, "question_id": q.id, "status": r.status,
                                 "raw_response": r.raw_response, "parsed_answer": r.parsed_answer, "gold_answer": ref.gold_answer,
                                 "is_correct": r.is_correct, "failure_category": r.failure_category, "error": r.error,
                                 "provider_settings": r.provider_settings}) + "\n")
        z.writestr("responses.csv", out.getvalue())
        z.writestr("responses.jsonl", jl.getvalue())
    return buf.getvalue()


def overlay_png(db: Session, sample_id: str, layers: set[str]) -> bytes:
    s = db.get(ImageSample, sample_id)
    img = cv2.imread(str(safe_data_path(s.image_path)), cv2.IMREAD_COLOR)
    ra = db.query(SceneSpecification).filter(SceneSpecification.sample_id == sample_id).one().render_annotations
    out = img.copy()
    if s.domain == "chart":
        return _chart_overlay(out, ra, layers)
    if "defect_masks" in layers:
        dm = cv2.imread(str(safe_data_path(s.defect_mask_path)), cv2.IMREAD_UNCHANGED)
        col = np.zeros_like(out)
        col[dm > 0] = (40, 40, 255)
        out = np.where((dm > 0)[..., None], (0.45 * col + 0.55 * out).astype(np.uint8), out)
    if "instance_masks" in layers:
        inst = cv2.imread(str(safe_data_path(s.instance_mask_path)), cv2.IMREAD_UNCHANGED)
        rng = np.random.default_rng(3)
        lut = rng.integers(60, 255, (int(inst.max()) + 1, 3)).astype(np.uint8)
        lut[0] = 0
        col = lut[inst]
        out = np.where((inst > 0)[..., None], (0.5 * col + 0.5 * out).astype(np.uint8), out)
    if "component_boxes" in layers:
        for c in ra["components"]:
            if c["bbox"] and c["present"]:
                x1, y1, x2, y2 = map(int, c["bbox"])
                r, g, b = TYPE_COLORS.get(c["type"], (255, 255, 255))
                cv2.rectangle(out, (x1, y1), (x2, y2), (b, g, r), 1)
                cv2.putText(out, c["type"][:3], (x1, max(10, y1 - 3)), cv2.FONT_HERSHEY_SIMPLEX, 0.33, (b, g, r), 1, cv2.LINE_AA)
    if "defect_boxes" in layers:
        for d in ra["defects"]:
            if d["bbox"]:
                x1, y1, x2, y2 = map(int, d["bbox"])
                color = (0, 0, 255) if d["observable"] else (0, 165, 255)
                cv2.rectangle(out, (x1 - 3, y1 - 3), (x2 + 3, y2 + 3), color, 2)
                cv2.putText(out, d["category"], (x1, min(out.shape[0] - 4, y2 + 14)), cv2.FONT_HERSHEY_SIMPLEX, 0.42, color, 1, cv2.LINE_AA)
    ok, buf = cv2.imencode(".png", out)
    return buf.tobytes()
