"""Deterministic Pillow/OpenCV renderer.

Pipeline (board plane, supersampled x2) -> downsample -> lighting -> camera homography ->
occluders (image space) -> image-quality degradation. Instance and defect masks are rasterised
in the board plane at output resolution and pushed through *the same homography* with
nearest-neighbour interpolation, then occluder pixels are removed. All image-space annotations
(bboxes, centroids, visibility) are derived from those warped masks, so the ground truth always
follows the rendered pixels.
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass, field

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from app.schemas.scene import (
    ComponentAnnotation, ComponentSpec, DefectAnnotation, RenderAnnotations, SceneSpec,
)
from app.synthetic_generator.components.library import polarity_local, rect_poly, rot_pt, silk_polarity_local
from app.synthetic_generator.scene_graph.builder import label_extent, mounting_hole_centres

SS = 2  # supersampling factor

DEFAULT_THRESHOLDS = {
    "min_visible_fraction": 0.70,   # evidence must remain >= 70% visible
    "min_defect_area_px": 30,
    "min_physical_contrast": 9.0,   # mean RGB distance between defect pixels and surrounding ring
    "max_blur_for_polarity": 2.6,
}


def _font(size: float) -> ImageFont.FreeTypeFont:
    try:
        return ImageFont.truetype("DejaVuSans-Bold.ttf", int(size))
    except OSError:
        try:
            return ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", int(size))
        except OSError:
            return ImageFont.load_default(size=int(size))


def _shade(rgb, f: float, add: float = 0.0):
    return tuple(int(max(0, min(255, c * f + add))) for c in rgb)


@dataclass
class RenderResult:
    image: np.ndarray                       # HxWx3 uint8 RGB
    instance_mask: np.ndarray               # HxW uint16, value = component index + 1 (visible bodies)
    defect_mask: np.ndarray                 # HxW uint16, value = defect index + 1 (visible)
    annotations: RenderAnnotations
    extras: dict = field(default_factory=dict)


class PillowRenderer:
    name = "pillow-opencv"

    def __init__(self, thresholds: dict | None = None):
        self.th = {**DEFAULT_THRESHOLDS, **(thresholds or {})}

    # ------------------------------------------------------------------ public
    def render(self, scene: SceneSpec) -> RenderResult:
        W, H = scene.canvas_width, scene.canvas_height
        np_rng = np.random.default_rng(scene.seed)
        img = Image.new("RGB", (W * SS, H * SS), scene.background.rgb)
        d = ImageDraw.Draw(img)
        self._background(img, scene, np_rng)
        self._board(img, d, scene, np_rng)
        defects_by_cat = {}
        for k, df in enumerate(scene.defects):
            defects_by_cat.setdefault(df.category, []).append((k, df))
        self._traces(d, scene)
        for _, df in defects_by_cat.get("scratch", []):
            self._scratch(d, scene, df)
        self._holes(d, scene)
        self._pads(img, d, scene, defects_by_cat)
        self._silkscreen(img, d, scene)
        self._shadows(img, scene)
        d = ImageDraw.Draw(img)
        for c in scene.components:
            if c.present:
                self._body(img, d, c, scene)
        for _, df in defects_by_cat.get("solder_bridge", []):
            self._bridge(d, scene, df)
        for _, df in defects_by_cat.get("solder_contamination", []):
            self._balls(d, df)
        for _, df in defects_by_cat.get("surface_contamination", []):
            img = self._stain(img, df)
        img = img.resize((W, H), Image.LANCZOS)
        rgb = np.asarray(img).astype(np.float32)
        rgb = self._lighting(rgb, scene)

        Hm = self._homography(scene)
        warp = lambda a, interp: cv2.warpPerspective(a, Hm, (W, H), flags=interp, borderMode=cv2.BORDER_CONSTANT, borderValue=0)
        bg = np.array(scene.background.rgb, dtype=np.float32)
        rgb = cv2.warpPerspective(rgb, Hm, (W, H), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT,
                                  borderValue=tuple(float(v) for v in bg))

        # ---- masks in board plane, warped with the same homography
        comp_full = [warp(self._component_body_mask(c, W, H), cv2.INTER_NEAREST) for c in scene.components]
        fp_full = [warp(self._footprint_mask(c, W, H), cv2.INTER_NEAREST) for c in scene.components]
        lab_full = [warp(self._label_mask(c, W, H), cv2.INTER_NEAREST) for c in scene.components]
        def_full = [warp(self._defect_mask(df, scene, W, H), cv2.INTER_NEAREST) for df in scene.defects]

        # ---- occluders in image space
        occ = np.zeros((H, W), np.uint8)
        for o in scene.occluders:
            pts = np.array(o.polygon, np.float32).reshape(-1, 1, 2)
            cv2.fillPoly(occ, [np.round(pts).astype(np.int32)], 1)
            col = np.array(o.color_rgb, np.float32)
            m = np.zeros((H, W), np.uint8)
            cv2.fillPoly(m, [np.round(pts).astype(np.int32)], 1)
            shade = cv2.GaussianBlur(m.astype(np.float32), (0, 0), 6)
            rgb = rgb * (1 - 0.35 * shade[..., None] * (1 - m[..., None]))  # soft contact shadow
            rgb[m > 0] = col * (0.85 + 0.15 * np_rng.random((int(m.sum()), 1)))
        vis = occ == 0

        rgb = self._degrade(rgb, scene, np_rng)
        out = np.clip(rgb, 0, 255).astype(np.uint8)

        inst = np.zeros((H, W), np.uint16)
        for i, m in enumerate(comp_full):
            inst[(m > 0) & vis] = i + 1
        dmask = np.zeros((H, W), np.uint16)
        for k, m in enumerate(def_full):
            dmask[(m > 0) & vis] = k + 1

        ann = self._annotate(scene, out, Hm, comp_full, fp_full, lab_full, def_full, vis)
        return RenderResult(out, inst, dmask, ann)

    # ------------------------------------------------------------------ geometry helpers
    @staticmethod
    def _homography(scene: SceneSpec) -> np.ndarray:
        W, H = scene.canvas_width, scene.canvas_height
        cam = scene.camera
        src = np.array([(0, 0), (W, 0), (W, H), (0, H)], np.float32)
        cx, cy = W / 2, H / 2
        dst = []
        for (x, y), (jx, jy) in zip(src, cam.corner_jitter):
            rx, ry = rot_pt((x - cx) * cam.scale, (y - cy) * cam.scale, cam.rotation_deg, cx + cam.tx, cy + cam.ty)
            dst.append((rx + jx, ry + jy))
        return cv2.getPerspectiveTransform(src, np.array(dst, np.float32))

    @staticmethod
    def warp_point(Hm: np.ndarray, x: float, y: float) -> tuple[float, float]:
        v = Hm @ np.array([x, y, 1.0])
        return (float(v[0] / v[2]), float(v[1] / v[2]))

    @staticmethod
    def _poly(mask: np.ndarray, pts) -> None:
        arr = np.round(np.array(pts, np.float64) * 8).astype(np.int32).reshape(-1, 1, 2)
        cv2.fillPoly(mask, [arr], 1, lineType=cv2.LINE_8, shift=3)

    def _component_body_mask(self, c: ComponentSpec, W: int, H: int) -> np.ndarray:
        m = np.zeros((H, W), np.uint8)
        if c.present:
            self._poly(m, rect_poly(c.x, c.y, c.w, c.h, c.actual_rotation))
        return m

    def _footprint_mask(self, c: ComponentSpec, W: int, H: int) -> np.ndarray:
        m = np.zeros((H, W), np.uint8)
        for p in c.pads:
            self._poly(m, rect_poly(p.cx, p.cy, p.w, p.h, p.rotation))
        if c.footprint_x is not None:
            self._poly(m, rect_poly(c.footprint_x, c.footprint_y, (c.fp_w or c.w) * 0.8, (c.fp_h or c.h) * 0.8, c.expected_rotation))
        return m

    def _label_mask(self, c: ComponentSpec, W: int, H: int) -> np.ndarray:
        m = np.zeros((H, W), np.uint8)
        if c.designator and c.label_x is not None:
            lw, lh = label_extent(c.designator, c.label_size)
            self._poly(m, rect_poly(c.label_x, c.label_y, lw, lh, 0))
        return m

    def _defect_mask(self, df, scene: SceneSpec, W: int, H: int) -> np.ndarray:
        m = np.zeros((H, W), np.uint8)
        g = df.geometry
        cat = df.category
        comp = scene.component(df.affected_component_ids[0]) if df.affected_component_ids else None
        if cat == "scratch":
            pts = np.round(np.array(g["points"])).astype(np.int32).reshape(-1, 1, 2)
            cv2.polylines(m, [pts], False, 1, thickness=max(3, int(round(g["width"] + 1))))
        elif cat == "surface_contamination":
            self._poly(m, g["polygon"])
        elif cat == "solder_contamination":
            for x, y, r in g["balls"]:
                cv2.circle(m, (int(round(x)), int(round(y))), int(math.ceil(r)), 1, -1)
        elif cat == "solder_bridge":
            self._poly(m, self._bridge_poly(comp, g["pad_indices"]))
        elif cat in ("damaged_pad",):
            p = comp.pads[g["pad_index"]]
            self._poly(m, rect_poly(p.cx, p.cy, p.w, p.h, p.rotation))
        elif cat == "missing_solder":
            for i in g["pad_indices"]:
                p = comp.pads[i]
                self._poly(m, rect_poly(p.cx, p.cy, p.w, p.h, p.rotation))
        elif cat == "damaged_component_surface":
            self._poly(m, [rot_pt(lx, ly, comp.actual_rotation, comp.x, comp.y) for lx, ly in g["local_polygon"]])
        elif cat == "missing_component":
            return self._footprint_mask(comp, W, H)
        else:  # body-level assembly defects
            self._poly(m, rect_poly(comp.x, comp.y, comp.w, comp.h, comp.actual_rotation))
        return m

    # ------------------------------------------------------------------ drawing
    def _background(self, img: Image.Image, scene: SceneSpec, np_rng) -> None:
        W, H = img.size
        base = np.array(scene.background.rgb, np.float32)
        noise = np_rng.normal(0, 1, (H // 8, W // 8)).astype(np.float32)
        noise = cv2.resize(noise, (W, H), interpolation=cv2.INTER_CUBIC)
        arr = np.ones((H, W, 3), np.float32) * base
        if scene.background.kind == "bench":
            stripes = np.sin(np.linspace(0, 60, H))[:, None] * 6 + noise * 4
            arr += stripes[..., None]
        elif scene.background.kind == "mat":
            yy, xx = np.mgrid[0:H, 0:W]
            grid = (((xx // 40) + (yy // 40)) % 2) * 4.0
            arr += (grid + noise * 3)[..., None]
        else:
            arr += (noise * 3)[..., None]
        img.paste(Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8)))

    def _board(self, img: Image.Image, d: ImageDraw.ImageDraw, scene: SceneSpec, np_rng) -> None:
        b = scene.board
        box = [b.x0 * SS, b.y0 * SS, (b.x0 + b.width) * SS, (b.y0 + b.height) * SS]
        sh = Image.new("L", img.size, 0)
        ImageDraw.Draw(sh).rounded_rectangle([box[0] + 10, box[1] + 14, box[2] + 10, box[3] + 14], b.corner_radius * SS, fill=150)
        sh = sh.filter(ImageFilter.GaussianBlur(14))
        img.paste(Image.new("RGB", img.size, (0, 0, 0)), (0, 0), sh)
        d.rounded_rectangle(box, b.corner_radius * SS, fill=(196, 182, 120))  # FR4 edge
        inset = 4 * SS
        d.rounded_rectangle([box[0] + inset, box[1] + inset, box[2] - inset, box[3] - inset], max(1, (b.corner_radius - 3) * SS),
                            fill=b.color_rgb)
        # subtle glass-weave texture
        ib = [int(v) for v in box]
        w, h = ib[2] - ib[0], ib[3] - ib[1]
        tex = np_rng.normal(0, 1, (max(1, h // 6), max(1, w // 6))).astype(np.float32)
        tex = cv2.resize(tex, (w, h), interpolation=cv2.INTER_LINEAR) * 3.0
        region = np.asarray(img.crop(tuple(ib))).astype(np.float32)
        mask = np.zeros((h, w), np.uint8)
        cv2.rectangle(mask, (inset, inset), (w - inset, h - inset), 1, -1)
        region += (tex * mask)[..., None]
        img.paste(Image.fromarray(np.clip(region, 0, 255).astype(np.uint8)), (ib[0], ib[1]))

    def _traces(self, d: ImageDraw.ImageDraw, scene: SceneSpec) -> None:
        col = _shade(scene.board.color_rgb, 1.25, 14)
        for t in scene.traces:
            d.line([(x * SS, y * SS) for x, y in t], fill=col, width=int(4 * SS), joint="curve")

    def _scratch(self, d: ImageDraw.ImageDraw, scene: SceneSpec, df) -> None:
        col = _shade(scene.board.color_rgb, 0.45, 120)
        pts = [(x * SS, y * SS) for x, y in df.geometry["points"]]
        d.line(pts, fill=col, width=int(df.geometry["width"] * SS), joint="curve")
        d.line(pts, fill=_shade(col, 1.1, 20), width=max(1, int(df.geometry["width"] * SS * 0.35)))

    def _holes(self, d: ImageDraw.ImageDraw, scene: SceneSpec) -> None:
        if not scene.board.mounting_holes:
            return
        for hx, hy in mounting_hole_centres(scene.board):
            r1, r2 = 13 * SS, 7 * SS
            d.ellipse([hx * SS - r1, hy * SS - r1, hx * SS + r1, hy * SS + r1], fill=(196, 170, 100))
            d.ellipse([hx * SS - r2, hy * SS - r2, hx * SS + r2, hy * SS + r2], fill=(18, 18, 18))

    def _pad_color(self, scene: SceneSpec, solder: str):
        if solder == "bare":
            return (190, 110, 62)
        if solder == "paste":
            return (146, 146, 150)
        return (212, 178, 96) if scene.board.copper_finish == "enig" else (206, 208, 214)

    def _pads(self, img, d: ImageDraw.ImageDraw, scene: SceneSpec, defects_by_cat) -> None:
        dmg = {}
        for _, df in defects_by_cat.get("damaged_pad", []):
            dmg[(df.affected_component_ids[0], df.geometry["pad_index"])] = df.geometry
        for c in scene.components:
            for i, p in enumerate(c.pads):
                col = self._pad_color(scene, p.solder)
                poly = [(x * SS, y * SS) for x, y in rect_poly(p.cx, p.cy, p.w, p.h, p.rotation)]
                if p.shape == "round":
                    r = p.w / 2 * SS
                    d.ellipse([p.cx * SS - r, p.cy * SS - r, p.cx * SS + r, p.cy * SS + r], fill=col)
                else:
                    d.polygon(poly, fill=col)
                if p.solder == "ok" and c.present:
                    # reflowed fillet highlight
                    hp = [(x * SS, y * SS) for x, y in rect_poly(p.cx, p.cy, p.w * 0.5, p.h * 0.7, p.rotation)]
                    d.polygon(hp, fill=_shade(col, 1.08, 14))
                if p.solder == "paste":
                    rr = random.Random(int(p.cx * 13 + p.cy * 7))
                    for _ in range(int(p.w * p.h / 6)):
                        gx = p.cx + rr.uniform(-p.w / 2.4, p.w / 2.4)
                        gy = p.cy + rr.uniform(-p.h / 2.4, p.h / 2.4)
                        gx, gy = rot_pt(gx - p.cx, gy - p.cy, p.rotation, p.cx, p.cy)
                        g = rr.randint(120, 175)
                        d.ellipse([gx * SS - 1.5, gy * SS - 1.5, gx * SS + 1.5, gy * SS + 1.5], fill=(g, g, g + 4))
                if (c.id, i) in dmg:
                    g = dmg[(c.id, i)]
                    rr = random.Random(g["seed"])
                    frac = g["damage_fraction"]
                    # lifted region exposes laminate; burnt discolouration around it
                    burn = [rot_pt(rr.uniform(-p.w / 2, p.w / 2) * 1.1, rr.uniform(-p.h / 2, p.h / 2) * 1.1, p.rotation, p.cx, p.cy)
                            for _ in range(7)]
                    burn.sort(key=lambda q: math.atan2(q[1] - p.cy, q[0] - p.cx))
                    d.polygon([(x * SS, y * SS) for x, y in burn], fill=(70, 48, 30))
                    lw, lh = p.w * math.sqrt(frac), p.h * math.sqrt(frac)
                    chunk = rect_poly(p.cx + (p.w - lw) / 2 * rr.choice([-1, 1]), p.cy, lw, lh, p.rotation)
                    d.polygon([(x * SS, y * SS) for x, y in chunk], fill=(186, 160, 98))
        for t in scene.test_pads:
            r = t.r * SS
            d.ellipse([t.cx * SS - r, t.cy * SS - r, t.cx * SS + r, t.cy * SS + r], fill=(212, 178, 96))

    def _silkscreen(self, img, d: ImageDraw.ImageDraw, scene: SceneSpec) -> None:
        silk = scene.board.silk_rgb
        for c in scene.components:
            if c.designator and c.label_x is not None:
                f = _font(c.label_size * SS)
                d.text((c.label_x * SS, c.label_y * SS), c.designator, fill=silk, font=f, anchor="mm")
            loc = silk_polarity_local(c)
            if loc is None or c.footprint_x is None:
                continue
            px, py = rot_pt(loc[0], loc[1], c.expected_rotation, c.footprint_x, c.footprint_y)
            if c.footprint_type == "diode":
                a = rot_pt(0, -(c.fp_h or c.h) / 2 - 3, c.expected_rotation)
                d.line([((px + a[0]) * SS, (py + a[1]) * SS), ((px - a[0]) * SS, (py - a[1]) * SS)], fill=silk, width=int(3.5 * SS))
            elif c.footprint_type == "capacitor":
                s = 5 * SS
                d.line([(px * SS - s, py * SS), (px * SS + s, py * SS)], fill=silk, width=int(2.2 * SS))
                d.line([(px * SS, py * SS - s), (px * SS, py * SS + s)], fill=silk, width=int(2.2 * SS))
            elif c.footprint_type == "ic":
                r = 4.5 * SS
                d.ellipse([px * SS - r, py * SS - r, px * SS + r, py * SS + r], fill=silk)
        for t in scene.test_pads:
            f = _font(11 * SS)
            d.text((t.cx * SS, (t.cy + t.r + 9) * SS), "TP", fill=silk, font=f, anchor="mm")

    def _shadows(self, img: Image.Image, scene: SceneSpec) -> None:
        sh = Image.new("L", img.size, 0)
        sd = ImageDraw.Draw(sh)
        ang = math.radians(scene.lighting.direction_deg + 180)
        L = scene.lighting.shadow_length
        ox, oy = math.cos(ang) * L, math.sin(ang) * L
        for c in scene.components:
            if not c.present:
                continue
            k = 1.6 if c.type in ("capacitor", "smd_inductor", "connector") else 1.0
            poly = [((x + ox * k) * SS, (y + oy * k) * SS) for x, y in rect_poly(c.x, c.y, c.w, c.h, c.actual_rotation)]
            sd.polygon(poly, fill=170)
        sh = sh.filter(ImageFilter.GaussianBlur(3 * SS))
        img.paste(Image.new("RGB", img.size, (0, 0, 0)), (0, 0), sh.point(lambda v: int(v * 0.55)))

    def _lp(self, c: ComponentSpec, lx: float, ly: float):
        x, y = rot_pt(lx, ly, c.actual_rotation, c.x, c.y)
        return (x * SS, y * SS)

    def _lrect(self, c: ComponentSpec, cx: float, cy: float, w: float, h: float):
        return [self._lp(c, cx + dx, cy + dy) for dx, dy in ((-w / 2, -h / 2), (w / 2, -h / 2), (w / 2, h / 2), (-w / 2, h / 2))]

    def _text_on_body(self, img: Image.Image, c: ComponentSpec, text: str, size: float, fill) -> None:
        if not text:
            return
        f = _font(size * SS)
        tw = int(len(text) * size * SS * 0.7) + 8
        th = int(size * SS * 1.4) + 4
        tile = Image.new("RGBA", (tw, th), (0, 0, 0, 0))
        ImageDraw.Draw(tile).text((tw / 2, th / 2), text, fill=fill + (255,), font=f, anchor="mm")
        tile = tile.rotate(-c.actual_rotation, expand=True, resample=Image.BICUBIC)
        img.paste(tile, (int(c.x * SS - tile.width / 2), int(c.y * SS - tile.height / 2)), tile)

    def _body(self, img: Image.Image, d: ImageDraw.ImageDraw, c: ComponentSpec, scene: SceneSpec) -> None:
        w, h = c.w, c.h
        v = c.color_variant
        if c.type == "resistor":
            d.polygon(self._lrect(c, 0, 0, w, h), fill=(24 + v * 4, 24 + v * 4, 26 + v * 4))
            cap = w * 0.17
            for sgn in (-1, 1):
                d.polygon(self._lrect(c, sgn * (w / 2 - cap / 2), 0, cap, h), fill=(186, 186, 190))
            self._text_on_body(img, c, c.marking, 9, (232, 232, 232))
        elif c.type == "diode":
            d.polygon(self._lrect(c, 0, 0, w, h), fill=(34, 34, 38))
            band = w * 0.16
            d.polygon(self._lrect(c, w / 2 - w * 0.14, 0, band, h), fill=(200, 200, 205))
            for sgn in (-1, 1):
                d.polygon(self._lrect(c, sgn * (w / 2 + 1.5), 0, 3, h * 0.6), fill=(170, 170, 175))
        elif c.type == "capacitor":
            ch = w * 0.16
            base = [(-w / 2 + ch, -h / 2), (w / 2, -h / 2), (w / 2, h / 2), (-w / 2 + ch, h / 2), (-w / 2, h / 2 - ch), (-w / 2, -h / 2 + ch)]
            d.polygon([self._lp(c, x, y) for x, y in base], fill=(30, 30, 32))
            r = w * 0.44
            cx, cy = c.x * SS, c.y * SS
            bb = [cx - r * SS, cy - r * SS, cx + r * SS, cy + r * SS]
            d.ellipse(bb, fill=(178, 182, 190))
            d.ellipse([cx - r * SS * 0.7, cy - r * SS * 0.7, cx + r * SS * 0.6, cy + r * SS * 0.6], fill=(194, 198, 206))
            start = 180 - 52 + c.actual_rotation
            d.chord(bb, start, start + 104, fill=(28, 40, 92))
            # vent cross
            for a in (45, 135):
                p1 = self._lp(c, math.cos(math.radians(a)) * r * 0.35, math.sin(math.radians(a)) * r * 0.35)
                p2 = self._lp(c, -math.cos(math.radians(a)) * r * 0.35, -math.sin(math.radians(a)) * r * 0.35)
                d.line([p1, p2], fill=(130, 134, 142), width=int(1.5 * SS))
        elif c.type == "ic":
            n_side = c.pin_count // 2
            pitch = (w - 6) / n_side
            for row, sy in ((0, 1), (1, -1)):
                for i in range(n_side):
                    lx = -((n_side - 1) * pitch) / 2 + i * pitch
                    d.polygon(self._lrect(c, lx, sy * (h / 2 + 5), 5, 10), fill=(190, 192, 198))
            d.polygon(self._lrect(c, 0, 0, w, h), fill=(30 + v * 3, 30 + v * 3, 33 + v * 3))
            d.polygon(self._lrect(c, 0, 0, w - 4, h - 4), fill=(38 + v * 3, 38 + v * 3, 42 + v * 3))
            px, py = self._lp(c, -w / 2 + 8, h / 2 - 8)
            r = 4.2 * SS
            d.ellipse([px - r, py - r, px + r, py + r], fill=(128, 128, 134))
            self._text_on_body(img, c, ["ATM328", "LM358", "74HC04", "NE555"][v % 4], 8.5, (150, 150, 156))
        elif c.type == "connector":
            d.polygon(self._lrect(c, 0, 0, w, h), fill=(36, 36, 40) if v != 1 else (226, 214, 180))
            n = c.pin_count
            pitch = 20 * scene.canvas_width / 1024
            for i in range(n):
                lx = -((n - 1) * pitch) / 2 + i * pitch
                d.polygon(self._lrect(c, lx, 0, 7, 7), fill=(214, 182, 86))
                d.polygon(self._lrect(c, lx, 0, 3.5, 3.5), fill=(240, 214, 130))
        elif c.type == "transistor":
            for lx, ly in ((-9, 9), (9, 9), (0, -9)):
                d.polygon(self._lrect(c, lx, ly, 4, 8), fill=(186, 188, 194))
            d.polygon(self._lrect(c, 0, 0, w, h), fill=(32, 32, 36))
            self._text_on_body(img, c, "Q", 7, (130, 130, 136))
        elif c.type == "smd_inductor":
            d.polygon(self._lrect(c, 0, 0, w, h), fill=(96 + v * 6, 96 + v * 6, 102 + v * 6))
            r = w * 0.32
            cx, cy = c.x * SS, c.y * SS
            d.ellipse([cx - r * SS, cy - r * SS, cx + r * SS, cy + r * SS], fill=(52, 52, 56))
            self._text_on_body(img, c, c.marking, 8, (170, 170, 176))
        if c.surface_damage:
            poly = [self._lp(c, x, y) for x, y in c.surface_damage]
            d.polygon(poly, fill=(156, 150, 140))
            cxm = sum(p[0] for p in poly) / len(poly)
            cym = sum(p[1] for p in poly) / len(poly)
            d.line([poly[1], (cxm, cym), poly[3]], fill=(214, 210, 200), width=int(1.4 * SS))

    def _bridge_poly(self, c: ComponentSpec, idx: list[int]):
        pads = [c.pads[i] for i in idx]
        pts = []
        for p in pads:
            pts.extend(rect_poly(p.cx, p.cy, p.w * 1.1, p.h * 0.55, p.rotation))
        hull = cv2.convexHull(np.array(pts, np.float32)).reshape(-1, 2)
        return [tuple(map(float, q)) for q in hull]

    def _bridge(self, d: ImageDraw.ImageDraw, scene: SceneSpec, df) -> None:
        c = scene.component(df.affected_component_ids[0])
        poly = self._bridge_poly(c, df.geometry["pad_indices"])
        d.polygon([(x * SS, y * SS) for x, y in poly], fill=(222, 224, 230))
        cx = sum(p[0] for p in poly) / len(poly)
        cy = sum(p[1] for p in poly) / len(poly)
        d.ellipse([cx * SS - 4, cy * SS - 3, cx * SS + 4, cy * SS + 3], fill=(250, 250, 252))

    def _balls(self, d: ImageDraw.ImageDraw, df) -> None:
        for x, y, r in df.geometry["balls"]:
            d.ellipse([(x - r) * SS, (y - r) * SS, (x + r) * SS, (y + r) * SS], fill=(196, 198, 204))
            d.ellipse([(x - r * 0.5) * SS, (y - r * 0.6) * SS, (x - r * 0.05) * SS, (y - r * 0.15) * SS], fill=(250, 250, 252))

    def _stain(self, img: Image.Image, df) -> Image.Image:
        tone = (176, 132, 46) if df.geometry.get("tone") == "flux" else (82, 66, 48)
        layer = Image.new("L", img.size, 0)
        ImageDraw.Draw(layer).polygon([(x * SS, y * SS) for x, y in df.geometry["polygon"]], fill=165)
        layer = layer.filter(ImageFilter.GaussianBlur(2.5 * SS))
        return Image.composite(Image.new("RGB", img.size, tone), img, layer)

    def _lighting(self, rgb: np.ndarray, scene: SceneSpec) -> np.ndarray:
        H, W = rgb.shape[:2]
        L = scene.lighting
        yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
        a = math.radians(L.direction_deg)
        proj = ((xx - W / 2) * math.cos(a) + (yy - H / 2) * math.sin(a)) / (0.5 * math.hypot(W, H))
        illum = L.intensity * (1 + L.gradient * proj)
        rgb = rgb * illum[..., None]
        tint = np.array([1 + 0.06 * L.color_temp, 1.0, 1 - 0.06 * L.color_temp], np.float32)
        rgb = rgb * tint
        if L.glare_strength > 0:
            gx, gy = L.glare_x * W, L.glare_y * H
            r = L.glare_radius * W
            g = np.exp(-(((xx - gx) ** 2 + (yy - gy) ** 2) / (2 * r * r)))
            rgb = rgb + (255 * L.glare_strength * g)[..., None] * (rgb / 255 * 0.5 + 0.5)
        return rgb

    def _degrade(self, rgb: np.ndarray, scene: SceneSpec, np_rng) -> np.ndarray:
        q = scene.quality
        H, W = rgb.shape[:2]
        if q.downscale < 0.999:
            small = cv2.resize(rgb, (max(8, int(W * q.downscale)), max(8, int(H * q.downscale))), interpolation=cv2.INTER_AREA)
            rgb = cv2.resize(small, (W, H), interpolation=cv2.INTER_LINEAR)
        if q.blur_sigma > 0.05:
            rgb = cv2.GaussianBlur(rgb, (0, 0), q.blur_sigma)
        if q.noise_std > 0.05:
            rgb = rgb + np_rng.normal(0, q.noise_std, rgb.shape).astype(np.float32)
        if q.jpeg_quality:
            ok, buf = cv2.imencode(".jpg", np.clip(rgb, 0, 255).astype(np.uint8), [cv2.IMWRITE_JPEG_QUALITY, int(q.jpeg_quality)])
            rgb = cv2.imdecode(buf, cv2.IMREAD_UNCHANGED).astype(np.float32)
        return rgb

    # ------------------------------------------------------------------ annotations
    @staticmethod
    def _bbox(mask: np.ndarray):
        ys, xs = np.nonzero(mask)
        if len(xs) == 0:
            return None, None, 0
        return ([float(xs.min()), float(ys.min()), float(xs.max() + 1), float(ys.max() + 1)],
                (float(xs.mean()), float(ys.mean())), int(len(xs)))

    def _annotate(self, scene, img, Hm, comp_full, fp_full, lab_full, def_full, vis) -> RenderAnnotations:
        W, H = scene.canvas_width, scene.canvas_height
        comps = []
        for i, c in enumerate(scene.components):
            full = comp_full[i] > 0
            visible = full & vis
            bbox, cen, area = self._bbox(visible)
            fbbox, _, farea = self._bbox(full)
            fp = fp_full[i] > 0
            fpb, fpc, fparea = self._bbox(fp & vis)
            _, _, fpfull = self._bbox(fp)
            lab = lab_full[i] > 0
            lb, _, larea = self._bbox(lab & vis)
            _, _, lfull = self._bbox(lab)
            pv = None
            loc = polarity_local(c)
            if c.present and loc is not None:
                mx, my = rot_pt(loc[0], loc[1], c.actual_rotation, c.x, c.y)
                a = self.warp_point(Hm, c.x, c.y)
                b = self.warp_point(Hm, mx, my)
                n = math.hypot(b[0] - a[0], b[1] - a[1]) or 1
                pv = ((b[0] - a[0]) / n, (b[1] - a[1]) / n)
            comps.append(ComponentAnnotation(
                id=c.id, designator=c.designator, type=c.type, footprint_type=c.footprint_type, present=c.present,
                on_footprint=c.on_footprint, polarized=c.polarized, expected_rotation=c.expected_rotation,
                actual_rotation=c.actual_rotation, bbox=bbox, full_bbox=fbbox, centroid=cen, area_px=area,
                visible_fraction=round(area / farea, 4) if farea else 0.0, footprint_bbox=fpb, footprint_centroid=fpc,
                footprint_visible_fraction=round(fparea / fpfull, 4) if fpfull else 0.0,
                label_visible_fraction=round(larea / lfull, 4) if lfull else 0.0,
                label_height_px=round((lb[3] - lb[1]), 2) if lb else 0.0, label_bbox=lb, polarity_vector=pv, mask_value=i + 1,
            ))
        imgf = img.astype(np.float32)
        defects = []
        for k, df in enumerate(scene.defects):
            full = def_full[k] > 0
            visible = full & vis
            bbox, cen, area = self._bbox(visible)
            _, _, farea = self._bbox(full)
            frac = area / farea if farea else 0.0
            contrast = 0.0
            if area:
                ring = cv2.dilate(full.astype(np.uint8), np.ones((9, 9), np.uint8)) > 0
                ring &= ~full & vis
                if ring.any():
                    contrast = float(np.linalg.norm(imgf[visible].mean(0) - imgf[ring].mean(0)))
            reason = None
            if area < self.th["min_defect_area_px"]:
                reason = "evidence_area_too_small"
            elif frac < self.th["min_visible_fraction"]:
                reason = "evidence_occluded"
            elif df.group == "physical" and contrast < self.th["min_physical_contrast"]:
                reason = "insufficient_contrast"
            elif df.category in ("reversed_polarity", "incorrect_ic_orientation") and scene.quality.blur_sigma > self.th["max_blur_for_polarity"]:
                reason = "polarity_marker_blurred"
            if df.category in ("reversed_polarity", "incorrect_ic_orientation", "wrong_component", "missing_component", "misplaced_component"):
                comp = comps[[c.id for c in scene.components].index(df.affected_component_ids[0])]
                if comp.label_visible_fraction < self.th["min_visible_fraction"] or comp.footprint_visible_fraction < self.th["min_visible_fraction"]:
                    reason = reason or "reference_marking_occluded"
            defects.append(DefectAnnotation(
                id=df.id, category=df.category, group=df.group, affected_component_ids=df.affected_component_ids, bbox=bbox,
                centroid=cen, area_px=area, visible_fraction=round(frac, 4), contrast=round(contrast, 2), observable=reason is None,
                severity=df.severity, severity_metric=df.severity_metric, mask_value=k + 1, rejection_reason=reason,
            ))
        persp = float(np.mean([math.hypot(*j) for j in scene.camera.corner_jitter])) / W
        areas = [c.area_px for c in comps if c.present and c.area_px]
        board_poly = [self.warp_point(Hm, x, y) for x, y in (
            (scene.board.x0, scene.board.y0), (scene.board.x0 + scene.board.width, scene.board.y0),
            (scene.board.x0 + scene.board.width, scene.board.y0 + scene.board.height), (scene.board.x0, scene.board.y0 + scene.board.height))]
        qm = {
            "blur_sigma": scene.quality.blur_sigma, "noise_std": scene.quality.noise_std, "downscale": scene.quality.downscale,
            "glare_strength": scene.lighting.glare_strength, "light_intensity": scene.lighting.intensity,
            "perspective": round(persp, 4), "camera_rotation_deg": scene.camera.rotation_deg,
            "occluded_fraction": round(float(1 - vis.mean()), 4), "component_count": sum(1 for c in comps if c.present),
            "min_component_area_px": int(min(areas)) if areas else 0, "median_component_area_px": int(np.median(areas)) if areas else 0,
            "mean_luminance": round(float(img.mean()), 2),
        }
        return RenderAnnotations(board_id=scene.board_id, width=W, height=H, homography=Hm.tolist(), board_polygon=board_poly,
                                 components=comps, defects=defects, quality_metrics=qm, renderer=self.name,
                                 renderer_settings={"supersampling": SS, "thresholds": self.th})
