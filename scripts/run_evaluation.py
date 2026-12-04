#!/usr/bin/env python3
"""Run an evaluation synchronously and print the scores.

    python scripts/run_evaluation.py --models mock:random-baseline mock:constant-baseline
    python scripts/run_evaluation.py --models openai:gpt-4.1 --max-questions 40     # needs OPENAI_API_KEY
    python scripts/run_evaluation.py --list-models
    python scripts/run_evaluation.py --models mock:random-baseline --domains chart  # only chart questions of a mixed dataset
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.database.session import SessionLocal, init_db  # noqa: E402
from app.evaluation.registry import key_present, sync_registry  # noqa: E402
from app.evaluation.runner import RunRequest, create_run, execute_run  # noqa: E402
from app.models.entities import Dataset, EvaluationRun, EvaluationScore, ModelConfiguration  # noqa: E402


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--dataset", help="dataset id (default: newest completed)")
    p.add_argument("--models", nargs="+")
    p.add_argument("--max-questions", type=int)
    p.add_argument("--repeats", type=int, default=1)
    p.add_argument("--capabilities", nargs="+")
    p.add_argument("--domains", nargs="+", choices=["pcb", "chart"], help="restrict to PCB and/or chart questions")
    p.add_argument("--force-new", action="store_true")
    p.add_argument("--list-models", action="store_true")
    a = p.parse_args()
    init_db()
    with SessionLocal() as db:
        sync_registry(db)
        if a.list_models or not a.models:
            for m in db.query(ModelConfiguration).all():
                print(f"{'READY ' if key_present(m) else 'no-key'}  {m.id:45s} {m.display_name}" + ("  [MOCK]" if m.is_mock else ""))
            return 0
        ds_id = a.dataset or db.query(Dataset).filter(Dataset.status == "completed").order_by(Dataset.created_at.desc()).first().id
        run, created = create_run(db, RunRequest(dataset_id=ds_id, model_ids=a.models, max_questions=a.max_questions, repeats=a.repeats,
                                                 capabilities=a.capabilities, domains=a.domains, force_new=a.force_new))
        rid = run.id
    print(f"run {rid} on {ds_id} ({'new' if created else 'existing'})", flush=True)
    if created:
        execute_run(rid)
    with SessionLocal() as db:
        run = db.get(EvaluationRun, rid)
        print(f"status={run.status} processed={run.processed}/{run.total} correct={run.correct} failed={run.failed}")
        for s in db.query(EvaluationScore).filter(EvaluationScore.run_id == rid).all():
            m = s.metrics
            print(f"\n{s.model_config_id}: overall {m['overall_score']} (CI {m['overall_ci95']}), raw acc {m['raw_accuracy']}")
            for c, v in m["capabilities"].items():
                print(f"   {c:24s} acc {v['accuracy']:.3f}  n={v['n']}")
            if m.get("domain_scores"):
                print(f"   domain scores: {m['domain_scores']}")
            for ct, v in (m.get("by_chart_type") or {}).items():
                print(f"   chart:{ct:18s} acc {v['accuracy']:.3f}  n={v['n']}")
    print(f"\nreport: GET /api/export/report/{rid}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
