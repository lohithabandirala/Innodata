"""Deterministic template-based visual question generation.

Every template computes its gold answer through the GroundTruth engine. A template that cannot
produce a unique, visually supported answer raises `Ambiguous` and the candidate is rejected
(rejections are counted and stored for auditing).
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Any, Callable

from app.core.config import QUESTION_TEMPLATE_VERSION
from app.ground_truth.engine import QUADRANTS, Ambiguous, GroundTruth
from app.synthetic_generator.components.library import DISPLAY_NAME

CAPABILITIES = ("object_recognition", "defect_detection", "counting", "localization", "orientation",
                "spatial_reasoning", "comparative_reasoning", "multi_step_reasoning")

PLURAL = {"resistor": "resistors", "capacitor": "electrolytic capacitors", "diode": "diodes", "ic": "integrated circuits (ICs)",
          "connector": "pin-header connectors", "transistor": "SOT-23 transistors", "smd_inductor": "SMD inductors"}
DEFECT_PHRASE = {
    "scratch": "scratch in the solder mask", "damaged_pad": "damaged (lifted or burnt) pad",
    "solder_bridge": "solder bridge between adjacent pins", "solder_contamination": "cluster of stray solder balls",
    "surface_contamination": "flux or grime residue stain", "missing_solder": "pad with no solder joint",
    "damaged_component_surface": "chipped or cracked component package", "missing_component": "empty component footprint",
    "extra_component": "unexpected loose component with no footprint", "misplaced_component": "component lying away from its footprint",
    "misaligned_component": "component skewed or shifted off its pads", "reversed_polarity": "polarized component installed backwards",
    "incorrect_ic_orientation": "IC installed with the wrong pin-1 orientation", "rotated_component": "component rotated 90 degrees across its pads",
    "wrong_component": "footprint populated with the wrong component type",
}
TYPE_OPTIONS = list(DISPLAY_NAME.keys())
DEFECT_OPTIONS = list(DEFECT_PHRASE.keys())
QUAD_TEXT = {"upper_left": "upper-left", "upper_right": "upper-right", "lower_left": "lower-left", "lower_right": "lower-right"}


@dataclass
class QuestionDraft:
    template_id: str
    capability: str
    question_text: str
    answer_type: str                    # integer | yes_no | choice | label | bbox | structured
    gold_answer: Any
    evaluation_method: str              # exact_match | numeric_exact | iou | structured_exact
    options: list[str] | None = None
    answer_schema: dict | None = None
    evidence_instances: list[str] = field(default_factory=list)
    evidence_bbox: list[float] | None = None
    reasoning_steps: int = 1
    tags: dict = field(default_factory=dict)


def _union(boxes):
    boxes = [b for b in boxes if b]
    if not boxes:
        return None
    return [min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)]


class QuestionGenerator:
    def __init__(self, gt: GroundTruth, rng: random.Random):
        self.gt = gt
        self.rng = rng
        self.rejections: dict[str, int] = {}

    # ---------------------------------------------------------------- helpers
    def labelled(self, types: tuple[str, ...] | None = None, mounted_only: bool = True):
        out = []
        for c in self.gt.ann.components:
            if not c.designator or not self.gt.label_readable(c):
                continue
            if types and (c.footprint_type not in types):
                continue
            if mounted_only and not (c.present and c.on_footprint and self.gt.is_visible(c)):
                continue
            out.append(c)
        return out

    def pick(self, seq):
        seq = list(seq)
        if not seq:
            raise Ambiguous("no candidates")
        return self.rng.choice(seq)

    # ================================================================ templates
    # ---- 1. object recognition
    def t_rec_label(self, des: str | None = None):
        c = self._by_des(des) if des else self.pick(self.labelled())
        return QuestionDraft("rec_label", "object_recognition",
                             f"What type of component is mounted on the footprint whose silkscreen label reads \"{c.designator}\"?",
                             "choice", c.type, "exact_match", options=TYPE_OPTIONS, evidence_instances=[c.id], evidence_bbox=_union([c.bbox, c.label_bbox]),
                             tags={"params": {"des": c.designator}})

    def t_rec_point(self):
        cands = [c for c in self.gt.ann.components if self.gt.is_visible(c) and c.area_px > 120]
        c = self.pick(cands)
        W, H = self.gt.ann.width, self.gt.ann.height
        x, y = c.centroid
        # make sure the queried point lies inside the body
        b = c.bbox
        if not (b[0] + 2 < x < b[2] - 2 and b[1] + 2 < y < b[3] - 2):
            raise Ambiguous("centroid outside body")
        return QuestionDraft("rec_point", "object_recognition",
                             f"What type of component is located at normalized image coordinates (x={x / W:.3f}, y={y / H:.3f}), where (0,0) is the top-left corner of the image?",
                             "choice", c.type, "exact_match", options=TYPE_OPTIONS, evidence_instances=[c.id], evidence_bbox=c.bbox)

    def t_rec_near_ic(self):
        ic = self.pick([c for c in self.labelled(("ic",)) if c.type == "ic"])
        n = self.gt.nearest(ic)
        return QuestionDraft("rec_near_ic", "object_recognition",
                             f"What type of component sits closest to the integrated circuit labelled \"{ic.designator}\" (centre-to-centre distance)?",
                             "choice", n.type, "exact_match", options=TYPE_OPTIONS, evidence_instances=[ic.id, n.id],
                             evidence_bbox=_union([ic.bbox, n.bbox]), reasoning_steps=2)

    # ---- 2. defect detection
    def t_det_any(self):
        ans = self.gt.has_visible_defect()
        ev = [d for d in self.gt.observable_defects()]
        return QuestionDraft("det_any", "defect_detection",
                             "Does this circuit board show any visible manufacturing or assembly defect?",
                             "yes_no", "yes" if ans else "no", "exact_match", evidence_instances=[d.id for d in ev],
                             evidence_bbox=_union([d.bbox for d in ev]), tags={"positive": ans})

    def t_det_category(self, cat: str | None = None):
        if cat is None:
            present = {d.category for d in self.gt.observable_defects()}
            absent = [c for c in DEFECT_OPTIONS if c not in present and not self.gt.hidden_defects(c)]
            if present and (not absent or self.rng.random() < 0.5):
                cat = self.pick(sorted(present))
            else:
                cat = self.pick(absent)
        ans = self.gt.has_visible_defect(cat)
        ev = self.gt.observable_defects(cat)
        return QuestionDraft("det_category", "defect_detection",
                             f"Is there a {DEFECT_PHRASE[cat]} anywhere on this board?",
                             "yes_no", "yes" if ans else "no", "exact_match", evidence_instances=[d.id for d in ev],
                             evidence_bbox=_union([d.bbox for d in ev]), tags={"positive": ans, "defect_category": cat, "params": {"cat": cat}})

    def t_det_type_region(self):
        quads = list(QUADRANTS)
        self.rng.shuffle(quads)
        for q in quads:
            try:
                types = self.gt.defect_types_in_region(q)
            except Ambiguous:
                continue
            ds = [d for d in self.gt.observable_defects() if self._region_ok(d.centroid) == q]
            if len(types) == 1 and len(ds) == len([d for d in self.gt.ann.defects if d.area_px and self._region_ok(d.centroid) == q]):
                cat = next(iter(types))
                return QuestionDraft("det_type_region", "defect_detection",
                                     f"Exactly one kind of defect appears in the {QUAD_TEXT[q]} quadrant of the board. Which kind is it?",
                                     "choice", cat, "exact_match", options=DEFECT_OPTIONS, evidence_instances=[d.id for d in ds],
                                     evidence_bbox=_union([d.bbox for d in ds]), reasoning_steps=2, tags={"defect_category": cat})
        raise Ambiguous("no quadrant with a single defect type")

    def _region_ok(self, pt):
        try:
            return self.gt.region_of(pt)
        except Ambiguous:
            return "ambiguous"

    # ---- 3. counting
    def t_cnt_type(self, t: str | None = None):
        t = t or self.pick(["resistor", "capacitor", "diode", "transistor", "smd_inductor", "ic"])
        n = self.gt.count_components(t)
        ev = [c for c in self.gt.ann.components if c.present and c.type == t]
        return QuestionDraft("cnt_type", "counting", f"How many {PLURAL[t]} are visible on the board (count every body, mounted or not)?",
                             "integer", n, "numeric_exact", evidence_instances=[c.id for c in ev], evidence_bbox=_union([c.bbox for c in ev]),
                             tags={"component_type": t, "params": {"t": t}})

    def t_cnt_half(self):
        half = self.pick(HALF_CHOICES)
        n = self.gt.count_components(None, half=half)
        return QuestionDraft("cnt_half", "counting", f"How many components of any type are visible in the {half} half of the board? Do not count bare pads, test points or mounting holes.",
                             "integer", n, "numeric_exact", reasoning_steps=1, tags={"half": half})

    def t_cnt_empty(self):
        empt = self.gt.empty_footprints()
        return QuestionDraft("cnt_empty", "counting", "How many labelled component footprints are empty (pads with no component body seated on them)?",
                             "integer", len(empt), "numeric_exact", evidence_instances=[c.id for c in empt],
                             evidence_bbox=_union([c.footprint_bbox for c in empt]))

    def t_cnt_bridges(self):
        if not self.gt.observable_defects("solder_bridge") and self.rng.random() < 0.6:
            raise Ambiguous("prefer positive bridge counts")
        n = self.gt.count_defects("solder_bridge")
        ev = self.gt.observable_defects("solder_bridge")
        return QuestionDraft("cnt_bridges", "counting", "How many separate solder bridges (solder shorting adjacent IC pins) are visible?",
                             "integer", n, "numeric_exact", evidence_instances=[d.id for d in ev], evidence_bbox=_union([d.bbox for d in ev]))

    # ---- 4. localization
    def _unique_defect(self):
        obs = self.gt.observable_defects()
        cats = {}
        for d in obs:
            cats.setdefault(d.category, []).append(d)
        uniq = [v[0] for k, v in cats.items() if len(v) == 1 and not self.gt.hidden_defects(k)]
        return self.pick(uniq)

    def t_loc_quadrant(self):
        d = self._unique_defect()
        q = self.gt.region_of(d.centroid)
        return QuestionDraft("loc_quadrant", "localization", f"Which quadrant of the board contains the {DEFECT_PHRASE[d.category]}?",
                             "choice", q, "exact_match", options=list(QUADRANTS), evidence_instances=[d.id], evidence_bbox=d.bbox,
                             tags={"defect_category": d.category})

    def t_loc_bbox_defect(self):
        d = self._unique_defect()
        return QuestionDraft("loc_bbox_defect", "localization",
                             f"Give the bounding box of the {DEFECT_PHRASE[d.category]} in normalized image coordinates [x1, y1, x2, y2] (0..1, origin top-left).",
                             "bbox", self.gt.normalized_bbox(d.bbox), "iou", evidence_instances=[d.id], evidence_bbox=d.bbox,
                             tags={"defect_category": d.category, "iou_threshold": 0.5})

    def t_loc_bbox_comp(self):
        c = self.pick([c for c in self.labelled() if c.area_px > 300])
        return QuestionDraft("loc_bbox_comp", "localization",
                             f"Give the bounding box of the component body mounted at the footprint labelled \"{c.designator}\" in normalized image coordinates [x1, y1, x2, y2].",
                             "bbox", self.gt.normalized_bbox(c.bbox), "iou", evidence_instances=[c.id], evidence_bbox=c.bbox,
                             tags={"iou_threshold": 0.5})

    # ---- 5. orientation
    def t_ori_polarity(self, des: str | None = None):
        if des:
            c = self._by_des(des)
            if c.type not in ("diode", "capacitor") or c.type != c.footprint_type:
                raise Ambiguous("not a polarized two-pad part")
        else:
            cands = [c for c in self.labelled(("diode", "capacitor")) if c.type == c.footprint_type]
            # balance: favour reversed parts when they exist
            rev = [c for c in cands if not self._safe(lambda c=c: self.gt.orientation_correct(c), True)]
            c = self.pick(rev if rev and self.rng.random() < 0.6 else cands)
        ok = self.gt.orientation_correct(c)
        what = "cathode band" if c.type == "diode" else "negative (dark) stripe"
        mark = "the silkscreen cathode bar" if c.type == "diode" else "the side opposite the silkscreen '+' sign"
        return QuestionDraft("ori_polarity", "orientation",
                             f"Is the {DISPLAY_NAME[c.type]} labelled \"{c.designator}\" installed with the correct polarity (its {what} on {mark})?",
                             "yes_no", "yes" if ok else "no", "exact_match", evidence_instances=[c.id], evidence_bbox=_union([c.bbox, c.label_bbox]),
                             tags={"positive": not ok, "params": {"des": c.designator}})

    def t_ori_direction(self):
        c = self.pick([c for c in self.labelled(("diode",)) if c.type == "diode"])
        direction = self.gt.polarity_direction(c)
        return QuestionDraft("ori_direction", "orientation",
                             f"Relative to the centre of the diode labelled \"{c.designator}\", toward which image direction is its cathode band?",
                             "choice", direction, "exact_match", options=["left", "right", "up", "down"], evidence_instances=[c.id], evidence_bbox=c.bbox)

    def t_ori_ic(self):
        c = self.pick([c for c in self.labelled(("ic",)) if c.type == "ic"])
        ok = self.gt.orientation_correct(c)
        return QuestionDraft("ori_ic", "orientation",
                             f"Is the IC labelled \"{c.designator}\" oriented correctly, i.e. is its pin-1 dot at the same corner as the silkscreen pin-1 marker?",
                             "yes_no", "yes" if ok else "no", "exact_match", evidence_instances=[c.id], evidence_bbox=c.bbox, tags={"positive": not ok})

    def t_ori_rotated(self, des: str | None = None):
        c = self._by_des(des) if des else self.pick([c for c in self.labelled(("resistor", "diode")) if c.type == c.footprint_type])
        ok = self.gt.orientation_correct(c)
        return QuestionDraft("ori_rotated", "orientation",
                             f"Is the component at \"{c.designator}\" aligned with its two pads (not rotated across them)?",
                             "yes_no", "yes" if ok else "no", "exact_match", evidence_instances=[c.id], evidence_bbox=c.bbox,
                             tags={"params": {"des": c.designator}})

    def t_seated(self, des: str):
        c = self._by_des(des)
        bad = c.id in {cid for d in self.gt.ann.defects if d.category in ("misaligned_component", "misplaced_component", "rotated_component")
                       for cid in d.affected_component_ids}
        if not self.gt.is_visible(c):
            raise Ambiguous("not visible")
        return QuestionDraft("seated", "orientation",
                             f"Is the component belonging to footprint \"{des}\" seated squarely on its own pads (not shifted, skewed or displaced)?",
                             "yes_no", "no" if bad else "yes", "exact_match", evidence_instances=[c.id], evidence_bbox=c.bbox,
                             tags={"params": {"des": des}})

    def _by_des(self, des: str):
        try:
            c = self.gt.by_designator(des)
        except KeyError:
            raise Ambiguous("designator absent")
        if not self.gt.label_readable(c):
            raise Ambiguous("label unreadable")
        if c.present and not self.gt.is_visible(c):
            raise Ambiguous("component insufficiently visible")
        if not c.present:
            raise Ambiguous("component absent")
        return c

    @staticmethod
    def _safe(fn, default):
        try:
            return fn()
        except Ambiguous:
            return default

    # ---- 6. spatial reasoning
    def _pair(self):
        lab = self.labelled()
        if len(lab) < 2:
            raise Ambiguous("too few")
        return self.rng.sample(lab, 2)

    def t_sp_vertical(self):
        a, b = self._pair()
        rel = self.gt.relation(a, b, "vertical")
        return QuestionDraft("sp_vertical", "spatial_reasoning",
                             f"In the image, is the component labelled \"{a.designator}\" above or below the component labelled \"{b.designator}\"?",
                             "choice", rel, "exact_match", options=["above", "below"], evidence_instances=[a.id, b.id], evidence_bbox=_union([a.bbox, b.bbox]))

    def t_sp_horizontal(self):
        a, b = self._pair()
        rel = self.gt.relation(a, b, "horizontal")
        return QuestionDraft("sp_horizontal", "spatial_reasoning",
                             f"In the image, is the component labelled \"{a.designator}\" to the left or to the right of the component labelled \"{b.designator}\"?",
                             "choice", rel, "exact_match", options=["left", "right"], evidence_instances=[a.id, b.id], evidence_bbox=_union([a.bbox, b.bbox]))

    def t_sp_nearest(self):
        ref = self.pick(self.labelled())
        n = self.gt.nearest(ref, require_label=True)
        return QuestionDraft("sp_nearest", "spatial_reasoning",
                             f"Which labelled component is nearest to \"{ref.designator}\" (centre-to-centre)? Answer with its silkscreen label.",
                             "label", n.designator, "exact_match", evidence_instances=[ref.id, n.id], evidence_bbox=_union([ref.bbox, n.bbox]))

    def t_sp_between(self):
        lab = self.labelled()
        pairs = [(a, b) for i, a in enumerate(lab) for b in lab[i + 1:]]
        self.rng.shuffle(pairs)
        for a, b in pairs[:60]:
            try:
                c = self.gt.between(a, b)
            except Ambiguous:
                continue
            if not (c.on_footprint and self.gt.label_readable(c)):
                continue
            return QuestionDraft("sp_between", "spatial_reasoning",
                                 f"Which component lies on the straight line between \"{a.designator}\" and \"{b.designator}\"? Answer with its silkscreen label.",
                                 "label", c.designator, "exact_match", evidence_instances=[a.id, b.id, c.id],
                                 evidence_bbox=_union([a.bbox, b.bbox, c.bbox]), reasoning_steps=2)
        raise Ambiguous("no between triple")

    # ---- 7. comparative reasoning
    def t_cmp_halves(self):
        t = self.pick(["resistor", "capacitor", "diode", "transistor"])
        l, r = self.gt.count_components(t, half="left"), self.gt.count_components(t, half="right")
        if l == r:
            raise Ambiguous("tie")
        return QuestionDraft("cmp_halves", "comparative_reasoning",
                             f"Which half of the board, left or right, contains more {PLURAL[t]}?",
                             "choice", "left" if l > r else "right", "exact_match", options=["left", "right"], reasoning_steps=2,
                             tags={"left": l, "right": r})

    def t_cmp_difference(self):
        t = self.pick(["resistor", "capacitor", "diode", "transistor"])
        l, r = self.gt.count_components(t, half="left"), self.gt.count_components(t, half="right")
        return QuestionDraft("cmp_difference", "comparative_reasoning",
                             f"How many more {PLURAL[t]} are in the left half of the board than in the right half? Give a negative number if there are fewer.",
                             "integer", l - r, "numeric_exact", reasoning_steps=2, tags={"left": l, "right": r})

    def t_cmp_defect_quadrant(self):
        if self.gt.hidden_defects():
            raise Ambiguous("hidden defects")
        counts = {q: 0 for q in QUADRANTS}
        for d in self.gt.observable_defects():
            counts[self.gt.region_of(d.centroid)] += 1
        best = sorted(counts.items(), key=lambda kv: -kv[1])
        if best[0][1] == 0 or best[0][1] == best[1][1]:
            raise Ambiguous("no unique max")
        return QuestionDraft("cmp_defect_quadrant", "comparative_reasoning",
                             "Which quadrant of the board contains the greatest number of visible defects?",
                             "choice", best[0][0], "exact_match", options=list(QUADRANTS), reasoning_steps=2,
                             evidence_instances=[d.id for d in self.gt.observable_defects()])

    def t_cmp_types(self):
        a, b = self.rng.sample(["resistor", "capacitor", "diode", "transistor"], 2)
        na, nb = self.gt.count_components(a), self.gt.count_components(b)
        ans = a if na > nb else (b if nb > na else "equal")
        return QuestionDraft("cmp_types", "comparative_reasoning",
                             f"Are there more {PLURAL[a]} or more {PLURAL[b]} on this board? Answer '{a}', '{b}' or 'equal'.",
                             "choice", ans, "exact_match", options=[a, b, "equal"], reasoning_steps=2, tags={a: na, b: nb})

    # ---- 8. multi-step reasoning
    def t_ms_count_defect(self):
        t = self.pick(["resistor", "capacitor", "diode"])
        half = self.pick(["lower", "upper"])
        cnt = self.gt.count_components(t, half=half)
        bad = self.gt.assembly_defect_components()
        if any(not d.observable for d in self.gt.ann.defects if d.group == "assembly"):
            raise Ambiguous("hidden assembly defect")
        sel = [c for c in self.gt.ann.components if c.present and c.type == t and self.gt.is_visible(c) and self.gt.in_half(c.centroid, half)]
        anybad = any(c.id in bad for c in sel)
        return QuestionDraft("ms_count_defect", "multi_step_reasoning",
                             f"Count the {PLURAL[t]} in the {half} half of the board, then state whether any of those has an assembly problem (misaligned, misplaced, rotated, reversed, or wrong part).",
                             "structured", {"count": cnt, "any_assembly_defect": "yes" if anybad else "no"}, "structured_exact",
                             answer_schema={"count": "integer", "any_assembly_defect": "yes|no"}, evidence_instances=[c.id for c in sel],
                             reasoning_steps=3)

    def t_ms_missing(self):
        empt = self.gt.empty_footprints()
        if len(empt) != 1:
            raise Ambiguous("need exactly one empty footprint")
        c = empt[0]
        if not self.gt.label_readable(c):
            raise Ambiguous("label unreadable")
        q = self.gt.region_of(c.footprint_centroid)
        return QuestionDraft("ms_missing", "multi_step_reasoning",
                             "Exactly one labelled footprint on this board has no component seated on it. Based on its silkscreen label prefix (R, C, D, U, J, Q, L), what component type belongs there, and in which quadrant is that footprint?",
                             "structured", {"component_type": c.footprint_type, "quadrant": q}, "structured_exact",
                             answer_schema={"component_type": "|".join(TYPE_OPTIONS), "quadrant": "|".join(QUADRANTS)},
                             evidence_instances=[c.id], evidence_bbox=c.footprint_bbox, reasoning_steps=3)

    def t_ms_constraints(self):
        ok = self.gt.placement_constraints_satisfied()
        return QuestionDraft("ms_constraints", "multi_step_reasoning",
                             "Check the whole board: does every labelled footprint hold a component of the type its label prefix indicates, seated squarely on its pads with correct polarity/pin-1 orientation, with no empty footprints and no stray extra parts?",
                             "yes_no", "yes" if ok else "no", "exact_match", reasoning_steps=3, tags={"positive": not ok})

    def t_ms_density(self):
        q = self.gt.dominant_quadrant()
        assembly = [d for d in self.gt.ann.defects if d.group == "assembly"]
        if any(not d.observable for d in assembly):
            raise Ambiguous("hidden")
        has = False
        for d in assembly:
            if self.gt.region_of(d.centroid) == q:
                has = True
        return QuestionDraft("ms_density", "multi_step_reasoning",
                             "Which quadrant of the board has the most components, and does that quadrant contain any assembly anomaly (missing, extra, misplaced, misaligned, rotated, reversed or wrong component)?",
                             "structured", {"quadrant": q, "has_assembly_anomaly": "yes" if has else "no"}, "structured_exact",
                             answer_schema={"quadrant": "|".join(QUADRANTS), "has_assembly_anomaly": "yes|no"}, reasoning_steps=3)

    # ================================================================ orchestration
    TEMPLATES: dict[str, list[str]] = {
        "object_recognition": ["t_rec_label", "t_rec_point", "t_rec_near_ic"],
        "defect_detection": ["t_det_any", "t_det_category", "t_det_type_region"],
        "counting": ["t_cnt_type", "t_cnt_half", "t_cnt_empty", "t_cnt_bridges"],
        "localization": ["t_loc_quadrant", "t_loc_bbox_defect", "t_loc_bbox_comp"],
        "orientation": ["t_ori_polarity", "t_ori_direction", "t_ori_ic", "t_ori_rotated"],
        "spatial_reasoning": ["t_sp_vertical", "t_sp_horizontal", "t_sp_nearest", "t_sp_between"],
        "comparative_reasoning": ["t_cmp_halves", "t_cmp_difference", "t_cmp_defect_quadrant", "t_cmp_types"],
        "multi_step_reasoning": ["t_ms_count_defect", "t_ms_missing", "t_ms_constraints", "t_ms_density"],
    }
    ROBUSTNESS_TEMPLATES = ["t_cnt_type", "t_det_any", "t_det_category", "t_rec_label", "t_ori_polarity", "t_cnt_empty"]

    def run_template(self, name: str, params: dict | None = None) -> QuestionDraft | None:
        fn: Callable[..., QuestionDraft] = getattr(self, name)
        for _ in range(1 if params else 4):  # a few re-draws of random targets
            try:
                q = fn(**(params or {}))
                problem = validate_draft(q, self.gt)
                if problem:
                    raise Ambiguous(problem)
                return q
            except Ambiguous as e:
                key = f"{name}:{str(e)[:40]}"
                self.rejections[key] = self.rejections.get(key, 0) + 1
            except (KeyError, IndexError, ValueError) as e:
                self.rejections[f"{name}:error:{type(e).__name__}"] = self.rejections.get(f"{name}:error:{type(e).__name__}", 0) + 1
        return None

    def generate(self, n: int, capability_offset: int = 0, capabilities: list[str] | None = None) -> list[QuestionDraft]:
        caps = list(capabilities or CAPABILITIES)
        caps = caps[capability_offset % len(caps):] + caps[: capability_offset % len(caps)]
        out: list[QuestionDraft] = []
        seen_text: set[str] = set()
        rounds = 0
        while len(out) < n and rounds < 4:
            rounds += 1
            for cap in caps:
                if len(out) >= n:
                    break
                names = list(self.TEMPLATES[cap])
                self.rng.shuffle(names)
                for name in names:
                    q = self.run_template(name)
                    if q and q.question_text not in seen_text:
                        seen_text.add(q.question_text)
                        out.append(q)
                        break
        return out


HALF_CHOICES = ["upper", "lower", "left", "right"]


def validate_draft(q: QuestionDraft, gt: GroundTruth) -> str | None:
    """Generic answerability / quality checks applied to every question."""
    W, H = gt.ann.width, gt.ann.height
    if q.answer_type not in ("integer", "yes_no", "choice", "label", "bbox", "structured"):
        return "bad answer type"
    if q.gold_answer is None:
        return "missing gold"
    if q.answer_type == "choice" and q.gold_answer not in (q.options or []):
        return "gold not in options"
    if q.evidence_bbox is not None:
        b = q.evidence_bbox
        if not (0 <= b[0] < b[2] <= W and 0 <= b[1] < b[3] <= H):
            return "evidence bbox out of image"
    if q.answer_type == "bbox":
        b = q.gold_answer
        if not (0 <= b[0] < b[2] <= 1 and 0 <= b[1] < b[3] <= 1):
            return "gold bbox invalid"
    for iid in q.evidence_instances:
        if iid in gt.comp:
            c = gt.comp[iid]
            if c.present and c.visible_fraction < gt.cfg.min_visible_fraction:
                return "evidence component insufficiently visible"
        elif iid in gt.defect:
            if not gt.defect[iid].observable:
                return "evidence defect not observable"
    # answer leakage: the gold value must not be stated in the question text (outside option lists)
    if q.answer_type in ("choice", "label"):
        txt = q.question_text.lower()
        gold = str(q.gold_answer).lower()
        if q.template_id not in ("cmp_types", "sp_vertical", "sp_horizontal", "ori_direction", "cmp_halves") and \
                (f" {gold} " in f" {txt} " or f"\"{gold}\"" in txt):
            return "answer leaked in question"
    return None


TEMPLATE_VERSION = QUESTION_TEMPLATE_VERSION
