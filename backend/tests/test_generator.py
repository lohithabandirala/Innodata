import hashlib
import random

import numpy as np
import pytest

from app.schemas.scene import DEFECT_TYPES
from app.synthetic_generator.defects.injector import INJECTORS, InjectionContext
from app.synthetic_generator.renderers.pil_renderer import PillowRenderer
from app.synthetic_generator.scene_graph.builder import build_layout, sample_appearance


def _clean_scene(seed, density="medium"):
    s = build_layout(seed, f"T{seed}", "D", density)
    sample_appearance(s, random.Random(seed), 0.0)
    s.occluders = []
    return s


def test_same_seed_same_scene_and_pixels(renderer):
    a, b = _clean_scene(5), _clean_scene(5)
    assert a.model_dump_json() == b.model_dump_json()
    ra, rb = renderer.render(a), renderer.render(b)
    assert hashlib.sha256(ra.image.tobytes()).hexdigest() == hashlib.sha256(rb.image.tobytes()).hexdigest()
    assert np.array_equal(ra.instance_mask, rb.instance_mask)


def test_different_seed_different_scene():
    assert _clean_scene(1).model_dump_json() != _clean_scene(2).model_dump_json()


def test_scene_has_required_fields():
    s = _clean_scene(3)
    assert s.board_id and s.generator_version and s.seed == 3
    assert s.components and all(c.id and c.type and c.pads for c in s.components)
    assert {c.type for c in s.components} >= {"ic", "connector"}


def test_bboxes_inside_image_and_masks_match(samples):
    for gs in samples:
        ann = gs.render.annotations
        W, H = ann.width, ann.height
        inst = gs.render.instance_mask
        for c in ann.components:
            if c.bbox is None:
                continue
            x1, y1, x2, y2 = c.bbox
            assert 0 <= x1 < x2 <= W and 0 <= y1 < y2 <= H
            m = inst == c.mask_value
            assert int(m.sum()) == c.area_px, "instance mask must correspond to the annotated body"
            ys, xs = np.nonzero(m)
            assert [xs.min(), ys.min(), xs.max() + 1, ys.max() + 1] == [int(v) for v in c.bbox]


def test_annotations_follow_camera_transform(renderer):
    s = _clean_scene(11)
    s.camera.rotation_deg = 9.0
    s.camera.corner_jitter = [(20, -10), (-15, 12), (10, 18), (-12, -20)]
    r = renderer.render(s)
    Hm = np.array(r.annotations.homography)
    for c, a in zip(s.components, r.annotations.components):
        px, py = PillowRenderer.warp_point(Hm, c.x, c.y)
        x1, y1, x2, y2 = a.bbox
        assert x1 - 1 <= px <= x2 + 1 and y1 - 1 <= py <= y2 + 1


def test_masks_change_with_image_under_occlusion(renderer):
    s = _clean_scene(12)
    c = s.components[0]
    from app.schemas.scene import OccluderSpec
    s.occluders = [OccluderSpec(kind="sticker", polygon=[(c.x - 200, c.y - 200), (c.x + 200, c.y - 200), (c.x + 200, c.y + 200), (c.x - 200, c.y + 200)],
                                color_rgb=(230, 210, 60))]
    r = renderer.render(s)
    a = r.annotations.components[0]
    assert a.visible_fraction < 0.05  # fully covered by the occluder in image space


@pytest.mark.parametrize("category", list(DEFECT_TYPES))
def test_each_defect_category_is_rendered_and_observable(category, renderer):
    ok = 0
    for seed in range(20, 32):
        s = _clean_scene(seed, "medium")
        ctx = InjectionContext(s, random.Random(seed))
        d = INJECTORS[category](ctx)
        if d is None:
            continue
        r = renderer.render(s)
        da = r.annotations.defects[0]
        if da.observable:
            ok += 1
            # the defect mask actually contains pixels in the rendered image
            assert int((r.defect_mask == da.mask_value).sum()) == da.area_px > 0
        if ok >= 2:
            break
    assert ok >= 2, f"{category} could not be rendered observably"


def test_missing_component_leaves_empty_footprint(renderer):
    s = _clean_scene(40)
    ctx = InjectionContext(s, random.Random(1))
    d = INJECTORS["missing_component"](ctx)
    r = renderer.render(s)
    a = next(c for c in r.annotations.components if c.id == d.affected_component_ids[0])
    assert a.present is False and a.area_px == 0
    assert a.footprint_visible_fraction > 0.9 and a.label_visible_fraction > 0.9
    comp = s.component(a.id)
    assert all(p.solder == "paste" for p in comp.pads)


def test_solder_bridge_connects_separate_pads(renderer):
    for seed in range(50, 60):
        s = _clean_scene(seed)
        ctx = InjectionContext(s, random.Random(seed))
        d = INJECTORS["solder_bridge"](ctx)
        if d:
            break
    comp = s.component(d.affected_component_ids[0])
    idx = d.geometry["pad_indices"]
    assert len(idx) >= 2
    r = renderer.render(s)
    m = r.defect_mask == 1
    Hm = np.array(r.annotations.homography)
    for i in idx:  # every bridged pad centre is covered by the bridge mask
        px, py = PillowRenderer.warp_point(Hm, comp.pads[i].cx, comp.pads[i].cy)
        assert m[int(round(py)), int(round(px))]


def test_normal_boards_have_no_defects(renderer):
    from app.dataset_management.pipeline import make_standard_sample
    from app.schemas.dataset import GenerationConfig
    cfg = GenerationConfig(image_count=3, defect_rate=0.0, counterfactual_pairs=0, robustness_boards=0)
    gs = make_standard_sample(cfg, 0, renderer)
    assert gs.scene.defects == [] and gs.render.annotations.defects == []
    assert int(gs.render.defect_mask.max()) == 0


def test_no_conflicting_assembly_defects_on_one_component(samples):
    for gs in samples:
        seen = {}
        for d in gs.scene.defects:
            for cid in d.affected_component_ids:
                assert cid not in seen, f"{cid} carries both {seen[cid]} and {d.category}"
                seen[cid] = d.category
