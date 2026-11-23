"""Pure (DB-free) generation pipeline: scene -> defects -> render -> ground truth -> questions.

Kept separate from persistence so tests can exercise determinism and correctness directly.
"""
from __future__ import annotations

import copy
import hashlib
import random
from dataclasses import dataclass, field

from app.ground_truth.engine import Ambiguous, GroundTruth, GTConfig
from app.question_generation.difficulty import difficulty_level, visual_difficulty
from app.question_generation.generator import QuestionDraft, QuestionGenerator
from app.schemas.scene import SceneSpec
from app.synthetic_generator.defects.injector import (
    inj_extra, inj_misaligned, inj_missing, inj_reversed, inj_solder_bridge, inject_defects, make_context,
)
from app.synthetic_generator.renderers.pil_renderer import RenderResult
from app.synthetic_generator.scene_graph.builder import build_layout, sample_appearance, sample_occluder

DIFFICULTY_PROFILE = {
    "easy": {"density": "low", "level": 0.05, "defects": (1, 1)},
    "medium": {"density": "medium", "level": 0.30, "defects": (1, 2)},
    "hard": {"density": "high", "level": 0.70, "defects": (2, 4)},
    "expert": {"density": "high", "level": 0.55, "defects": (2, 4)},
}


def derive_seed(*parts) -> int:
    h = hashlib.sha256(":".join(str(p) for p in parts).encode()).hexdigest()
    return int(h[:12], 16)


@dataclass
class GeneratedSample:
    scene: SceneSpec
    render: RenderResult
    gt: GroundTruth
    questions: list[QuestionDraft]
    rejections: dict
    difficulty: str
    visual_difficulty: float
    set_kind: str = "standard"
    pair_id: str | None = None
    pair_role: str | None = None
    pair_keys: dict = field(default_factory=dict)   # question index -> pair key


def annotate_questions(drafts: list[QuestionDraft], gt: GroundTruth) -> list[tuple[QuestionDraft, str, float]]:
    out = []
    for q in drafts:
        areas = []
        for iid in q.evidence_instances:
            if iid in gt.comp and gt.comp[iid].area_px:
                areas.append(gt.comp[iid].area_px)
            elif iid in gt.defect and gt.defect[iid].area_px:
                areas.append(gt.defect[iid].area_px)
        v = visual_difficulty(gt.ann.quality_metrics, min(areas) if areas else None)
        level, score = difficulty_level(v, q.reasoning_steps)
        out.append((q, level, score))
    return out


def build_base_scene(seed: int, board_id: str, design_id: str, difficulty: str, cfg, renderer) -> SceneSpec:
    prof = DIFFICULTY_PROFILE[difficulty]
    density = prof["density"] if cfg.component_density == "auto" else cfg.component_density
    rng = random.Random(seed)
    scene = build_layout(seed, board_id, design_id, density, cfg.resolution, cfg.resolution, allow_dark_board=difficulty in ("hard", "expert"))
    scene.difficulty_target = difficulty  # type: ignore[assignment]
    level = min(1.0, prof["level"] * (cfg.perturbation_level / 0.5))
    sample_appearance(scene, rng, level)
    return scene


def make_standard_sample(cfg, index: int, renderer) -> GeneratedSample:
    seed = derive_seed(cfg.seed, "board", index)
    rng = random.Random(seed)
    diffs, weights = zip(*cfg.difficulty_distribution.items())
    difficulty = rng.choices(diffs, weights=weights)[0]
    board_id = f"PCB_{index:05d}"
    scene = build_base_scene(seed, board_id, f"design_{index:05d}", difficulty, cfg, renderer)
    if rng.random() < cfg.defect_rate and cfg.defect_types:
        lo, hi = DIFFICULTY_PROFILE[difficulty]["defects"]
        n = rng.randint(lo, min(hi, cfg.max_defects_per_board))
        inject_defects(scene, rng, n, cfg.defect_types)
    return finish_sample(scene, renderer, cfg, rng, cfg.questions_per_image, index, difficulty)


def finish_sample(scene: SceneSpec, renderer, cfg, rng: random.Random, n_questions: int, offset: int, difficulty: str,
                  templates: list[tuple[str, dict]] | None = None) -> GeneratedSample:
    render = renderer.render(scene)
    gt = GroundTruth(scene, render.annotations, GTConfig(min_visible_fraction=cfg.min_visible_fraction))
    qg = QuestionGenerator(gt, random.Random(derive_seed(scene.seed, scene.variant, "questions")))
    if templates is None:
        drafts = qg.generate(n_questions, capability_offset=offset, capabilities=cfg.capabilities)
    else:
        drafts = []
        for name, params in templates:
            q = qg.run_template(name, params)
            drafts.append(q)  # may be None -> caller handles
    v = visual_difficulty(render.annotations.quality_metrics)
    level, _ = difficulty_level(v, 1)
    return GeneratedSample(scene, render, gt, drafts, qg.rejections, level, v)


# ------------------------------------------------------------------ counterfactual pairs
CF_KINDS = ["diode_polarity", "missing_resistor", "solder_bridge", "capacitor_count", "shifted_placement"]


def make_counterfactual_pair(cfg, j: int, renderer, max_tries: int = 8) -> tuple[GeneratedSample, GeneratedSample] | None:
    kind = CF_KINDS[j % len(CF_KINDS)]
    for attempt in range(max_tries):
        seed = derive_seed(cfg.seed, "cf", j, attempt)
        rng = random.Random(seed)
        pair_id = f"CF_{j:03d}"
        base = build_layout(seed, f"{pair_id}_A", f"cf_design_{j:03d}", "medium", cfg.resolution, cfg.resolution)
        sample_appearance(base, rng, 0.15)
        base.occluders = []
        base.variant = "cf_A"
        B = copy.deepcopy(base)
        B.board_id, B.variant = f"{pair_id}_B", "cf_B"
        ctx = make_context(B, rng)
        target = None
        if kind == "diode_polarity":
            ds = [c for c in B.components if c.type == "diode"]
            if not ds:
                continue
            target = ds[0]
            d = inj_reversed(ctx, forced=target)
            templates = [("t_ori_polarity", {"des": target.designator})]
        elif kind == "missing_resistor":
            rs = [c for c in B.components if c.type == "resistor"]
            if not rs:
                continue
            target = rs[0]
            d = inj_missing(ctx, forced=target)
            templates = [("t_cnt_type", {"t": "resistor"}), ("t_cnt_empty", {})]
        elif kind == "solder_bridge":
            d = inj_solder_bridge(ctx)
            templates = [("t_det_category", {"cat": "solder_bridge"}), ("t_cnt_bridges", {})]
        elif kind == "capacitor_count":
            d = inj_extra(ctx, ctype="capacitor")
            templates = [("t_cnt_type", {"t": "capacitor"})]
        else:
            d = inj_misaligned(ctx)
            if d is not None:
                target = B.component(d.affected_component_ids[0])
                templates = [("t_seated", {"des": target.designator}), ("t_ms_constraints", {})]
        if d is None:
            continue
        sa = finish_sample(base, renderer, cfg, rng, 0, 0, "medium", templates)
        sb = finish_sample(B, renderer, cfg, rng, 0, 0, "medium", templates)
        if any(q is None for q in sa.questions + sb.questions):
            continue
        if not all(dd.observable for dd in sb.render.annotations.defects):
            continue
        changed = [qa.gold_answer != qb.gold_answer for qa, qb in zip(sa.questions, sb.questions)]
        if not all(changed):
            continue  # counterfactual must change every paired answer
        for s, role in ((sa, "A_original"), (sb, "B_counterfactual")):
            s.set_kind, s.pair_id, s.pair_role = "counterfactual", pair_id, role
            for i, q in enumerate(s.questions):
                s.pair_keys[i] = f"{pair_id}:{kind}:{q.template_id}"
                q.tags = {**q.tags, "counterfactual_kind": kind, "expected_change": True}
        return sa, sb
    return None


# ------------------------------------------------------------------ robustness variants
ROBUST_CONDITIONS = ["original", "low_light", "high_glare", "blurred", "rotated", "noisy", "low_resolution", "occluded"]


def apply_condition(scene: SceneSpec, cond: str, rng: random.Random) -> None:
    L, C, Q = scene.lighting, scene.camera, scene.quality
    if cond == "low_light":
        L.intensity, L.gradient = 0.42, 0.25
    elif cond == "high_glare":
        L.glare_strength, L.glare_radius, L.glare_x, L.glare_y = 0.8, 0.22, rng.uniform(0.35, 0.65), rng.uniform(0.35, 0.65)
    elif cond == "blurred":
        Q.blur_sigma = 2.2
    elif cond == "rotated":
        C.rotation_deg = 12.0
        C.scale = 0.93
    elif cond == "noisy":
        Q.noise_std = 18.0
    elif cond == "low_resolution":
        Q.downscale = 0.42
    elif cond == "occluded":
        scene.occluders = [sample_occluder(rng, scene.canvas_width, scene.canvas_height)]


def make_robustness_set(cfg, b: int, renderer, max_tries: int = 6) -> list[GeneratedSample]:
    from app.question_generation.generator import QuestionGenerator as QG
    for attempt in range(max_tries):
        seed = derive_seed(cfg.seed, "robust", b, attempt)
        rng = random.Random(seed)
        gid = f"RB_{b:03d}"
        base = build_layout(seed, f"{gid}_original", f"robust_design_{b:03d}", "medium", cfg.resolution, cfg.resolution)
        sample_appearance(base, rng, 0.0)
        base.occluders = []
        base.quality.blur_sigma = 0.0
        base.quality.noise_std = 0.0
        base.quality.downscale = 1.0
        base.lighting.glare_strength = 0.0
        base.camera.rotation_deg = 0.0
        base.camera.corner_jitter = [(0, 0)] * 4
        inject_defects(base, rng, rng.randint(1, 2), [t for t in cfg.defect_types if t not in ("solder_contamination",)] or cfg.defect_types)
        base.variant = "original"
        orig = finish_sample(base, renderer, cfg, rng, 0, 0, "medium", [])
        qg = QG(orig.gt, random.Random(seed))
        drafts = []
        for name in QG.ROBUSTNESS_TEMPLATES:
            q = qg.run_template(name)
            if q is not None:
                drafts.append((name, q))
        if len(drafts) < 4:
            continue
        templates = [(name, q.tags.get("params", {})) for name, q in drafts]
        orig.questions = [q for _, q in drafts]
        out = [orig]
        ok = True
        for cond in ROBUST_CONDITIONS[1:]:
            sc = copy.deepcopy(base)
            sc.variant, sc.board_id = cond, f"{gid}_{cond}"
            apply_condition(sc, cond, random.Random(derive_seed(seed, cond)))
            s = finish_sample(sc, renderer, cfg, rng, 0, 0, "medium", templates)
            kept = sum(q is not None for q in s.questions)
            if kept < 0.5 * len(templates):
                ok = False  # variant destroyed required evidence -> reject this robustness board
                break
            out.append(s)
        if not ok:
            continue
        for s in out:
            s.set_kind, s.pair_id, s.pair_role = "robustness", gid, s.scene.variant
            for i, q in enumerate(s.questions):
                if q is not None:
                    s.pair_keys[i] = f"{gid}:{templates[i][0]}:{sorted(templates[i][1].items())}"
            s.questions = [q for q in s.questions]
        return out
    return []
