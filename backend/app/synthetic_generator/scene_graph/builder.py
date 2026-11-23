"""Procedural PCB layout construction (deterministic given a seed)."""
from __future__ import annotations

import math
import random
from dataclasses import dataclass

from app.core.config import GENERATOR_VERSION
from app.schemas.scene import (
    BackgroundSpec, BoardSpec, CameraSpec, ComponentSpec, LightingSpec, OccluderSpec,
    QualitySpec, SceneSpec, TestPadSpec,
)
from app.synthetic_generator.components.library import (
    POLARIZED, PREFIX, footprint_extent, make_footprint, pads_world, resistor_code,
)

BOARD_COLORS = {
    "green": (24, 96, 52), "blue": (22, 56, 124), "black": (30, 30, 34),
    "red": (128, 26, 32), "purple": (74, 34, 96), "white": (214, 214, 206),
}
DENSITY_COUNTS = {"low": (8, 12), "medium": (14, 20), "high": (22, 30)}
TYPE_WEIGHTS = [("resistor", 0.30), ("capacitor", 0.15), ("diode", 0.15), ("transistor", 0.14), ("smd_inductor", 0.12)]


@dataclass
class Rect:
    x1: float
    y1: float
    x2: float
    y2: float

    def overlaps(self, o: "Rect", margin: float = 0.0) -> bool:
        return not (self.x2 + margin <= o.x1 or o.x2 + margin <= self.x1 or self.y2 + margin <= o.y1 or o.y2 + margin <= self.y1)

    def contains_rect(self, o: "Rect") -> bool:
        return o.x1 >= self.x1 and o.y1 >= self.y1 and o.x2 <= self.x2 and o.y2 <= self.y2


def label_extent(designator: str, size: float) -> tuple[float, float]:
    return (len(designator) * size * 0.62 + 2, size + 2)


def component_rects(c: ComponentSpec) -> list[Rect]:
    """Axis-aligned rects occupied by a component's body, pads and label (board plane)."""
    rects: list[Rect] = []
    pts = []
    for p in c.pads:
        r = max(p.w, p.h) / 2
        pts.append((p.cx - r, p.cy - r))
        pts.append((p.cx + r, p.cy + r))
    if c.present:
        r = max(c.w, c.h) / 2 * 1.05
        pts.append((c.x - r, c.y - r))
        pts.append((c.x + r, c.y + r))
    if pts:
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        rects.append(Rect(min(xs), min(ys), max(xs), max(ys)))
    if c.designator and c.label_x is not None:
        lw, lh = label_extent(c.designator, c.label_size)
        rects.append(Rect(c.label_x - lw / 2, c.label_y - lh / 2, c.label_x + lw / 2, c.label_y + lh / 2))
    return rects


def occupied_rects(scene: SceneSpec) -> list[Rect]:
    out: list[Rect] = []
    for c in scene.components:
        out.extend(component_rects(c))
    for t in scene.test_pads:
        out.append(Rect(t.cx - t.r - 10, t.cy - t.r - 4, t.cx + t.r + 10, t.cy + t.r + 18))
    b = scene.board
    if b.mounting_holes:
        for hx, hy in mounting_hole_centres(b):
            out.append(Rect(hx - 20, hy - 20, hx + 20, hy + 20))
    return out


def mounting_hole_centres(b: BoardSpec) -> list[tuple[float, float]]:
    m = 22
    return [(b.x0 + m, b.y0 + m), (b.x0 + b.width - m, b.y0 + m), (b.x0 + m, b.y0 + b.height - m), (b.x0 + b.width - m, b.y0 + b.height - m)]


def board_inner(b: BoardSpec, margin: float = 36) -> Rect:
    return Rect(b.x0 + margin, b.y0 + margin, b.x0 + b.width - margin, b.y0 + b.height - margin)


def find_free_spot(scene: SceneSpec, rng: random.Random, half_w: float, half_h: float, margin: float = 14,
                   avoid: list[Rect] | None = None, tries: int = 400) -> tuple[float, float] | None:
    inner = board_inner(scene.board)
    occ = occupied_rects(scene) + (avoid or [])
    for _ in range(tries):
        x = rng.uniform(inner.x1 + half_w, inner.x2 - half_w)
        y = rng.uniform(inner.y1 + half_h, inner.y2 - half_h)
        r = Rect(x - half_w, y - half_h, x + half_w, y + half_h)
        if not any(r.overlaps(o, margin) for o in occ):
            return x, y
    return None


def _place_component(scene: SceneSpec, rng: random.Random, ctype: str, counter: dict[str, int], scale: float) -> ComponentSpec | None:
    fp = make_footprint(ctype, rng, scale)
    rot = float(rng.choice([0, 90, 180, 270]))
    hx, hy = footprint_extent(fp, rot)
    label_size = 15.0
    counter_next = counter.get(ctype, 0) + 1
    designator = f"{PREFIX[ctype]}{counter_next}"
    lw, lh = label_extent(designator, label_size)
    inner = board_inner(scene.board)
    occ = occupied_rects(scene)
    for _ in range(500):
        if ctype == "connector":
            # connectors prefer board edges
            edge = rng.choice(["top", "bottom", "left", "right"])
            if edge in ("top", "bottom"):
                rot = 0.0
            else:
                rot = 90.0
            hx, hy = footprint_extent(fp, rot)
            if edge == "top":
                x, y = rng.uniform(inner.x1 + hx, inner.x2 - hx), inner.y1 + hy + 4
            elif edge == "bottom":
                x, y = rng.uniform(inner.x1 + hx, inner.x2 - hx), inner.y2 - hy - 4
            elif edge == "left":
                x, y = inner.x1 + hx + 4, rng.uniform(inner.y1 + hy, inner.y2 - hy)
            else:
                x, y = inner.x2 - hx - 4, rng.uniform(inner.y1 + hy, inner.y2 - hy)
        else:
            if inner.x2 - inner.x1 <= 2 * hx or inner.y2 - inner.y1 <= 2 * hy + 2 * lh:
                return None
            x = rng.uniform(inner.x1 + hx, inner.x2 - hx)
            y = rng.uniform(inner.y1 + hy + lh + 6, inner.y2 - hy - lh - 6)
        body = Rect(x - hx, y - hy, x + hx, y + hy)
        if not inner.contains_rect(Rect(body.x1, body.y1 - 1, body.x2, body.y2 + 1)):
            continue
        # label above or below, whichever is free
        for side in rng.sample([-1, 1], 2):
            ly = y + side * (hy + lh / 2 + 5)
            lx = x
            lab = Rect(lx - lw / 2, ly - lh / 2, lx + lw / 2, ly + lh / 2)
            if not inner.contains_rect(lab):
                continue
            if any(body.overlaps(o, 16) or lab.overlaps(o, 10) for o in occ):
                continue
            counter[ctype] = counter_next
            c = ComponentSpec(
                id=f"c{len(scene.components):03d}", designator=designator, type=ctype, footprint_type=ctype,
                footprint_x=x, footprint_y=y, x=x, y=y, w=fp.body_w, h=fp.body_h, fp_w=fp.body_w, fp_h=fp.body_h,
                expected_rotation=rot, actual_rotation=rot, polarized=ctype in POLARIZED, present=True,
                on_footprint=True, pin_count=fp.pin_count, pads=pads_world(fp, x, y, rot), label_x=lx, label_y=ly,
                label_size=label_size, color_variant=rng.randint(0, 2),
                marking=resistor_code(rng) if ctype == "resistor" else (f"{rng.randint(10, 99)}" if ctype == "smd_inductor" else ""),
            )
            return c
    return None


def _traces(scene: SceneSpec, rng: random.Random) -> list[list[tuple[float, float]]]:
    traces = []
    comps = [c for c in scene.components if c.pads]
    for c in comps:
        if rng.random() > 0.55:
            continue
        others = sorted((o for o in comps if o.id != c.id), key=lambda o: (o.x - c.x) ** 2 + (o.y - c.y) ** 2)
        if not others:
            continue
        o = others[rng.randint(0, min(2, len(others) - 1))]
        a = rng.choice(c.pads)
        b = rng.choice(o.pads)
        if rng.random() < 0.5:
            mid = (b.cx, a.cy)
        else:
            mid = (a.cx, b.cy)
        traces.append([(a.cx, a.cy), mid, (b.cx, b.cy)])
    return traces


def build_layout(seed: int, board_id: str, design_id: str, density: str, width: int = 1024, height: int = 1024,
                 allow_dark_board: bool = False) -> SceneSpec:
    rng = random.Random(seed)
    palette = ["green", "green", "blue", "red", "purple"] + (["black", "white"] if allow_dark_board else [])
    color_name = rng.choice(palette)
    bw = rng.uniform(0.80, 0.92) * width
    bh = rng.uniform(0.70, 0.90) * height
    board = BoardSpec(
        x0=(width - bw) / 2, y0=(height - bh) / 2, width=bw, height=bh, color_name=color_name,
        color_rgb=BOARD_COLORS[color_name], silk_rgb=(30, 30, 30) if color_name == "white" else (236, 236, 228),
        copper_finish=rng.choice(["hasl", "enig"]), corner_radius=rng.uniform(6, 22),
    )
    scene = SceneSpec(board_id=board_id, design_id=design_id, generator_version=GENERATOR_VERSION, seed=seed,
                      canvas_width=width, canvas_height=height, board=board, components=[], density=density)  # type: ignore[arg-type]
    scale = width / 1024.0
    lo, hi = DENSITY_COUNTS[density]
    target = rng.randint(lo, hi)
    plan = ["ic"] * rng.randint(1, 2 if density == "low" else 3) + ["connector"] * rng.randint(1, 2)
    names, weights = zip(*TYPE_WEIGHTS)
    while len(plan) < target:
        plan.append(rng.choices(names, weights=weights)[0])
    counter: dict[str, int] = {}
    for ctype in plan:
        c = _place_component(scene, rng, ctype, counter, scale)
        if c is not None:
            scene.components.append(c)
    # test pads
    for i in range(rng.randint(2, 4)):
        spot = find_free_spot(scene, rng, 18, 18)
        if spot:
            scene.test_pads.append(TestPadSpec(id=f"tp{i}", cx=spot[0], cy=spot[1], r=8 * scale))
    scene.traces = _traces(scene, rng)
    return scene


# ------------------------------------------------------------------ appearance sampling
def sample_appearance(scene: SceneSpec, rng: random.Random, level: float) -> None:
    """Sample lighting / camera / image-quality parameters. `level` in [0,1] = perturbation strength."""
    W, H = scene.canvas_width, scene.canvas_height
    scene.lighting = LightingSpec(
        intensity=rng.uniform(1.0 - 0.25 * level, 1.05),
        direction_deg=rng.uniform(0, 360),
        gradient=rng.uniform(0.05, 0.10 + 0.25 * level),
        glare_strength=rng.uniform(0, 0.55 * level) if rng.random() < 0.3 + 0.5 * level else 0.0,
        glare_x=rng.uniform(0.2, 0.8), glare_y=rng.uniform(0.2, 0.8), glare_radius=rng.uniform(0.10, 0.22),
        shadow_length=rng.uniform(2, 6), color_temp=rng.uniform(-0.4, 0.4),
    )
    pj = 0.035 * level
    scene.camera = CameraSpec(
        rotation_deg=rng.uniform(-6 * level, 6 * level), scale=rng.uniform(0.97 - 0.05 * level, 1.0),
        tx=rng.uniform(-12, 12) * level, ty=rng.uniform(-12, 12) * level, perspective=pj,
        corner_jitter=[(rng.uniform(-pj, pj) * W, rng.uniform(-pj, pj) * H) for _ in range(4)],
    )
    scene.quality = QualitySpec(
        blur_sigma=rng.uniform(0, 1.6 * level) if rng.random() < 0.6 else 0.0,
        noise_std=rng.uniform(0, 9 * level),
        downscale=1.0 if rng.random() > 0.35 * level else rng.uniform(0.55, 0.85),
        jpeg_quality=None,
    )
    scene.background = BackgroundSpec(**rng.choice([
        {"kind": "mat", "rgb": (38, 62, 74)}, {"kind": "bench", "rgb": (150, 120, 88)},
        {"kind": "dark", "rgb": (22, 22, 26)}, {"kind": "light", "rgb": (200, 200, 196)},
    ]))
    scene.occluders = []
    if rng.random() < 0.6 * level:
        scene.occluders.append(sample_occluder(rng, W, H))


def sample_occluder(rng: random.Random, W: int, H: int) -> OccluderSpec:
    kind = rng.choice(["cable", "tool", "sticker"])
    if kind == "cable":
        # a thick curved band entering from an edge
        edge_y = rng.uniform(0.15, 0.85) * H
        pts_top, pts_bot = [], []
        thick = rng.uniform(16, 26)
        length = rng.uniform(0.18, 0.32) * W
        from_left = rng.random() < 0.5
        steps = 12
        for i in range(steps + 1):
            t = i / steps
            x = t * length if from_left else W - t * length
            y = edge_y + math.sin(t * math.pi * 1.2) * 30
            pts_top.append((x, y - thick / 2))
            pts_bot.append((x, y + thick / 2))
        poly = pts_top + pts_bot[::-1]
        color = rng.choice([(20, 20, 20), (180, 40, 40), (230, 230, 230)])
    elif kind == "tool":
        cx, cy = rng.uniform(0.1, 0.9) * W, rng.choice([0.04, 0.96]) * H
        ang = rng.uniform(0, math.pi)
        L, T = rng.uniform(140, 220), rng.uniform(14, 20)
        dx, dy = math.cos(ang), math.sin(ang)
        nx, ny = -dy, dx
        poly = [(cx - dx * L / 2 + nx * T, cy - dy * L / 2 + ny * T), (cx + dx * L / 2 + nx * T * 0.4, cy + dy * L / 2 + ny * T * 0.4),
                (cx + dx * L / 2 - nx * T * 0.4, cy + dy * L / 2 - ny * T * 0.4), (cx - dx * L / 2 - nx * T, cy - dy * L / 2 - ny * T)]
        color = (150, 150, 158)
    else:
        cx, cy = rng.uniform(0.15, 0.85) * W, rng.uniform(0.15, 0.85) * H
        s = rng.uniform(30, 46)
        poly = [(cx - s, cy - s * 0.6), (cx + s, cy - s * 0.6), (cx + s, cy + s * 0.6), (cx - s, cy + s * 0.6)]
        color = (235, 215, 70)
    return OccluderSpec(kind=kind, polygon=poly, color_rgb=color)  # type: ignore[arg-type]
