"""Matplotlib (Agg, object API - no pyplot global state) renderer for ChartSpec.

Produces an RGB uint8 image plus ChartAnnotations with pixel bounding boxes of every bar, line point and
pie slice, and of tick/legend/title text (with a readability flag). Robustness degradations (noise, blur,
JPEG, downscale) are applied after rasterisation with a seeded RNG, and never move geometry, so the
annotation boxes stay valid for every variant.
"""
from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np
from matplotlib.figure import Figure
from matplotlib.backends.backend_agg import FigureCanvasAgg

from app.chart_generator.builder import slice_colors
from app.chart_generator.spec import ChartAnnotations, ChartElement, ChartSpec, TextElement


@dataclass
class ChartRenderResult:
    image: np.ndarray          # H x W x 3 uint8 RGB
    annotations: ChartAnnotations


def _bbox(artist, renderer, H) -> list[float] | None:
    try:
        e = artist.get_window_extent(renderer)
    except Exception:
        return None
    if not np.all(np.isfinite([e.x0, e.y0, e.x1, e.y1])):
        return None
    return [round(float(e.x0), 1), round(float(H - e.y1), 1), round(float(e.x1), 1), round(float(H - e.y0), 1)]


def _overlap(a, b, tol=1.0) -> bool:
    return not (a[2] - tol <= b[0] or b[2] - tol <= a[0] or a[3] - tol <= b[1] or b[3] - tol <= a[1])


def _mark_visibility(texts: list[TextElement], W: int, H: int) -> None:
    for i, t in enumerate(texts):
        b = t.bbox
        if not b or b[0] < 0 or b[1] < 0 or b[2] > W or b[3] > H or (b[2] - b[0]) < 3:
            t.visible = False
            continue
        for j, u in enumerate(texts):
            if i != j and u.bbox and _overlap(b, u.bbox):
                t.visible = False
                break


def _fmt(v: float, d: int) -> str:
    return f"{v:.{d}f}" if d else f"{int(round(v))}"


def degrade(img: np.ndarray, spec: ChartSpec) -> np.ndarray:
    q = spec.quality
    out = img
    if q.downscale < 1.0:
        h, w = out.shape[:2]
        small = cv2.resize(out, (max(8, int(w * q.downscale)), max(8, int(h * q.downscale))), interpolation=cv2.INTER_AREA)
        out = cv2.resize(small, (w, h), interpolation=cv2.INTER_LINEAR)
    if q.blur_sigma > 0:
        out = cv2.GaussianBlur(out, (0, 0), q.blur_sigma)
    if q.noise_std > 0:
        rng = np.random.default_rng(spec.seed + 17)
        out = np.clip(out.astype(np.float32) + rng.normal(0, q.noise_std, out.shape), 0, 255).astype(np.uint8)
    if q.jpeg_quality:
        ok, buf = cv2.imencode(".jpg", cv2.cvtColor(out, cv2.COLOR_RGB2BGR), [cv2.IMWRITE_JPEG_QUALITY, int(q.jpeg_quality)])
        out = cv2.cvtColor(cv2.imdecode(buf, cv2.IMREAD_COLOR), cv2.COLOR_BGR2RGB)
    return out


def render_chart(spec: ChartSpec) -> ChartRenderResult:
    W, H = spec.width, spec.height
    fig = Figure(figsize=(W / spec.dpi, H / spec.dpi), dpi=spec.dpi, facecolor="white")
    canvas = FigureCanvasAgg(fig)
    ax = fig.add_subplot(111)
    elements: list[ChartElement] = []
    value_texts = []
    cat_texts_src = []
    n = len(spec.categories)

    if spec.chart_type == "bar":
        k = len(spec.series)
        width = 0.8 / k
        x = np.arange(n)
        containers = []
        for si, s in enumerate(spec.series):
            pos = x - 0.4 + width * (si + 0.5)
            if spec.orientation == "vertical":
                c = ax.bar(pos, s.values, width=width * 0.95, color=s.color, label=s.name, zorder=3)
            else:
                c = ax.barh(pos, s.values, height=width * 0.95, color=s.color, label=s.name, zorder=3)
            containers.append((s, c))
            if spec.show_value_labels:
                value_texts += list(ax.bar_label(c, labels=[_fmt(v, spec.value_decimals) for v in s.values], padding=2, fontsize=8))
        if spec.orientation == "vertical":
            ax.set_xticks(x)
            ax.set_xticklabels(spec.categories, rotation=spec.label_rotation, ha="right" if spec.label_rotation else "center")
            ax.set_ylim(spec.axis_min, spec.axis_max)
            ax.set_xlabel(spec.x_label)
            ax.set_ylabel(spec.y_label)
            if spec.show_grid:
                ax.yaxis.grid(True, color="#cccccc", linewidth=0.8, zorder=0)
        else:
            ax.set_yticks(x)
            ax.set_yticklabels(spec.categories)
            ax.invert_yaxis()  # first category on top, reading order
            ax.set_xlim(spec.axis_min, spec.axis_max)
            ax.set_ylabel(spec.x_label)   # x_label = category axis, y_label = value axis (spec convention)
            ax.set_xlabel(spec.y_label)
            if spec.show_grid:
                ax.xaxis.grid(True, color="#cccccc", linewidth=0.8, zorder=0)
    elif spec.chart_type == "line":
        x = np.arange(n)
        for s in spec.series:
            ax.plot(x, s.values, marker="o", markersize=4, linewidth=2, color=s.color, label=s.name, zorder=3)
        ax.set_xticks(x)
        ax.set_xticklabels(spec.categories, rotation=spec.label_rotation, ha="right" if spec.label_rotation else "center")
        ax.set_ylim(spec.axis_min, spec.axis_max)
        ax.set_xlabel(spec.x_label)
        ax.set_ylabel(spec.y_label)
        if spec.show_grid:
            ax.grid(True, color="#cccccc", linewidth=0.8, zorder=0)
    else:
        cols = [c for _, c in slice_colors(spec)]
        vals = spec.series[0].values
        res = ax.pie(vals, labels=spec.categories, colors=cols, startangle=90, counterclock=False, labeldistance=1.08,
                     autopct=(lambda p: f"{p:.1f}%") if spec.show_value_labels else None, pctdistance=0.72,
                     wedgeprops={"linewidth": 1, "edgecolor": "white"}, textprops={"fontsize": 10})
        if hasattr(res, "wedges"):      # matplotlib >= 3.11 returns a PieContainer
            wedges, groups = list(res.wedges), list(res.texts)
            labels, pcts = list(groups[0]), (list(groups[1]) if len(groups) > 1 else [])
        else:
            wedges, labels = res[0], res[1]
            pcts = list(res[2]) if len(res) > 2 else []
        value_texts += pcts
        cat_texts_src = list(labels)
        ax.axis("equal")
    ax.set_title(spec.title, fontsize=14, pad=12)
    legend = None
    if spec.show_legend:
        legend = ax.legend(loc="best", fontsize=9, framealpha=0.9)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    fig.tight_layout()
    canvas.draw()
    r = canvas.get_renderer()

    # ---- element boxes
    if spec.chart_type == "bar":
        for s, c in containers:
            for cat, v, patch in zip(spec.categories, s.values, c.patches):
                b = _bbox(patch, r, H)
                elements.append(ChartElement(id=f"bar:{s.name}:{cat}", kind="bar", series=s.name, category=cat, value=v, bbox=b,
                                             center=[(b[0] + b[2]) / 2, (b[1] + b[3]) / 2] if b else None))
    elif spec.chart_type == "line":
        for s in spec.series:
            pts = ax.transData.transform(np.column_stack([np.arange(n), s.values]))
            for cat, v, (px, py) in zip(spec.categories, s.values, pts):
                cy = H - py
                elements.append(ChartElement(id=f"pt:{s.name}:{cat}", kind="point", series=s.name, category=cat, value=v,
                                             bbox=[round(px - 5, 1), round(cy - 5, 1), round(px + 5, 1), round(cy + 5, 1)],
                                             center=[round(float(px), 1), round(float(cy), 1)]))
    else:
        for cat, v, w in zip(spec.categories, spec.series[0].values, wedges):
            b = _bbox(w, r, H)
            elements.append(ChartElement(id=f"slice:{cat}", kind="slice", series="share", category=cat, value=v, bbox=b))

    # ---- text boxes + visibility
    if spec.chart_type == "bar" and spec.orientation == "horizontal":
        cat_artists = ax.get_yticklabels()
    elif spec.chart_type in ("bar", "line"):
        cat_artists = ax.get_xticklabels()
    else:
        cat_artists = cat_texts_src
    cat_texts = [TextElement(role="slice_label" if spec.chart_type == "pie" else "category_tick", text=t.get_text(), bbox=_bbox(t, r, H))
                 for t in cat_artists]
    _mark_visibility(cat_texts, W, H)
    leg_texts = []
    if legend is not None:
        leg_texts = [TextElement(role="legend", text=t.get_text(), bbox=_bbox(t, r, H)) for t in legend.get_texts()]
        _mark_visibility(leg_texts, W, H)
    title = TextElement(role="title", text=spec.title, bbox=_bbox(ax.title, r, H))
    _mark_visibility([title], W, H)
    vtexts = [TextElement(role="value_label", text=t.get_text(), bbox=_bbox(t, r, H)) for t in value_texts]
    texts = [title] + cat_texts + leg_texts + vtexts
    plot_bbox = _bbox(ax.patch, r, H) if spec.chart_type != "pie" else None
    legend_bbox = _bbox(legend, r, H) if legend is not None else None
    occluded = [e.id for e in elements if legend_bbox and e.bbox and _overlap(e.bbox, legend_bbox, tol=0.0)]

    img = np.asarray(canvas.buffer_rgba())[..., :3].copy()
    fig.clear()
    img = degrade(img, spec)
    q = spec.quality
    ann = ChartAnnotations(
        chart_id=spec.chart_id, width=W, height=H, plot_bbox=plot_bbox, elements=elements, texts=texts,
        label_visible={t.text: t.visible for t in cat_texts}, legend_visible={t.text: t.visible for t in leg_texts},
        legend_bbox=legend_bbox, occluded_elements=occluded,
        quality_metrics={"domain": "chart", "chart_type": spec.chart_type, "orientation": spec.orientation, "grouped": spec.grouped,
                         "categories": n, "series": len(spec.series), "gridlines": spec.show_grid, "value_labels": spec.show_value_labels,
                         "label_rotation": spec.label_rotation, "noise_std": q.noise_std, "blur_sigma": q.blur_sigma,
                         "jpeg_quality": q.jpeg_quality, "downscale": q.downscale,
                         "hidden_category_labels": sum(not t.visible for t in cat_texts)},
    )
    return ChartRenderResult(img, ann)
