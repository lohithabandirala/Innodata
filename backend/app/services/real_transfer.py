"""Optional real-image transfer import (e.g. VisA PCB1-PCB4).

Only official annotations are used. VisA provides image-level normal/anomaly labels and pixel masks,
so only two question types are supported: defect presence (yes/no) and defect bounding box (when the
mask has exactly one connected region). Every other capability is reported as unsupported — no
reference answers are invented.

Expected layout (place it under <data_dir>/imports/<name>/):
    image_anno.csv   with columns: object,split,label,image,mask   (VisA split_csv format)
    <image paths relative to this folder>
"""
from __future__ import annotations

import csv
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path

import cv2
import numpy as np
from sqlalchemy.orm import Session

from app.core.config import ANNOTATION_VERSION, GENERATOR_VERSION, QUESTION_TEMPLATE_VERSION, settings
from app.dataset_management.service import sha256_file
from app.models.entities import Dataset, DefectAnnotationRow, ImageSample, Question, ReferenceAnswer, SceneSpecification

UNSUPPORTED = ["object_recognition", "counting", "orientation", "spatial_reasoning", "comparative_reasoning", "multi_step_reasoning"]


def import_root() -> Path:
    p = settings.data_dir / "imports"
    p.mkdir(parents=True, exist_ok=True)
    return p


def import_visa(db: Session, folder_name: str, max_images: int = 200, split_filter: str | None = "test") -> Dataset:
    if "/" in folder_name or "\\" in folder_name or folder_name.startswith("."):
        raise ValueError("folder_name must be a plain directory name under data/imports")
    root = (import_root() / folder_name).resolve()
    if import_root().resolve() not in root.parents or not root.is_dir():
        raise ValueError("import folder not found")
    csv_path = root / "image_anno.csv"
    if not csv_path.exists():
        raise ValueError("image_anno.csv not found (VisA split_csv format: object,split,label,image,mask)")
    ds = Dataset(id=f"real_{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}_{uuid.uuid4().hex[:6]}", name=f"real:{folder_name}",
                 version="1", generator_version=GENERATOR_VERSION, question_template_version=QUESTION_TEMPLATE_VERSION,
                 annotation_version=ANNOTATION_VERSION, seed=0, renderer="real-images", kind="real_transfer",
                 config={"source": folder_name, "split_filter": split_filter, "unsupported_capabilities": UNSUPPORTED}, status="running")
    db.add(ds)
    db.commit()
    n_img = n_q = 0
    with csv_path.open() as fh:
        rows = list(csv.DictReader(fh))
    for i, r in enumerate(rows):
        if split_filter and r.get("split") and r["split"] != split_filter:
            continue
        if n_img >= max_images:
            break
        src = (root / r["image"]).resolve()
        if root not in src.parents or not src.exists():
            continue
        img = cv2.imread(str(src))
        if img is None:
            continue
        H, W = img.shape[:2]
        sid = f"{ds.id}_{i:05d}"
        rel = Path("datasets") / ds.id / "samples" / sid
        (settings.data_dir / rel).mkdir(parents=True, exist_ok=True)
        dst = settings.data_dir / rel / "image.png"
        cv2.imwrite(str(dst), img)
        anomalous = r.get("label", "").strip().lower() in ("anomaly", "abnormal", "1", "defect")
        bbox = None
        if anomalous and r.get("mask"):
            mp = (root / r["mask"]).resolve()
            if root in mp.parents and mp.exists():
                m = cv2.imread(str(mp), cv2.IMREAD_GRAYSCALE)
                if m is not None:
                    shutil.copy(mp, settings.data_dir / rel / "defect_mask.png")
                    n, lab, st, _ = cv2.connectedComponentsWithStats((m > 0).astype(np.uint8))
                    if n == 2:  # background + exactly one region
                        x, y, w, h = st[1][:4]
                        bbox = [float(x), float(y), float(x + w), float(y + h)]
        s = ImageSample(id=sid, dataset_id=ds.id, board_id=Path(r["image"]).stem, design_id=r.get("object", "real"), group_id=sid,
                        variant="real", split="test", seed=0, width=W, height=H, image_path=str(rel / "image.png"),
                        instance_mask_path=None, defect_mask_path=str(rel / "defect_mask.png") if bbox else None, checksum=sha256_file(dst),
                        is_defective=anomalous, defect_categories=["anomaly"] if anomalous else [], difficulty="real", visual_difficulty=0.0,
                        quality_metrics={})
        db.add(s)
        db.add(SceneSpecification(sample_id=sid, spec={"real_image": True, "source": folder_name, "label": r.get("label")},
                                  render_annotations={"components": [], "defects": ([{"id": "d00", "category": "anomaly", "bbox": bbox, "observable": True,
                                                                                       "severity": "unknown", "mask_value": 255}] if bbox else [])}))
        q1 = Question(id=f"{sid}_Q00", sample_id=sid, dataset_id=ds.id, template_id="real_det_any", template_version=QUESTION_TEMPLATE_VERSION,
                      capability="defect_detection", difficulty="real", difficulty_score=0.0,
                      question_text="Does this circuit board show any visible manufacturing or assembly defect?", answer_type="yes_no",
                      evaluation_method="exact_match", split="test", set_kind="real_transfer")
        db.add(q1)
        db.add(ReferenceAnswer(question_id=q1.id, gold_answer="yes" if anomalous else "no", derivation="official_annotation"))
        n_q += 1
        if bbox:
            q2 = Question(id=f"{sid}_Q01", sample_id=sid, dataset_id=ds.id, template_id="real_loc_bbox", template_version=QUESTION_TEMPLATE_VERSION,
                          capability="localization", difficulty="real", difficulty_score=0.0,
                          question_text="Give the bounding box of the visible defect in normalized image coordinates [x1, y1, x2, y2] (0..1, origin top-left).",
                          answer_type="bbox", evaluation_method="iou", split="test", set_kind="real_transfer")
            db.add(q2)
            db.add(ReferenceAnswer(question_id=q2.id, gold_answer=[bbox[0] / W, bbox[1] / H, bbox[2] / W, bbox[3] / H], evidence_bbox=bbox,
                                   derivation="official_annotation_mask"))
            db.add(DefectAnnotationRow(sample_id=sid, defect_id="d00", category="anomaly", group="physical", bbox=bbox, severity="unknown",
                                       observable=True, visible_fraction=1.0, mask_value=255))
            n_q += 1
        n_img += 1
    ds.status = "completed"
    ds.progress = 1.0
    ds.stats = {"images": n_img, "questions": n_q, "unsupported_capabilities": UNSUPPORTED,
                "note": "Real-image transfer set; reported separately from synthetic results."}
    ds.completed_at = datetime.now(timezone.utc)
    db.commit()
    return ds
