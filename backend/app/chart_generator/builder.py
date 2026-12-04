"""Seeded procedural chart-spec sampler. Same seed -> identical spec (and therefore identical image)."""
from __future__ import annotations

import random

from app.chart_generator.config import chart_config
from app.chart_generator.spec import NAMED_COLORS, ChartQuality, ChartSeries, ChartSpec

# (categories, bar title, category-axis label, value-axis label, pie title) - titles match their categories
CATEGORY_POOLS = [
    (["Apples", "Bananas", "Cherries", "Dates", "Figs", "Grapes", "Kiwis", "Lemons", "Mangoes", "Oranges", "Pears", "Plums"],
     "Fruit Sold This Week", "Fruit", "Crates", "Favourite Fruit (Survey)"),
    (["Berlin", "Cairo", "Delhi", "Lagos", "Lima", "Madrid", "Oslo", "Paris", "Quito", "Rome", "Seoul", "Tokyo"],
     "Visitors by City", "City", "Visitors (thousands)", "Share of Visitors by City"),
    (["Alpha", "Bravo", "Charlie", "Delta", "Echo", "Foxtrot", "Golf", "Hotel", "India", "Juliet", "Kilo", "Mike"],
     "Survey Responses by Team", "Team", "Responses", "Budget Allocation by Team"),
    (["Cotton", "Denim", "Linen", "Nylon", "Rayon", "Satin", "Silk", "Suede", "Tweed", "Velvet", "Wool", "Jersey"],
     "Orders by Material", "Material", "Orders", "Order Mix by Material"),
    (["Basil", "Cumin", "Dill", "Fennel", "Ginger", "Mint", "Nutmeg", "Oregano", "Paprika", "Sage", "Thyme", "Turmeric"],
     "Monthly Usage by Spice", "Spice", "Grams", "Spice Rack Composition"),
]
LINE_TITLES = [("Revenue Over Time", "Year", "Revenue ($M)"), ("Average Temperature", "Month", "Temperature (°C)"),
               ("Active Users", "Year", "Users (thousands)"), ("Website Traffic", "Month", "Sessions (thousands)")]
SERIES_POOLS = [["North", "South", "East", "West"], ["2022", "2023", "2024", "2025"], ["Product A", "Product B", "Product C", "Product D"],
                ["Online", "Retail", "Wholesale", "Partner"]]
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
NICE_MAX = [10, 20, 50, 100, 200, 500, 1000]
COLOR_ORDER = list(NAMED_COLORS)


def _round(v: float, decimals: int) -> float:
    return round(v, decimals) if decimals else float(int(round(v)))


def _bar_values(rng: random.Random, n: int, lo: float, hi: float, decimals: int, near_tie: bool, margin: float) -> list[float]:
    """Distinct values; optionally the top two sit just above the tie-rejection margin (a hard near-tie)."""
    for _ in range(200):
        vals = [_round(rng.uniform(lo, hi), decimals) for _ in range(n)]
        if len(set(vals)) < n:
            continue
        if near_tie and n >= 2:
            order = sorted(range(n), key=lambda i: -vals[i])
            gap = rng.uniform(1.15, 1.9) * margin
            cand = _round(vals[order[0]] - gap, decimals)
            if cand > lo and cand not in vals:
                vals[order[1]] = cand
        return vals
    return vals


def sample_chart_spec(seed: int, chart_id: str, design_id: str, difficulty: str, chart_type: str | None = None,
                      cfg: dict | None = None) -> ChartSpec:
    cfg = cfg or chart_config()
    gen, val = cfg["generation"], cfg["validation"]
    prof = gen["difficulty_profiles"][difficulty]
    rng = random.Random(seed)
    ctype = chart_type or rng.choice(list(gen["chart_types"]))
    lo_n, hi_n = prof["categories"]
    axis_max = float(rng.choice(NICE_MAX))
    decimals = 1 if axis_max <= 20 else 0
    span = axis_max
    margin = val["tie_margin_frac"] * span
    near_tie = rng.random() < prof["near_tie"]
    show_grid = rng.random() < prof["grid"]
    show_vl = rng.random() < prof["value_labels"]
    rotation = rng.choice([30, 45, 60]) if rng.random() < prof["rotate"] else 0
    quality = ChartQuality()
    if rng.random() < prof["degrade"]:
        kind = rng.choice(["noise", "blur", "jpeg", "downscale"])
        strength = {"easy": 0.5, "medium": 0.6, "hard": 0.85, "expert": 1.0}[difficulty]
        if kind == "noise":
            quality.noise_std = round(10 * strength, 2)
        elif kind == "blur":
            quality.blur_sigma = round(1.4 * strength, 2)
        elif kind == "jpeg":
            quality.jpeg_quality = int(40 - 25 * strength)
        else:
            quality.downscale = round(1 - 0.5 * strength, 2)
    pool, bar_title, cat_label, val_label, pie_title = rng.choice(CATEGORY_POOLS)
    colors = COLOR_ORDER[:]
    rng.shuffle(colors)

    if ctype == "bar":
        n = rng.randint(lo_n, hi_n)
        cats = sorted(rng.sample(pool, n)) if rng.random() < 0.5 else rng.sample(pool, n)
        title, xl, yl = bar_title, cat_label, val_label
        grouped = difficulty in ("medium", "hard", "expert") and rng.random() < 0.35 and n <= 8
        orientation = "horizontal" if rng.random() < 0.3 else "vertical"
        n_series = rng.randint(2, 3) if grouped else 1
        snames = rng.sample(rng.choice(SERIES_POOLS), n_series) if grouped else [yl.split(" (")[0]]
        series = []
        for k in range(n_series):
            vals = _bar_values(rng, n, 0.06 * axis_max, 0.95 * axis_max, decimals, near_tie and k == 0, margin)
            series.append(ChartSeries(name=snames[k], values=vals, color=NAMED_COLORS[colors[k]], color_name=colors[k]))
        if orientation == "horizontal":
            rotation = 0  # category labels are horizontal on the y axis
        return ChartSpec(chart_id=chart_id, design_id=design_id, seed=seed, chart_type="bar", orientation=orientation, grouped=grouped,
                         title=title, x_label=xl, y_label=yl,
                         categories=cats, series=series, axis_min=0.0, axis_max=axis_max, show_grid=show_grid,
                         show_value_labels=show_vl and n * n_series <= 16, label_rotation=rotation, show_legend=grouped,
                         value_decimals=decimals, width=gen["width"], height=gen["height"], quality=quality, difficulty_target=difficulty)

    if ctype == "line":
        title, xl, yl = rng.choice(LINE_TITLES)
        n = max(4, rng.randint(lo_n, hi_n + 2))
        if xl == "Month":
            n = min(n, 12)
            start = rng.randint(0, 12 - n)
            cats = MONTHS[start:start + n]
        else:
            y0 = rng.randint(2008, 2014)
            cats = [str(y0 + i) for i in range(n)]
        n_series = {"easy": 1, "medium": rng.randint(1, 2), "hard": rng.randint(2, 3), "expert": rng.randint(3, 4)}[difficulty]
        snames = rng.sample(rng.choice([p for p in SERIES_POOLS if not p[0].isdigit()]), n_series)  # no year-named series on a year axis
        series = []
        for k in range(n_series):
            drift = rng.choice([-1, 1]) * rng.uniform(0.02, 0.08) * axis_max if rng.random() < 0.8 else 0.0
            v = rng.uniform(0.25, 0.75) * axis_max
            vals = []
            for _ in range(n):
                vals.append(_round(min(0.97 * axis_max, max(0.03 * axis_max, v)), decimals))
                v += drift + rng.gauss(0, 0.05 * axis_max)
            series.append(ChartSeries(name=snames[k], values=vals, color=NAMED_COLORS[colors[k]], color_name=colors[k]))
        return ChartSpec(chart_id=chart_id, design_id=design_id, seed=seed, chart_type="line", title=title, x_label=xl, y_label=yl,
                         categories=cats, series=series, axis_min=0.0, axis_max=axis_max, show_grid=show_grid, show_value_labels=False,
                         label_rotation=rotation if n > 7 else 0, show_legend=n_series > 1, value_decimals=decimals,
                         width=gen["width"], height=gen["height"], quality=quality, difficulty_target=difficulty)

    # pie
    n = min(8, max(3, rng.randint(lo_n, hi_n) - 1))
    cats = rng.sample(pool, n)
    pie_margin_units = val["pie_tie_margin_pct"]
    for _ in range(200):
        vals = [float(rng.randint(3, 40)) for _ in range(n)]
        if near_tie:
            order = sorted(range(n), key=lambda i: -vals[i])
            total = sum(vals)
            # make the top two slices differ by ~1.2-1.9x the percentage-point margin
            gap = max(1.0, round(rng.uniform(1.2, 1.9) * pie_margin_units / 100 * total))
            vals[order[1]] = max(1.0, vals[order[0]] - gap)
        if len(set(vals)) == n:
            break
    series = [ChartSeries(name="share", values=vals, color=NAMED_COLORS[colors[0]], color_name=colors[0])]
    return ChartSpec(chart_id=chart_id, design_id=design_id, seed=seed, chart_type="pie", title=pie_title, categories=cats,
                     series=series, axis_min=0.0, axis_max=100.0, show_grid=False, show_value_labels=show_vl, show_legend=False,
                     value_decimals=1, width=gen["width"], height=gen["height"], quality=quality, difficulty_target=difficulty)


def slice_colors(spec: ChartSpec) -> list[tuple[str, str]]:
    """Deterministic per-slice (name, hex) colours for pie charts."""
    order = [spec.series[0].color_name] + [c for c in COLOR_ORDER if c != spec.series[0].color_name]
    return [(order[i % len(order)], NAMED_COLORS[order[i % len(order)]]) for i in range(len(spec.categories))]
