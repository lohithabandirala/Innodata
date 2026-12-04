"""Loader for config/charts.yaml with built-in defaults (the file is optional)."""
from __future__ import annotations

import copy

from app.core.config import load_yaml_config

DEFAULTS: dict = {
    "generation": {
        "chart_types": ["bar", "line", "pie"], "width": 800, "height": 600,
        "difficulty_profiles": {
            "easy": {"categories": [3, 5], "grid": 1.0, "value_labels": 0.6, "rotate": 0.0, "near_tie": 0.0, "degrade": 0.0},
            "medium": {"categories": [4, 7], "grid": 0.7, "value_labels": 0.3, "rotate": 0.2, "near_tie": 0.2, "degrade": 0.2},
            "hard": {"categories": [6, 10], "grid": 0.4, "value_labels": 0.1, "rotate": 0.5, "near_tie": 0.5, "degrade": 0.5},
            "expert": {"categories": [8, 12], "grid": 0.3, "value_labels": 0.0, "rotate": 0.6, "near_tie": 0.7, "degrade": 0.7},
        },
    },
    "validation": {"tie_margin_frac": 0.04, "pie_tie_margin_pct": 2.0, "threshold_margin_frac": 0.03,
                   "trend_min_change_frac": 0.15, "max_ranking_items": 6},
    "scoring": {"numeric_rel_tol": 0.05, "numeric_abs_tol_frac": 0.02, "percent_abs_tol": 2.5,
                "weights": {"chart_extremum": 0.20, "chart_value_reading": 0.20, "chart_comparison": 0.15, "chart_counting": 0.15,
                            "chart_ranking": 0.10, "chart_trend": 0.10, "chart_text_reading": 0.10}},
}


def _merge(a: dict, b: dict) -> dict:
    out = copy.deepcopy(a)
    for k, v in (b or {}).items():
        out[k] = _merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def chart_config() -> dict:
    return _merge(DEFAULTS, load_yaml_config("charts.yaml"))
