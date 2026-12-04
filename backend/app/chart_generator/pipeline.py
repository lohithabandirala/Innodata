"""Pure (DB-free) chart pipeline: spec -> render -> ground truth -> validated questions."""
from __future__ import annotations

import copy
import random
from dataclasses import dataclass, field

from app.chart_generator.builder import sample_chart_spec
from app.chart_generator.config import chart_config
from app.chart_generator.ground_truth import ChartGroundTruth
from app.chart_generator.questions import ChartQuestionGenerator, chart_visual_difficulty
from app.chart_generator.renderer import ChartRenderResult, render_chart
from app.chart_generator.spec import ChartQuality, ChartSpec
from app.question_generation.difficulty import difficulty_level
from app.question_generation.generator import QuestionDraft

ROBUST_CONDITIONS = ["original", "jpeg", "noise", "blur", "low_resolution"]


def _derive_seed(*parts) -> int:
    from app.dataset_management.pipeline import derive_seed
    return derive_seed(*parts)


@dataclass
class ChartSample:
    spec: ChartSpec
    render: ChartRenderResult
    gt: ChartGroundTruth
    questions: list[QuestionDraft]
    rejections: dict
    difficulty: str
    visual_difficulty: float
    set_kind: str = "standard"
    pair_id: str | None = None
    pair_role: str | None = None
    pair_keys: dict = field(default_factory=dict)

    @property
    def sample_key(self) -> str:
        return self.spec.chart_id


def finish_chart(spec: ChartSpec, n_questions: int, templates: list[str] | None = None, ccfg: dict | None = None) -> ChartSample:
    ccfg = ccfg or chart_config()
    render = render_chart(spec)
    gt = ChartGroundTruth(spec, render.annotations, ccfg["validation"])
    qg = ChartQuestionGenerator(gt, random.Random(_derive_seed(spec.seed, spec.variant, "chart_questions")))
    drafts = qg.generate(n_questions, templates) if n_questions else []
    v = chart_visual_difficulty(spec)
    level, _ = difficulty_level(v, 1)
    return ChartSample(spec, render, gt, drafts, qg.rejections, level, v)


def make_chart_sample(cfg, index: int, ccfg: dict | None = None) -> ChartSample:
    ccfg = ccfg or chart_config()
    seed = _derive_seed(cfg.seed, "chart", index)
    rng = random.Random(seed)
    diffs, weights = zip(*cfg.difficulty_distribution.items())
    difficulty = rng.choices(diffs, weights=weights)[0]
    types = cfg.chart.chart_types
    ctype = types[index % len(types)]
    spec = sample_chart_spec(seed, f"CHART_{index:05d}", f"chart_design_{index:05d}", difficulty, ctype, ccfg)
    return finish_chart(spec, cfg.chart.questions_per_image or cfg.questions_per_image, cfg.chart.templates, ccfg)


def apply_chart_condition(spec: ChartSpec, cond: str) -> None:
    q = ChartQuality()
    if cond == "jpeg":
        q.jpeg_quality = 12
    elif cond == "noise":
        q.noise_std = 14.0
    elif cond == "blur":
        q.blur_sigma = 1.6
    elif cond == "low_resolution":
        q.downscale = 0.4
    spec.quality = q


def make_chart_robustness_set(cfg, b: int, ccfg: dict | None = None, max_tries: int = 6) -> list[ChartSample]:
    """One clean chart + 4 degraded renders of the identical spec. Questions (and gold answers) are identical
    across conditions because they depend only on the spec; accuracy retention measures robustness."""
    ccfg = ccfg or chart_config()
    types = cfg.chart.chart_types
    n_q = cfg.chart.questions_per_image or cfg.questions_per_image
    for attempt in range(max_tries):
        seed = _derive_seed(cfg.seed, "chart_robust", b, attempt)
        gid = f"CRB_{b:03d}"
        base = sample_chart_spec(seed, f"{gid}_original", f"chart_robust_design_{b:03d}", "medium", types[b % len(types)], ccfg)
        base.quality = ChartQuality()
        base.variant = "original"
        orig = finish_chart(base, max(4, n_q), cfg.chart.templates, ccfg)
        if len(orig.questions) < 3:
            continue
        out = [orig]
        for cond in ROBUST_CONDITIONS[1:]:
            sp = copy.deepcopy(base)
            sp.variant, sp.chart_id = cond, f"{gid}_{cond}"
            apply_chart_condition(sp, cond)
            s = finish_chart(sp, 0, None, ccfg)
            s.questions = [copy.deepcopy(q) for q in orig.questions]
            s.difficulty, s.visual_difficulty = difficulty_level(chart_visual_difficulty(sp), 1)[0], chart_visual_difficulty(sp)
            out.append(s)
        for s in out:
            s.set_kind, s.pair_id, s.pair_role = "robustness", gid, s.spec.variant
            for i, q in enumerate(s.questions):
                s.pair_keys[i] = f"{gid}:{q.template_id}:{i}"
        return out
    return []
