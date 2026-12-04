"""Chart ground truth: pure functions over ChartSpec (+ annotations only for label visibility).

No model output is ever consulted. Every query either returns a unique answer or raises `Ambiguous`
(near-ties within the configured margin, threshold too close to a value, unreadable labels, unclear trend).
"""
from __future__ import annotations

from app.chart_generator.spec import ChartAnnotations, ChartSpec
from app.ground_truth.engine import Ambiguous


class ChartGroundTruth:
    def __init__(self, spec: ChartSpec, ann: ChartAnnotations, validation: dict):
        self.spec = spec
        self.ann = ann
        self.v = validation
        self.span = float(spec.axis_max - spec.axis_min)

    # ------------------------------------------------------------ basics
    @property
    def margin(self) -> float:
        return self.v["tie_margin_frac"] * self.span

    def values(self, series: str | None = None) -> dict[str, float]:
        s = self.spec.series[0] if series is None else self.spec.series_by_name(series)
        return dict(zip(self.spec.categories, s.values))

    def percentages(self) -> dict[str, float]:
        vals = self.values()
        tot = sum(vals.values())
        return {k: v / tot * 100 for k, v in vals.items()}

    def require_labels(self, *cats: str) -> None:
        for c in cats:
            if not self.ann.label_visible.get(c, False):
                raise Ambiguous(f"label_not_visible:{c}")

    def require_legend(self) -> None:
        if len(self.spec.series) > 1:
            if not self.spec.show_legend:
                raise Ambiguous("no_legend")
            for s in self.spec.series:
                if not self.ann.legend_visible.get(s.name, False):
                    raise Ambiguous(f"legend_not_visible:{s.name}")

    def element_ids(self, cats, series: str | None = None) -> list[str]:
        out = []
        for e in self.ann.elements:
            if e.category in cats and (series is None or e.series == series):
                out.append(e.id)
        return out

    def element_bbox(self, ids: list[str]) -> list[float] | None:
        bs = [e.bbox for e in self.ann.elements if e.id in ids and e.bbox]
        if not bs:
            return None
        return [min(b[0] for b in bs), min(b[1] for b in bs), max(b[2] for b in bs), max(b[3] for b in bs)]

    # ------------------------------------------------------------ queries
    def extremum(self, values: dict[str, float], kind: str, margin: float) -> tuple[str, float]:
        """Return (category, gap) of the unique max/min; raise when the runner-up is within `margin`."""
        if len(values) < 2:
            raise Ambiguous("too_few_values")
        order = sorted(values.items(), key=lambda kv: (-kv[1] if kind == "max" else kv[1]))
        gap = abs(order[0][1] - order[1][1])
        if gap < margin:
            raise Ambiguous("near_tie")
        return order[0][0], gap

    def count_above(self, values: dict[str, float], threshold: float) -> int:
        tm = self.v["threshold_margin_frac"] * self.span
        if any(abs(v - threshold) < tm for v in values.values()):
            raise Ambiguous("value_near_threshold")
        return sum(1 for v in values.values() if v > threshold)

    def ranking(self, values: dict[str, float], margin: float) -> list[str]:
        if len(values) > self.v["max_ranking_items"]:
            raise Ambiguous("too_many_items_to_rank")
        order = sorted(values, key=lambda k: -values[k])
        gaps = [values[a] - values[b] for a, b in zip(order, order[1:])]
        if min(gaps) < margin:
            raise Ambiguous("near_tie_in_ranking")
        return order

    def trend(self, series: str) -> str:
        ys = list(self.values(series).values())
        n = len(ys)
        xm = (n - 1) / 2
        ym = sum(ys) / n
        slope = sum((i - xm) * (y - ym) for i, y in enumerate(ys)) / sum((i - xm) ** 2 for i in range(n))
        change = ys[-1] - ys[0]
        if abs(change) < self.v["trend_min_change_frac"] * self.span:
            raise Ambiguous("trend_too_flat")
        if (slope > 0) != (change > 0):
            raise Ambiguous("trend_endpoints_disagree_with_slope")
        return "increasing" if change > 0 else "decreasing"

    def highest_series_at(self, cat: str) -> tuple[str, float]:
        vals = {s.name: s.values[self.spec.categories.index(cat)] for s in self.spec.series}
        return self.extremum(vals, "max", self.margin)

    def min_gap(self, values: dict[str, float]) -> float:
        vs = sorted(values.values())
        return min((b - a for a, b in zip(vs, vs[1:])), default=self.span)
