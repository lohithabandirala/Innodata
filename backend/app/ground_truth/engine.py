"""Independent ground-truth engine.

Answers are derived ONLY from the scene specification and the rendered (warped, occlusion-aware)
annotations. No model is ever consulted. Every function either returns a unique answer or raises
`Ambiguous`, which the question generator treats as a rejection.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from app.schemas.scene import ComponentAnnotation, DefectAnnotation, RenderAnnotations, SceneSpec

QUADRANTS = ("upper_left", "upper_right", "lower_left", "lower_right")
HALVES = ("upper", "lower", "left", "right")
ASSEMBLY_ORIENTATION_DEFECTS = {"reversed_polarity", "incorrect_ic_orientation", "rotated_component"}


class Ambiguous(Exception):
    """The requested fact cannot be derived uniquely from visible evidence."""


@dataclass
class GTConfig:
    min_visible_fraction: float = 0.70
    region_margin_frac: float = 0.045     # centroids this close (fraction of board size) to a split line are ambiguous
    min_label_height_px: float = 8.0
    spatial_margin_px: float = 24.0
    nearest_ratio: float = 0.80           # nearest must be < ratio * second nearest
    diagonal_reject_deg: float = 20.0


class GroundTruth:
    def __init__(self, scene: SceneSpec, ann: RenderAnnotations, cfg: GTConfig | None = None):
        self.scene = scene
        self.ann = ann
        self.cfg = cfg or GTConfig()
        xs = [p[0] for p in ann.board_polygon]
        ys = [p[1] for p in ann.board_polygon]
        self.cx = sum(xs) / 4
        self.cy = sum(ys) / 4
        self.bw = max(xs) - min(xs)
        self.bh = max(ys) - min(ys)
        self.comp = {c.id: c for c in ann.components}
        self.defect = {d.id: d for d in ann.defects}

    # ---------------------------------------------------------------- visibility
    def is_visible(self, c: ComponentAnnotation) -> bool:
        return c.present and c.visible_fraction >= self.cfg.min_visible_fraction and c.centroid is not None

    def is_partially_visible(self, c: ComponentAnnotation) -> bool:
        return c.present and 0.0 < c.visible_fraction < self.cfg.min_visible_fraction

    def label_readable(self, c: ComponentAnnotation) -> bool:
        return (c.designator is not None and c.label_visible_fraction >= 0.95
                and c.label_height_px >= self.cfg.min_label_height_px)

    def by_designator(self, des: str) -> ComponentAnnotation:
        for c in self.ann.components:
            if c.designator == des:
                return c
        raise KeyError(des)

    def observable_defects(self, category: str | None = None) -> list[DefectAnnotation]:
        return [d for d in self.ann.defects if d.observable and (category is None or d.category == category)]

    def hidden_defects(self, category: str | None = None) -> list[DefectAnnotation]:
        return [d for d in self.ann.defects if not d.observable and (category is None or d.category == category)]

    # ---------------------------------------------------------------- regions
    def _margin(self, axis: str) -> float:
        return self.cfg.region_margin_frac * (self.bw if axis == "x" else self.bh)

    def region_of(self, pt: tuple[float, float], kind: str = "quadrant") -> str:
        x, y = pt
        dx, dy = x - self.cx, y - self.cy
        if kind in ("quadrant", "lr") and abs(dx) < self._margin("x"):
            raise Ambiguous("point near vertical split")
        if kind in ("quadrant", "ud") and abs(dy) < self._margin("y"):
            raise Ambiguous("point near horizontal split")
        if kind == "lr":
            return "left" if dx < 0 else "right"
        if kind == "ud":
            return "upper" if dy < 0 else "lower"
        return ("upper" if dy < 0 else "lower") + "_" + ("left" if dx < 0 else "right")

    def in_half(self, pt, half: str) -> bool:
        kind = "lr" if half in ("left", "right") else "ud"
        return self.region_of(pt, kind) == half

    # ---------------------------------------------------------------- counting
    def count_components(self, ctype: str | None = None, half: str | None = None, quadrant: str | None = None) -> int:
        n = 0
        for c in self.ann.components:
            if not c.present or (ctype and c.type != ctype):
                continue
            if self.is_partially_visible(c):
                raise Ambiguous(f"{c.id} partially occluded")
            if not self.is_visible(c):
                continue
            if half and not self.in_half(c.centroid, half):
                continue
            if quadrant and self.region_of(c.centroid) != quadrant:
                continue
            n += 1
        return n

    def empty_footprints(self) -> list[ComponentAnnotation]:
        out = []
        for c in self.ann.components:
            if c.designator and c.footprint_bbox is not None and (not c.present or not c.on_footprint):
                if c.footprint_visible_fraction < self.cfg.min_visible_fraction:
                    raise Ambiguous("empty footprint occluded")
                out.append(c)
        return out

    def count_defects(self, category: str | None = None, region: str | None = None) -> int:
        if self.hidden_defects(category):
            raise Ambiguous("some defects of this category are not observable")
        n = 0
        for d in self.observable_defects(category):
            if region and self.region_of(d.centroid) != region:
                continue
            n += 1
        return n

    def has_visible_defect(self, category: str | None = None) -> bool:
        if self.observable_defects(category):
            return True
        if any(d.area_px > 0 for d in self.hidden_defects(category)):
            raise Ambiguous("only partially visible defects present")
        return False

    def defect_types_in_region(self, quadrant: str) -> set[str]:
        types = set()
        for d in self.ann.defects:
            if d.area_px == 0:
                continue
            r = self.region_of(d.centroid)
            if r == quadrant:
                if not d.observable:
                    raise Ambiguous("hidden defect in region")
                types.add(d.category)
        return types

    # ---------------------------------------------------------------- orientation
    @staticmethod
    def _rot_equal(a: float, b: float, period: float = 360.0, tol: float = 3.0) -> bool:
        diff = abs((a - b + period / 2) % period - period / 2)
        return diff <= tol

    def orientation_correct(self, c: ComponentAnnotation) -> bool:
        if not c.present or not c.on_footprint:
            raise Ambiguous("not mounted")
        if not self.is_visible(c):
            raise Ambiguous("not visible")
        period = 360.0 if c.polarized else 180.0
        return self._rot_equal(c.actual_rotation, c.expected_rotation, period)

    def polarity_direction(self, c: ComponentAnnotation) -> str:
        if c.polarity_vector is None or not self.is_visible(c):
            raise Ambiguous("no visible polarity marker")
        vx, vy = c.polarity_vector
        ang = math.degrees(math.atan2(vy, vx)) % 360
        for name, target in (("right", 0), ("down", 90), ("left", 180), ("up", 270), ("right", 360)):
            if abs(ang - target) <= 45 - self.cfg.diagonal_reject_deg:
                return name
        raise Ambiguous("diagonal polarity direction")

    # ---------------------------------------------------------------- spatial
    def relation(self, a: ComponentAnnotation, b: ComponentAnnotation, axis: str) -> str:
        if not (self.is_visible(a) and self.is_visible(b)):
            raise Ambiguous("not visible")
        (ax, ay), (bx, by) = a.centroid, b.centroid
        m = self.cfg.spatial_margin_px
        if axis == "vertical":
            if abs(ay - by) < m:
                raise Ambiguous("vertically aligned")
            return "above" if ay < by else "below"
        if abs(ax - bx) < m:
            raise Ambiguous("horizontally aligned")
        return "left" if ax < bx else "right"

    def nearest(self, ref: ComponentAnnotation, require_label: bool = False) -> ComponentAnnotation:
        if not self.is_visible(ref):
            raise Ambiguous("ref not visible")
        cands = []
        for c in self.ann.components:
            if c.id == ref.id or not c.present:
                continue
            if self.is_partially_visible(c):
                # a partially hidden part could be the nearest: be conservative
                pass
            if c.centroid is None:
                continue
            dist = math.dist(c.centroid, ref.centroid)
            cands.append((dist, c))
        cands.sort(key=lambda t: t[0])
        if len(cands) < 2:
            raise Ambiguous("too few components")
        (d1, c1), (d2, _) = cands[0], cands[1]
        if d1 >= self.cfg.nearest_ratio * d2:
            raise Ambiguous("nearest not unique")
        if not self.is_visible(c1):
            raise Ambiguous("nearest partially hidden")
        if require_label and not (c1.on_footprint and self.label_readable(c1)):
            raise Ambiguous("nearest has no readable label")
        return c1

    def between(self, a: ComponentAnnotation, b: ComponentAnnotation) -> ComponentAnnotation:
        (ax, ay), (bx, by) = a.centroid, b.centroid
        L = math.dist((ax, ay), (bx, by))
        if L < 80:
            raise Ambiguous("too close")
        hits = []
        near = []
        for c in self.ann.components:
            if c.id in (a.id, b.id) or not c.present or c.centroid is None:
                continue
            px, py = c.centroid
            t = ((px - ax) * (bx - ax) + (py - ay) * (by - ay)) / (L * L)
            dist = abs((bx - ax) * (ay - py) - (ax - px) * (by - ay)) / L
            if 0.15 < t < 0.85 and dist < 22:
                hits.append(c)
            elif -0.05 < t < 1.05 and dist < 70:
                near.append(c)
        if len(hits) != 1 or near:
            raise Ambiguous("between not unique")
        if not self.is_visible(hits[0]):
            raise Ambiguous("hidden")
        return hits[0]

    # ---------------------------------------------------------------- board level
    def placement_constraints_satisfied(self) -> bool:
        assembly = [d for d in self.ann.defects if d.group == "assembly"]
        if any(not d.observable for d in assembly):
            raise Ambiguous("hidden assembly defect")
        return len(assembly) == 0

    def assembly_defect_components(self) -> set[str]:
        return {cid for d in self.ann.defects if d.group == "assembly" for cid in d.affected_component_ids}

    def component_density_by_quadrant(self) -> dict[str, int]:
        counts = {q: 0 for q in QUADRANTS}
        for c in self.ann.components:
            if not c.present:
                continue
            if self.is_partially_visible(c):
                raise Ambiguous("partially visible component")
            if self.is_visible(c):
                counts[self.region_of(c.centroid)] += 1
        return counts

    def dominant_quadrant(self) -> str:
        """Quadrant with the most visible components.

        Components whose centroid lies inside the ambiguity margin are counted as 'uncertain'
        for every quadrant they touch. The winner must beat every other quadrant even if all
        uncertain components were assigned against it; otherwise the answer is ambiguous.
        """
        lo = {q: 0 for q in QUADRANTS}
        hi = {q: 0 for q in QUADRANTS}
        for c in self.ann.components:
            if not c.present:
                continue
            if self.is_partially_visible(c):
                raise Ambiguous("partially visible component")
            if not self.is_visible(c):
                continue
            x, y = c.centroid
            dx, dy = x - self.cx, y - self.cy
            xs = ["left"] if dx < -self._margin("x") else (["right"] if dx > self._margin("x") else ["left", "right"])
            ys = ["upper"] if dy < -self._margin("y") else (["lower"] if dy > self._margin("y") else ["upper", "lower"])
            cands = [f"{v}_{h}" for v in ys for h in xs]
            if len(cands) == 1:
                lo[cands[0]] += 1
            for q in cands:
                hi[q] += 1
        best = max(QUADRANTS, key=lambda q: lo[q])
        if all(lo[best] > hi[q] for q in QUADRANTS if q != best):
            return best
        raise Ambiguous("dominant quadrant not unique under boundary uncertainty")

    def normalized_bbox(self, bbox: list[float]) -> list[float]:
        W, H = self.ann.width, self.ann.height
        return [round(bbox[0] / W, 4), round(bbox[1] / H, 4), round(bbox[2] / W, 4), round(bbox[3] / H, 4)]


# -------------------------------------------------------------------- scoring helpers
def iou(a: list[float], b: list[float]) -> float:
    ix1, iy1 = max(a[0], b[0]), max(a[1], b[1])
    ix2, iy2 = min(a[2], b[2]), min(a[3], b[3])
    iw, ih = max(0.0, ix2 - ix1), max(0.0, iy2 - iy1)
    inter = iw * ih
    ua = max(0.0, a[2] - a[0]) * max(0.0, a[3] - a[1]) + max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1]) - inter
    return inter / ua if ua > 0 else 0.0
