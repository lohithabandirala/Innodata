"""Controlled defect injection.

Each injector checks feasibility, mutates the scene so the defect is *physically rendered*,
and records a DefectSpec with a geometric severity criterion. Conflicting configurations
(e.g. two assembly defects on one part, a solder bridge on a missing IC) are prevented.
Observability is verified later from the rendered pixels (see renderers.pil_renderer).
"""
from __future__ import annotations

import math
import random
from typing import Callable

from app.schemas.scene import ASSEMBLY_DEFECTS, PHYSICAL_DEFECTS, ComponentSpec, DefectSpec, SceneSpec
from app.synthetic_generator.components.library import make_footprint, rot_pt
from app.synthetic_generator.scene_graph.builder import Rect, board_inner, find_free_spot


class InjectionContext:
    def __init__(self, scene: SceneSpec, rng: random.Random):
        self.scene = scene
        self.rng = rng
        self.used_components: set[str] = set()     # components already carrying a defect
        self.defect_rects: list[Rect] = []         # board-plane regions already holding a defect

    def free_components(self, types: tuple[str, ...] | None = None, present: bool = True) -> list[ComponentSpec]:
        out = []
        for c in self.scene.components:
            if c.id in self.used_components or not c.on_footprint or c.designator is None:
                continue
            if present and not c.present:
                continue
            if types and c.type not in types:
                continue
            out.append(c)
        return out

    def comp_rect(self, c: ComponentSpec, pad: float = 10) -> Rect:
        xs = [p.cx for p in c.pads] + [c.x]
        ys = [p.cy for p in c.pads] + [c.y]
        r = max(c.w, c.h) / 2 + pad
        return Rect(min(xs) - r, min(ys) - r, max(xs) + r, max(ys) + r)

    def region_free(self, r: Rect) -> bool:
        return not any(r.overlaps(o, 12) for o in self.defect_rects)

    def add(self, category: str, affected: list[str], geometry: dict, severity: str, metric: dict, desc: str,
            rect: Rect) -> DefectSpec:
        d = DefectSpec(
            id=f"d{len(self.scene.defects):02d}", category=category,
            group="physical" if category in PHYSICAL_DEFECTS else "assembly",
            affected_component_ids=affected, geometry=geometry, severity=severity, severity_metric=metric, description=desc,
        )
        self.scene.defects.append(d)
        self.used_components.update(affected)
        self.defect_rects.append(rect)
        return d


def _sev(value: float, t1: float, t2: float) -> str:
    return "minor" if value < t1 else ("moderate" if value < t2 else "severe")


# ------------------------------------------------------------------ assembly defects
def inj_missing(ctx: InjectionContext, forced: ComponentSpec | None = None) -> DefectSpec | None:
    cands = [forced] if forced else ctx.free_components(("resistor", "capacitor", "diode", "transistor", "smd_inductor"))
    cands = [c for c in cands if ctx.region_free(ctx.comp_rect(c))]
    if not cands:
        return None
    c = ctx.rng.choice(cands)
    c.present = False
    for p in c.pads:
        p.solder = "paste"
    return ctx.add("missing_component", [c.id], {"footprint": [c.footprint_x, c.footprint_y]}, "severe",
                   {"missing_bodies": 1}, f"{c.designator} footprint is empty (bare pads with unreflowed paste)", ctx.comp_rect(c))


def inj_extra(ctx: InjectionContext, ctype: str | None = None) -> DefectSpec | None:
    rng = ctx.rng
    ctype = ctype or rng.choice(["resistor", "capacitor", "diode", "smd_inductor"])
    fp = make_footprint(ctype, rng, ctx.scene.canvas_width / 1024)
    rot = float(rng.choice([0, 90]))
    half = max(fp.body_w, fp.body_h) / 2 + 6
    spot = find_free_spot(ctx.scene, rng, half, half, margin=18, avoid=ctx.defect_rects)
    if not spot:
        return None
    x, y = spot
    c = ComponentSpec(id=f"c{len(ctx.scene.components):03d}", designator=None, type=ctype, footprint_type=None,  # type: ignore[arg-type]
                      x=x, y=y, w=fp.body_w, h=fp.body_h, expected_rotation=rot, actual_rotation=rot,
                      polarized=ctype in ("capacitor", "diode"), present=True, on_footprint=False, pin_count=fp.pin_count,
                      pads=[], color_variant=rng.randint(0, 2), marking="472" if ctype == "resistor" else "")
    ctx.scene.components.append(c)
    return ctx.add("extra_component", [c.id], {"body": [x, y]}, "moderate", {"extra_bodies": 1},
                   f"unexpected {ctype} body lying on bare board (no footprint)", Rect(x - half, y - half, x + half, y + half))


def inj_misplaced(ctx: InjectionContext) -> DefectSpec | None:
    rng = ctx.rng
    cands = [c for c in ctx.free_components(("resistor", "capacitor", "diode", "smd_inductor"))
             if ctx.region_free(ctx.comp_rect(c))]
    rng.shuffle(cands)
    for c in cands:
        half = max(c.w, c.h) / 2 + 6
        spot = find_free_spot(ctx.scene, rng, half, half, margin=18, avoid=ctx.defect_rects)
        if not spot:
            continue
        dist = math.hypot(spot[0] - c.x, spot[1] - c.y)
        if dist < 120:
            continue
        old = ctx.comp_rect(c)
        c.x, c.y = spot
        c.on_footprint = False
        c.actual_rotation = (c.expected_rotation + rng.choice([0, 90, 25, -30])) % 360
        for p in c.pads:
            p.solder = "paste"
        r = Rect(spot[0] - half, spot[1] - half, spot[0] + half, spot[1] + half)
        d = ctx.add("misplaced_component", [c.id], {"moved_to": list(spot), "footprint": [c.footprint_x, c.footprint_y]},
                    "severe", {"displacement_px": round(dist, 1)}, f"{c.designator} body lies {dist:.0f}px away from its footprint", r)
        ctx.defect_rects.append(old)
        return d
    return None


def inj_misaligned(ctx: InjectionContext) -> DefectSpec | None:
    rng = ctx.rng
    cands = [c for c in ctx.free_components(("resistor", "capacitor", "diode", "smd_inductor", "ic"))
             if ctx.region_free(ctx.comp_rect(c))]
    if not cands:
        return None
    c = rng.choice(cands)
    span = max(c.w, c.h)
    ratio = rng.uniform(0.22, 0.42)
    ang = rng.uniform(0, 2 * math.pi)
    dx, dy = math.cos(ang) * span * ratio, math.sin(ang) * span * ratio
    drot = rng.choice([-1, 1]) * rng.uniform(8, 18)
    c.x += dx
    c.y += dy
    c.actual_rotation = (c.expected_rotation + drot) % 360
    metric = {"offset_ratio": round(ratio, 3), "rotation_error_deg": round(abs(drot), 1)}
    sev = _sev(ratio + abs(drot) / 60, 0.38, 0.55)
    return ctx.add("misaligned_component", [c.id], {"offset": [dx, dy], "rotation_error": drot}, sev, metric,
                   f"{c.designator} shifted {ratio * 100:.0f}% of its length and skewed {abs(drot):.0f} deg off its pads", ctx.comp_rect(c))


def inj_reversed(ctx: InjectionContext, forced: ComponentSpec | None = None) -> DefectSpec | None:
    cands = [forced] if forced else [c for c in ctx.free_components(("diode", "capacitor")) if ctx.region_free(ctx.comp_rect(c))]
    if not cands:
        return None
    c = ctx.rng.choice(cands)
    c.actual_rotation = (c.expected_rotation + 180) % 360
    return ctx.add("reversed_polarity", [c.id], {"component_type": c.type}, "severe", {"rotation_error_deg": 180},
                   f"{c.designator} polarity marker is opposite to the silkscreen polarity mark", ctx.comp_rect(c))


def inj_ic_orientation(ctx: InjectionContext) -> DefectSpec | None:
    cands = [c for c in ctx.free_components(("ic",)) if ctx.region_free(ctx.comp_rect(c))]
    if not cands:
        return None
    c = ctx.rng.choice(cands)
    c.actual_rotation = (c.expected_rotation + 180) % 360
    return ctx.add("incorrect_ic_orientation", [c.id], {}, "severe", {"rotation_error_deg": 180},
                   f"{c.designator} pin-1 dot is on the opposite corner to the silkscreen pin-1 mark", ctx.comp_rect(c))


def inj_rotated(ctx: InjectionContext) -> DefectSpec | None:
    cands = [c for c in ctx.free_components(("resistor", "diode")) if ctx.region_free(ctx.comp_rect(c))]
    if not cands:
        return None
    c = ctx.rng.choice(cands)
    c.actual_rotation = (c.expected_rotation + 90) % 360
    return ctx.add("rotated_component", [c.id], {}, "severe", {"rotation_error_deg": 90},
                   f"{c.designator} body is rotated 90 deg across its pads", ctx.comp_rect(c))


def inj_wrong(ctx: InjectionContext) -> DefectSpec | None:
    cands = [c for c in ctx.free_components(("resistor", "diode")) if ctx.region_free(ctx.comp_rect(c))]
    if not cands:
        return None
    c = ctx.rng.choice(cands)
    new_type = "diode" if c.type == "resistor" else "resistor"
    fp = make_footprint(new_type, ctx.rng, ctx.scene.canvas_width / 1024)
    c.type = new_type  # type: ignore[assignment]
    c.w, c.h = fp.body_w, fp.body_h
    c.polarized = new_type == "diode"
    c.marking = "103" if new_type == "resistor" else ""
    return ctx.add("wrong_component", [c.id], {"expected_type": c.footprint_type, "actual_type": new_type}, "severe",
                   {"type_mismatch": 1}, f"{c.designator} footprint (expects {c.footprint_type}) carries a {new_type}", ctx.comp_rect(c))


# ------------------------------------------------------------------ physical defects
def inj_scratch(ctx: InjectionContext) -> DefectSpec | None:
    rng = ctx.rng
    inner = board_inner(ctx.scene.board, 50)
    for _ in range(60):
        L = rng.uniform(60, 200)
        x = rng.uniform(inner.x1, inner.x2)
        y = rng.uniform(inner.y1, inner.y2)
        a = rng.uniform(0, math.pi)
        pts = []
        for i in range(7):
            t = i / 6
            jitter = rng.uniform(-3, 3)
            pts.append((x + math.cos(a) * L * t - math.sin(a) * jitter, y + math.sin(a) * L * t + math.cos(a) * jitter))
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        r = Rect(min(xs) - 6, min(ys) - 6, max(xs) + 6, max(ys) + 6)
        if r.x2 > inner.x2 or r.y2 > inner.y2 or not ctx.region_free(r):
            continue
        return ctx.add("scratch", [], {"points": pts, "width": rng.uniform(2.2, 3.5)}, _sev(L, 90, 150), {"length_px": round(L, 1)},
                       f"solder-mask scratch, {L:.0f}px long", r)
    return None


def inj_damaged_pad(ctx: InjectionContext) -> DefectSpec | None:
    rng = ctx.rng
    cands = [c for c in ctx.free_components(("resistor", "capacitor", "diode", "smd_inductor")) if ctx.region_free(ctx.comp_rect(c))]
    if not cands:
        return None
    c = rng.choice(cands)
    i = rng.randrange(len(c.pads))
    c.pads[i].damaged = True
    frac = rng.uniform(0.3, 0.6)
    p = c.pads[i]
    r = Rect(p.cx - p.w, p.cy - p.h, p.cx + p.w, p.cy + p.h)
    return ctx.add("damaged_pad", [c.id], {"pad_index": i, "damage_fraction": frac, "seed": rng.randint(0, 10_000)},
                   _sev(frac, 0.38, 0.5), {"damaged_area_fraction": round(frac, 3)}, f"pad {i + 1} of {c.designator} is lifted/burnt", r)


def inj_solder_bridge(ctx: InjectionContext) -> DefectSpec | None:
    rng = ctx.rng
    cands = [c for c in ctx.free_components(("ic",)) if ctx.region_free(ctx.comp_rect(c))]
    if not cands:
        return None
    c = rng.choice(cands)
    n_side = c.pin_count // 2
    span = rng.choice([2, 2, 3])
    row = rng.choice([0, 1])
    start = rng.randint(0, n_side - span)
    idx = [row * n_side + start + k for k in range(span)]
    pads = [c.pads[k] for k in idx]
    xs = [p.cx for p in pads]
    ys = [p.cy for p in pads]
    r = Rect(min(xs) - 10, min(ys) - 10, max(xs) + 10, max(ys) + 10)
    return ctx.add("solder_bridge", [c.id], {"pad_indices": idx}, "moderate" if span == 2 else "severe", {"bridged_pins": span},
                   f"solder bridge shorting {span} adjacent pins of {c.designator}", r)


def inj_solder_contamination(ctx: InjectionContext) -> DefectSpec | None:
    rng = ctx.rng
    spot = find_free_spot(ctx.scene, rng, 26, 26, margin=6, avoid=ctx.defect_rects)
    if not spot:
        return None
    n = rng.randint(3, 7)
    balls = [(spot[0] + rng.uniform(-20, 20), spot[1] + rng.uniform(-20, 20), rng.uniform(3.2, 5.0)) for _ in range(n)]
    r = Rect(spot[0] - 26, spot[1] - 26, spot[0] + 26, spot[1] + 26)
    return ctx.add("solder_contamination", [], {"balls": balls}, _sev(n, 4, 6), {"ball_count": n},
                   f"{n} stray solder balls on the board surface", r)


def inj_surface_contamination(ctx: InjectionContext) -> DefectSpec | None:
    rng = ctx.rng
    rad = rng.uniform(22, 48)
    spot = find_free_spot(ctx.scene, rng, rad, rad, margin=-rad * 0.5, avoid=ctx.defect_rects)
    if not spot:
        return None
    pts = []
    for i in range(14):
        a = 2 * math.pi * i / 14
        rr = rad * rng.uniform(0.65, 1.0)
        pts.append((spot[0] + math.cos(a) * rr, spot[1] + math.sin(a) * rr))
    r = Rect(spot[0] - rad, spot[1] - rad, spot[0] + rad, spot[1] + rad)
    return ctx.add("surface_contamination", [], {"polygon": pts, "tone": rng.choice(["flux", "grime"])}, _sev(rad, 30, 42),
                   {"radius_px": round(rad, 1)}, "flux/grime residue stain on the solder mask", r)


def inj_missing_solder(ctx: InjectionContext) -> DefectSpec | None:
    rng = ctx.rng
    cands = [c for c in ctx.free_components(("resistor", "capacitor", "diode", "smd_inductor")) if ctx.region_free(ctx.comp_rect(c))]
    if not cands:
        return None
    c = rng.choice(cands)
    allp = rng.random() < 0.5
    idx = list(range(len(c.pads))) if allp else [rng.randrange(len(c.pads))]
    for i in idx:
        c.pads[i].solder = "bare"
    return ctx.add("missing_solder", [c.id], {"pad_indices": idx}, "severe" if allp else "moderate",
                   {"unsoldered_pad_fraction": round(len(idx) / len(c.pads), 2)}, f"{len(idx)} pad(s) of {c.designator} have no solder joint",
                   ctx.comp_rect(c))


def inj_damaged_surface(ctx: InjectionContext) -> DefectSpec | None:
    rng = ctx.rng
    cands = [c for c in ctx.free_components(("ic", "smd_inductor")) if ctx.region_free(ctx.comp_rect(c))]
    if not cands:
        return None
    c = rng.choice(cands)
    # chipped corner polygon in local coords
    sx, sy = rng.choice([-1, 1]), rng.choice([-1, 1])
    fx, fy = rng.uniform(0.30, 0.5), rng.uniform(0.40, 0.65)
    local = [(sx * c.w / 2, sy * c.h / 2), (sx * c.w / 2 - sx * c.w * fx, sy * c.h / 2),
             (sx * c.w / 2 - sx * c.w * fx * 0.6, sy * c.h / 2 - sy * c.h * fy * 0.5),
             (sx * c.w / 2, sy * c.h / 2 - sy * c.h * fy)]
    c.surface_damage = local
    frac = 0.5 * fx * fy * 1.3
    return ctx.add("damaged_component_surface", [c.id], {"local_polygon": local}, _sev(frac, 0.12, 0.2),
                   {"damaged_area_fraction": round(frac, 3)}, f"chipped/cracked package corner on {c.designator}", ctx.comp_rect(c))


INJECTORS: dict[str, Callable[[InjectionContext], DefectSpec | None]] = {
    "missing_component": inj_missing, "extra_component": inj_extra, "misplaced_component": inj_misplaced,
    "misaligned_component": inj_misaligned, "reversed_polarity": inj_reversed,
    "incorrect_ic_orientation": inj_ic_orientation, "rotated_component": inj_rotated, "wrong_component": inj_wrong,
    "scratch": inj_scratch, "damaged_pad": inj_damaged_pad, "solder_bridge": inj_solder_bridge,
    "solder_contamination": inj_solder_contamination, "surface_contamination": inj_surface_contamination,
    "missing_solder": inj_missing_solder, "damaged_component_surface": inj_damaged_surface,
}
assert set(INJECTORS) == set(PHYSICAL_DEFECTS + ASSEMBLY_DEFECTS)


def inject_defects(scene: SceneSpec, rng: random.Random, n_defects: int, allowed: list[str]) -> list[DefectSpec]:
    ctx = InjectionContext(scene, rng)
    allowed = [a for a in allowed if a in INJECTORS]
    out: list[DefectSpec] = []
    attempts = 0
    while len(out) < n_defects and attempts < n_defects * 8 and allowed:
        attempts += 1
        cat = rng.choice(allowed)
        d = INJECTORS[cat](ctx)
        if d is not None:
            out.append(d)
    return out


def make_context(scene: SceneSpec, rng: random.Random) -> InjectionContext:
    ctx = InjectionContext(scene, rng)
    for d in scene.defects:
        ctx.used_components.update(d.affected_component_ids)
    return ctx


__all__ = ["inject_defects", "INJECTORS", "InjectionContext", "make_context", "inj_missing", "inj_extra",
           "inj_reversed", "inj_solder_bridge", "inj_misaligned", "rot_pt"]
