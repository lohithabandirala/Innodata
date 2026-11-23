"""Difficulty is computed from measured visual properties + reasoning depth, not assigned arbitrarily."""
from __future__ import annotations


def visual_difficulty(qm: dict, evidence_area_px: int | None = None) -> float:
    comps = qm.get("component_count", 10)
    density = min(1.0, max(0.0, (comps - 8) / 24))
    blur = min(1.0, qm.get("blur_sigma", 0) / 2.0)
    noise = min(1.0, qm.get("noise_std", 0) / 10.0)
    glare = min(1.0, qm.get("glare_strength", 0) / 0.5)
    persp = min(1.0, qm.get("perspective", 0) / 0.03 + abs(qm.get("camera_rotation_deg", 0)) / 12)
    lowres = min(1.0, (1 - qm.get("downscale", 1.0)) / 0.45)
    occl = min(1.0, qm.get("occluded_fraction", 0) / 0.02)
    small = 0.0
    if evidence_area_px is not None and evidence_area_px > 0:
        small = min(1.0, max(0.0, (600 - evidence_area_px) / 500))
    return round(0.22 * density + 0.14 * blur + 0.10 * noise + 0.12 * glare + 0.10 * persp + 0.10 * lowres
                 + 0.07 * occl + 0.15 * small, 4)


def difficulty_level(visual: float, reasoning_steps: int) -> tuple[str, float]:
    """Easy/medium/hard thresholds on measured visual difficulty (+ reasoning depth).

    Expert = multi-step (>=3 reasoning steps) on a visually non-trivial image, or a very hard
    combined score. Thresholds were set on the default demo distribution and are documented in
    docs/METHODOLOGY.md; they are a policy, not a universal constant.
    """
    score = visual + 0.20 * (reasoning_steps - 1)
    if (reasoning_steps >= 3 and visual >= 0.15) or score >= 0.55:
        level = "expert"
    elif score < 0.14:
        level = "easy"
    elif score < 0.28:
        level = "medium"
    else:
        level = "hard"
    return level, round(score, 4)
