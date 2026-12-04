"""Deterministic template questions for charts. Gold answers come from ChartGroundTruth (spec only).

Each template returns a `QuestionDraft` (shared with the PCB pipeline) or raises `Ambiguous`, in which
case the candidate is rejected and counted under `<template>:<reason>`.
"""
from __future__ import annotations

import random

from app.chart_generator.ground_truth import ChartGroundTruth
from app.chart_generator.spec import ChartSpec
from app.ground_truth.engine import Ambiguous
from app.question_generation.difficulty import difficulty_level
from app.question_generation.generator import QuestionDraft

CHART_CAPABILITIES = ("chart_extremum", "chart_value_reading", "chart_comparison", "chart_counting", "chart_ranking",
                      "chart_trend", "chart_text_reading")

# template id -> (capability, chart types it applies to, short description)
CHART_TEMPLATES: dict[str, tuple[str, tuple[str, ...], str]] = {
    "chart_bar_tallest": ("chart_extremum", ("bar",), "Which category has the tallest/longest bar"),
    "chart_bar_shortest": ("chart_extremum", ("bar",), "Which category has the shortest bar"),
    "chart_bar_value": ("chart_value_reading", ("bar",), "Value of category X (numeric, tolerance)"),
    "chart_bar_difference": ("chart_comparison", ("bar",), "Difference X minus Y (numeric, tolerance)"),
    "chart_bar_count_above": ("chart_counting", ("bar",), "How many bars exceed threshold T"),
    "chart_bar_ranking": ("chart_ranking", ("bar",), "Order categories from highest to lowest"),
    "chart_line_highest_series": ("chart_extremum", ("line",), "Which series is highest at x"),
    "chart_line_max_point": ("chart_extremum", ("line",), "At which x does series S peak"),
    "chart_line_value": ("chart_value_reading", ("line",), "Value of series S at x (numeric, tolerance)"),
    "chart_line_trend": ("chart_trend", ("line",), "Is series S increasing or decreasing overall"),
    "chart_pie_largest": ("chart_extremum", ("pie",), "Largest slice"),
    "chart_pie_smallest": ("chart_extremum", ("pie",), "Smallest slice"),
    "chart_pie_percentage": ("chart_value_reading", ("pie",), "Percentage of slice X (+/- percentage points)"),
    "chart_pie_compare": ("chart_comparison", ("pie",), "Which of two slices is larger"),
    "chart_count_categories": ("chart_counting", ("bar", "line", "pie"), "Number of categories / bars / points / slices"),
    "chart_read_title": ("chart_text_reading", ("bar", "line", "pie"), "Read the chart title (normalized text match)"),
    "chart_legend_color": ("chart_text_reading", ("bar", "line"), "Which legend series is drawn in colour C"),
}


def chart_visual_difficulty(spec: ChartSpec, gap_frac: float | None = None) -> float:
    q = spec.quality
    n = len(spec.categories) * (len(spec.series) if spec.chart_type != "pie" else 1)
    density = min(1.0, max(0.0, (n - 3) / 18))
    deg = min(1.0, q.noise_std / 12 + q.blur_sigma / 1.6 + (1 - q.downscale) / 0.5 + ((60 - q.jpeg_quality) / 50 if q.jpeg_quality else 0))
    close = 0.0 if gap_frac is None else min(1.0, max(0.0, (0.15 - gap_frac) / 0.12))
    v = (0.18 * density + 0.10 * (not spec.show_grid and spec.chart_type != "pie") + 0.10 * (not spec.show_value_labels)
         + 0.07 * (spec.label_rotation != 0) + 0.20 * deg + 0.20 * close)
    return round(v, 4)


class ChartQuestionGenerator:
    def __init__(self, gt: ChartGroundTruth, rng: random.Random):
        self.gt = gt
        self.spec = gt.spec
        self.rng = rng
        self.rejections: dict[str, int] = {}

    # ------------------------------------------------------------ helpers
    def _series(self):
        return self.rng.choice(self.spec.series)

    def _for(self, s) -> str:
        return f" for {s.name}" if len(self.spec.series) > 1 else ""

    def _opts(self, items) -> list[str]:
        return sorted(items, key=str.lower)

    def _draft(self, tid, text, atype, gold, method, ids, steps=1, options=None, gap=None, **tags) -> QuestionDraft:
        if set(ids) & set(self.gt.ann.occluded_elements):
            raise Ambiguous("evidence_occluded_by_legend")
        cap = CHART_TEMPLATES[tid][0]
        frac = (gap / self.gt.span) if gap is not None and self.spec.chart_type != "pie" else (gap / 100 if gap is not None else None)
        return QuestionDraft(template_id=tid, capability=cap, question_text=text, answer_type=atype, gold_answer=gold,
                             evaluation_method=method, options=options, evidence_instances=ids, evidence_bbox=self.gt.element_bbox(ids),
                             reasoning_steps=steps,
                             tags={"domain": "chart", "chart_type": self.spec.chart_type, "axis_span": self.gt.span,
                                   "gap_frac": round(frac, 4) if frac is not None else None, "candidates": list(self.spec.categories), **tags})

    def _unit(self) -> str:
        return f", as read on the '{self.spec.y_label}' axis" if self.spec.y_label and self.spec.chart_type != "pie" else ""

    # ------------------------------------------------------------ bar
    def _bar_ext(self, tid, kind):
        s = self._series()
        vals = self.gt.values(s.name)
        self.gt.require_labels(*vals)
        cat, gap = self.gt.extremum(vals, kind, self.gt.margin)
        word = ("tallest" if kind == "max" else "shortest") if self.spec.orientation == "vertical" else ("longest" if kind == "max" else "shortest")
        if len(self.spec.series) > 1:
            text = f"In the {s.name} series, which category has the {'highest' if kind == 'max' else 'lowest'} value?"
        else:
            text = f"Which category has the {word} bar?"
        return self._draft(tid, text, "choice", cat, "exact_match", self.gt.element_ids([cat], s.name), 1 + (len(self.spec.series) > 1),
                           self._opts(vals), gap, params={"series": s.name})

    def t_chart_bar_tallest(self):
        return self._bar_ext("chart_bar_tallest", "max")

    def t_chart_bar_shortest(self):
        return self._bar_ext("chart_bar_shortest", "min")

    def t_chart_bar_value(self):
        s = self._series()
        cat = self.rng.choice(self.spec.categories)
        self.gt.require_labels(cat)
        if len(self.spec.series) > 1:
            self.gt.require_legend()
        v = self.gt.values(s.name)[cat]
        return self._draft("chart_bar_value", f"What is the value of {cat}{self._for(s)}{self._unit()}?", "number", v, "numeric_tolerance",
                           self.gt.element_ids([cat], s.name), 1, params={"series": s.name, "category": cat})

    def t_chart_bar_difference(self):
        s = self._series()
        a, b = self.rng.sample(self.spec.categories, 2)
        self.gt.require_labels(a, b)
        if len(self.spec.series) > 1:
            self.gt.require_legend()
        vals = self.gt.values(s.name)
        d = round(vals[a] - vals[b], 4)
        return self._draft("chart_bar_difference", f"What is the value of {a} minus the value of {b}{self._for(s)}? Answer with a signed number.",
                           "number", d, "numeric_tolerance", self.gt.element_ids([a, b], s.name), 2, tol_scale=2.0,
                           params={"series": s.name, "a": a, "b": b})

    def t_chart_bar_count_above(self):
        s = self._series()
        vals = self.gt.values(s.name)
        ks = list(range(2, 9))
        self.rng.shuffle(ks)
        last = None
        for k in ks:
            thr = self.spec.axis_min + self.gt.span * k / 10
            thr = round(thr, 2) if self.gt.span < 20 else round(thr)
            try:
                c = self.gt.count_above(vals, thr)
            except Ambiguous as e:
                last = e
                continue
            ids = self.gt.element_ids([k2 for k2, v in vals.items() if v > thr], s.name)
            thr_s = f"{thr:g}"
            return self._draft("chart_bar_count_above", f"How many bars{self._for(s)} have a value greater than {thr_s}?", "integer", c,
                               "numeric_exact", ids, 2, threshold=thr, params={"series": s.name, "threshold": thr})
        raise last or Ambiguous("no_threshold")

    def t_chart_bar_ranking(self):
        if len(self.spec.series) > 1:
            raise Ambiguous("ranking_single_series_only")
        vals = self.gt.values()
        self.gt.require_labels(*vals)
        order = self.gt.ranking(vals, self.gt.margin)
        gap = min(vals[a] - vals[b] for a, b in zip(order, order[1:]))
        return self._draft("chart_bar_ranking", "List all categories ordered from the highest value to the lowest value.", "ranking", order,
                           "ranking", self.gt.element_ids(order), 3, self._opts(vals), gap)

    # ------------------------------------------------------------ line
    def t_chart_line_highest_series(self):
        if len(self.spec.series) < 2:
            raise Ambiguous("single_series")
        self.gt.require_legend()
        cat = self.rng.choice(self.spec.categories)
        self.gt.require_labels(cat)
        name, gap = self.gt.highest_series_at(cat)
        return self._draft("chart_line_highest_series", f"At {self.spec.x_label.lower() or 'x'} {cat}, which series has the highest value?", "choice",
                           name, "exact_match", self.gt.element_ids([cat]), 2, self._opts([s.name for s in self.spec.series]), gap,
                           params={"category": cat})

    def t_chart_line_max_point(self):
        s = self._series()
        if len(self.spec.series) > 1:
            self.gt.require_legend()
        vals = self.gt.values(s.name)
        cat, gap = self.gt.extremum(vals, "max", self.gt.margin)
        self.gt.require_labels(cat)
        xl = self.spec.x_label.lower() or "x value"
        text = f"At which {xl} does {s.name} reach its maximum value?" if len(self.spec.series) > 1 else f"At which {xl} does the line reach its maximum value?"
        return self._draft("chart_line_max_point", text, "choice", cat, "exact_match", self.gt.element_ids([cat], s.name), 2,
                           list(self.spec.categories), gap, params={"series": s.name})

    def t_chart_line_value(self):
        s = self._series()
        if len(self.spec.series) > 1:
            self.gt.require_legend()
        cat = self.rng.choice(self.spec.categories)
        self.gt.require_labels(cat)
        v = self.gt.values(s.name)[cat]
        who = f"{s.name}" if len(self.spec.series) > 1 else "the line"
        return self._draft("chart_line_value", f"What is the value of {who} at {self.spec.x_label.lower() or 'x'} {cat}{self._unit()}?", "number", v,
                           "numeric_tolerance", self.gt.element_ids([cat], s.name), 1, params={"series": s.name, "category": cat})

    def t_chart_line_trend(self):
        s = self._series()
        if len(self.spec.series) > 1:
            self.gt.require_legend()
        tr = self.gt.trend(s.name)
        who = s.name if len(self.spec.series) > 1 else "the plotted series"
        first, last = self.spec.categories[0], self.spec.categories[-1]
        return self._draft("chart_line_trend", f"From {first} to {last}, does {who} increase or decrease overall?", "choice", tr, "exact_match",
                           self.gt.element_ids(self.spec.categories, s.name), 2, ["increasing", "decreasing"], params={"series": s.name})

    # ------------------------------------------------------------ pie
    def _pie_ext(self, tid, kind):
        p = self.gt.percentages()
        self.gt.require_labels(*p)
        cat, gap = self.gt.extremum(p, kind, self.gt.v["pie_tie_margin_pct"])
        return self._draft(tid, f"Which slice of the pie chart is the {'largest' if kind == 'max' else 'smallest'}?", "choice", cat, "exact_match",
                           self.gt.element_ids([cat]), 1, self._opts(p), gap)

    def t_chart_pie_largest(self):
        return self._pie_ext("chart_pie_largest", "max")

    def t_chart_pie_smallest(self):
        return self._pie_ext("chart_pie_smallest", "min")

    def t_chart_pie_percentage(self):
        p = self.gt.percentages()
        cat = self.rng.choice(self.spec.categories)
        self.gt.require_labels(cat)
        return self._draft("chart_pie_percentage", f"What percentage of the whole does the {cat} slice represent?", "number", round(p[cat], 2),
                           "numeric_tolerance", self.gt.element_ids([cat]), 1 + (not self.spec.show_value_labels), percent=True,
                           params={"category": cat})

    def t_chart_pie_compare(self):
        p = self.gt.percentages()
        a, b = self.rng.sample(self.spec.categories, 2)
        self.gt.require_labels(a, b)
        win, gap = self.gt.extremum({a: p[a], b: p[b]}, "max", self.gt.v["pie_tie_margin_pct"])
        return self._draft("chart_pie_compare", f"Which slice is larger: {a} or {b}?", "choice", win, "exact_match", self.gt.element_ids([a, b]), 1,
                           self._opts([a, b]), gap, params={"a": a, "b": b})

    # ------------------------------------------------------------ all chart types
    def t_chart_count_categories(self):
        hidden = [c for c in self.spec.categories if not self.gt.ann.label_visible.get(c, False)]
        if hidden and self.spec.chart_type == "pie":
            raise Ambiguous("slice_label_not_visible")
        n = len(self.spec.categories)
        if self.spec.chart_type == "bar":
            text = "How many category groups are shown on the chart?" if len(self.spec.series) > 1 else "How many bars are shown in the chart?"
        elif self.spec.chart_type == "line":
            text = f"How many data points (markers) does each line have?" if len(self.spec.series) > 1 else "How many data points (markers) does the line have?"
        else:
            text = "How many slices does the pie chart have?"
        return self._draft("chart_count_categories", text, "integer", n, "numeric_exact", self.gt.element_ids(self.spec.categories), 1)

    def t_chart_read_title(self):
        title = next((t for t in self.gt.ann.texts if t.role == "title"), None)
        if title is None or not title.visible:
            raise Ambiguous("title_not_visible")
        return self._draft("chart_read_title", "What is the title of the chart? Answer with the title text exactly as written.", "text", self.spec.title,
                           "normalized_text", [], 1, candidates=[self.spec.title])

    def t_chart_legend_color(self):
        if len(self.spec.series) < 2:
            raise Ambiguous("no_legend")
        self.gt.require_legend()
        s = self._series()
        return self._draft("chart_legend_color", f"According to the legend, which series is drawn in {s.color_name}?", "choice", s.name, "exact_match",
                           [], 1, self._opts([x.name for x in self.spec.series]), params={"color": s.color_name})

    # ------------------------------------------------------------ driver
    def applicable(self) -> list[str]:
        return [t for t, (_, types, _) in CHART_TEMPLATES.items() if self.spec.chart_type in types]

    def run_template(self, name: str) -> QuestionDraft | None:
        try:
            return getattr(self, "t_" + name)()
        except Ambiguous as e:
            key = f"{name}:{str(e).split(':')[0]}"
            self.rejections[key] = self.rejections.get(key, 0) + 1
            return None

    def generate(self, n: int, templates: list[str] | None = None) -> list[QuestionDraft]:
        names = [t for t in self.applicable() if not templates or t in templates]
        self.rng.shuffle(names)
        # always-answerable templates (title, count) go last so they do not crowd out visual-reasoning templates
        easy = ("chart_read_title", "chart_count_categories")
        names = [t for t in names if t not in easy] + [t for t in names if t in easy]
        out, seen = [], set()
        for attempt in range(3):
            for name in names:
                if len(out) >= n:
                    return out
                if any(q.template_id == name for q in out) and attempt == 0:
                    continue
                q = self.run_template(name)
                if q is not None and q.question_text not in seen:
                    seen.add(q.question_text)
                    out.append(q)
        return out


def annotate_chart_questions(drafts: list[QuestionDraft], spec: ChartSpec) -> list[tuple[QuestionDraft, str, float]]:
    out = []
    for q in drafts:
        v = chart_visual_difficulty(spec, q.tags.get("gap_frac"))
        level, score = difficulty_level(v, q.reasoning_steps)
        out.append((q, level, score))
    return out
