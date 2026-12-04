#!/usr/bin/env python3
"""Generate a dataset synchronously from config/generation.yaml (CLI overrides allowed).

    python scripts/generate_dataset.py                      # default demo (50 images, ~200 questions)
    python scripts/generate_dataset.py --images 200 --seed 7 --name big
    python scripts/generate_dataset.py --domain chart --images 60 --name charts      # chart-understanding only
    python scripts/generate_dataset.py --domain both --images 50 --chart-images 40   # PCB boards + charts
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.core.config import load_yaml_config  # noqa: E402
from app.database.session import SessionLocal, init_db  # noqa: E402
from app.dataset_management.service import create_dataset_record, run_generation  # noqa: E402
from app.evaluation.registry import sync_registry  # noqa: E402
from app.models.entities import Dataset  # noqa: E402
from app.schemas.dataset import GenerationConfig  # noqa: E402


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--name")
    p.add_argument("--images", type=int)
    p.add_argument("--questions-per-image", type=int)
    p.add_argument("--seed", type=int)
    p.add_argument("--perturbation", type=float)
    p.add_argument("--counterfactual-pairs", type=int)
    p.add_argument("--robustness-boards", type=int)
    p.add_argument("--domain", choices=["pcb", "chart", "both"], help="image families to generate (default from config: pcb)")
    p.add_argument("--chart-images", type=int, help="number of charts when --domain both")
    p.add_argument("--chart-types", nargs="+", choices=["bar", "line", "pie"])
    p.add_argument("--chart-robustness-sets", type=int, help="clean charts re-rendered under 5 conditions")
    a = p.parse_args()
    cfg = load_yaml_config("generation.yaml")
    for k, v in {"name": a.name, "image_count": a.images, "questions_per_image": a.questions_per_image, "seed": a.seed,
                 "perturbation_level": a.perturbation, "counterfactual_pairs": a.counterfactual_pairs,
                 "robustness_boards": a.robustness_boards}.items():
        if v is not None:
            cfg[k] = v
    if a.domain:
        cfg["domain"] = a.domain
    chart = dict(cfg.get("chart") or {})
    for k, v in {"image_count": a.chart_images, "chart_types": a.chart_types, "robustness_sets": a.chart_robustness_sets}.items():
        if v is not None:
            chart[k] = v
    cfg["chart"] = chart
    init_db()
    with SessionLocal() as db:
        sync_registry(db)
        ds = create_dataset_record(db, GenerationConfig(**cfg))
        did = ds.id
    print(f"generating {did} ...", flush=True)
    run_generation(did)
    with SessionLocal() as db:
        ds = db.get(Dataset, did)
        print(f"{ds.status}: {ds.message}")
        if ds.status == "completed":
            s = ds.stats
            print(f"  images={s['images']} questions={s['questions']} defective={s['defective_images']} controls={s['normal_images']}")
            print(f"  by capability: {s['by_capability']}")
            print(f"  splits (images): {s['by_split_images']}")
            print(f"  domains (images): {s.get('by_domain_images')}  chart types: {s.get('by_chart_type_images')}")
    return 0 if ds.status == "completed" else 1


if __name__ == "__main__":
    sys.exit(main())
