#!/usr/bin/env python3
"""Generate a chart-understanding dataset (bar / line / pie) - shorthand for generate_dataset.py --domain chart.

    python scripts/generate_charts.py                                   # 40 charts, 5 questions each
    python scripts/generate_charts.py --images 120 --chart-types bar pie --seed 3 --name bars-and-pies
    python scripts/run_evaluation.py --models mock:random-baseline       # evaluates the newest dataset
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

if __name__ == "__main__":
    args = sys.argv[1:]
    if "--domain" not in args:
        args = ["--domain", "chart"] + args
    if "--images" not in args:
        args += ["--images", "40"]
    if "--questions-per-image" not in args:
        args += ["--questions-per-image", "5"]
    if "--name" not in args:
        args += ["--name", "charts"]
    sys.argv = [sys.argv[0]] + args
    import generate_dataset  # noqa: E402
    sys.exit(generate_dataset.main())
