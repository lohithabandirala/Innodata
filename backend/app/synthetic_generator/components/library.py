"""PCB component library: footprints, body dimensions and visual identity.

Each component type is visually distinct:
  resistor      - black rectangular chip, light end-caps, 3-digit white code
  capacitor     - aluminium electrolytic can (silver circle on square base) with dark polarity stripe
  diode         - black rectangular body with a light grey cathode band at one end
  ic            - black SOIC package, gull-wing pins on two long sides, pin-1 dot
  connector     - pin header: dark housing with a row of square gold pins
  transistor    - small SOT-23 black body with 3 leads (2 on one side, 1 on the other)
  smd_inductor  - square grey shielded inductor with darker centre core
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass

from app.schemas.scene import ComponentSpec, PadSpec

PREFIX = {
    "resistor": "R", "capacitor": "C", "diode": "D", "ic": "U",
    "connector": "J", "transistor": "Q", "smd_inductor": "L",
}
POLARIZED = {"capacitor", "diode", "ic", "transistor"}
DISPLAY_NAME = {
    "resistor": "resistor", "capacitor": "electrolytic capacitor", "diode": "diode",
    "ic": "integrated circuit (IC)", "connector": "pin-header connector",
    "transistor": "transistor (SOT-23)", "smd_inductor": "SMD inductor",
}


def rot_pt(lx: float, ly: float, deg: float, cx: float = 0.0, cy: float = 0.0) -> tuple[float, float]:
    """Rotate a local point clockwise (image space, y down) by `deg` and translate."""
    t = math.radians(deg)
    return (cx + lx * math.cos(t) - ly * math.sin(t), cy + lx * math.sin(t) + ly * math.cos(t))


def rect_poly(cx: float, cy: float, w: float, h: float, deg: float) -> list[tuple[float, float]]:
    return [rot_pt(lx, ly, deg, cx, cy) for lx, ly in ((-w / 2, -h / 2), (w / 2, -h / 2), (w / 2, h / 2), (-w / 2, h / 2))]


@dataclass
class Footprint:
    body_w: float
    body_h: float
    pads_local: list[tuple[float, float, float, float, str]]  # lx, ly, w, h, shape
    pin_count: int


def make_footprint(ctype: str, rng: random.Random, scale: float = 1.0) -> Footprint:
    s = scale
    if ctype == "resistor":
        return Footprint(34 * s, 16 * s, [(-21 * s, 0, 12 * s, 18 * s, "rect"), (21 * s, 0, 12 * s, 18 * s, "rect")], 2)
    if ctype == "diode":
        return Footprint(38 * s, 19 * s, [(-23 * s, 0, 12 * s, 20 * s, "rect"), (23 * s, 0, 12 * s, 20 * s, "rect")], 2)
    if ctype == "capacitor":
        d = rng.choice([40, 46]) * s
        return Footprint(d, d, [(-d / 2 - 4 * s, 0, 14 * s, 16 * s, "rect"), (d / 2 + 4 * s, 0, 14 * s, 16 * s, "rect")], 2)
    if ctype == "smd_inductor":
        d = rng.choice([30, 34]) * s
        return Footprint(d, d, [(-d / 2 + 2 * s, 0, 10 * s, d * 0.8, "rect"), (d / 2 - 2 * s, 0, 10 * s, d * 0.8, "rect")], 2)
    if ctype == "transistor":
        return Footprint(24 * s, 14 * s, [(-9 * s, 14 * s, 8 * s, 10 * s, "rect"), (9 * s, 14 * s, 8 * s, 10 * s, "rect"),
                                         (0, -14 * s, 8 * s, 10 * s, "rect")], 3)
    if ctype == "ic":
        n_side = rng.choice([4, 7, 8])
        pitch = 12 * s
        body_w = n_side * pitch + 6 * s
        body_h = 44 * s
        pads = []
        for i in range(n_side):
            lx = -((n_side - 1) * pitch) / 2 + i * pitch
            pads.append((lx, body_h / 2 + 9 * s, 7 * s, 16 * s, "rect"))   # bottom row: pins 1..n left->right
        for i in range(n_side):
            lx = ((n_side - 1) * pitch) / 2 - i * pitch
            pads.append((lx, -body_h / 2 - 9 * s, 7 * s, 16 * s, "rect"))  # top row: n+1..2n right->left
        return Footprint(body_w, body_h, pads, 2 * n_side)
    if ctype == "connector":
        n = rng.choice([3, 4, 5, 6])
        pitch = 20 * s
        pads = [(-((n - 1) * pitch) / 2 + i * pitch, 0, 13 * s, 13 * s, "round" if i else "rect") for i in range(n)]
        return Footprint(n * pitch + 4 * s, 24 * s, pads, n)
    raise ValueError(ctype)


def pads_world(fp: Footprint, cx: float, cy: float, rot: float) -> list[PadSpec]:
    out = []
    for lx, ly, w, h, shape in fp.pads_local:
        px, py = rot_pt(lx, ly, rot, cx, cy)
        out.append(PadSpec(cx=px, cy=py, w=w, h=h, rotation=rot, shape=shape))  # type: ignore[arg-type]
    return out


def footprint_extent(fp: Footprint, rot: float) -> tuple[float, float]:
    """Axis-aligned half-extent of body + pads at a multiple-of-90 rotation."""
    xs, ys = [fp.body_w / 2], [fp.body_h / 2]
    for lx, ly, w, h, _ in fp.pads_local:
        xs.append(abs(lx) + w / 2)
        ys.append(abs(ly) + h / 2)
    hx, hy = max(xs), max(ys)
    if round(rot) % 180 == 90:
        hx, hy = hy, hx
    return hx, hy


def resistor_code(rng: random.Random) -> str:
    return f"{rng.randint(1, 9)}{rng.randint(0, 9)}{rng.randint(0, 5)}"


def polarity_local(c: ComponentSpec) -> tuple[float, float] | None:
    """Local (rotation-0) offset of the polarity / pin-1 marker on the BODY."""
    if c.type == "diode":
        return (c.w / 2 - c.w * 0.14, 0.0)            # cathode band at +x end
    if c.type == "capacitor":
        return (-c.w * 0.32, 0.0)                     # negative stripe at -x side
    if c.type == "ic":
        return (-c.w / 2 + 8, c.h / 2 - 8)            # pin-1 dot near bottom-left (pin 1 = bottom row, left)
    if c.type == "transistor":
        return (0.0, -c.h / 2)                        # single-lead side
    return None


def silk_polarity_local(c: ComponentSpec) -> tuple[float, float] | None:
    """Local offset (relative to footprint centre, expected rotation) of the silkscreen polarity mark."""
    ft = c.footprint_type
    w = c.fp_w or c.w
    h = c.fp_h or c.h
    if ft == "diode":
        return (19 + 16, 0.0)                      # cathode bar beyond the cathode pad
    if ft == "capacitor":
        return (w / 2 + 6, -h / 2 - 10)        # '+' sign above the positive pad (stripe is negative)
    if ft == "ic":
        return (-w / 2 - 4, h / 2 + 24)        # pin-1 dot beside pin 1
    return None
