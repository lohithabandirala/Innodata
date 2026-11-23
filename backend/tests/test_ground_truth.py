import random

import pytest

from app.ground_truth.engine import Ambiguous, GroundTruth, GTConfig, iou
from app.schemas.scene import ComponentAnnotation, RenderAnnotations
from app.synthetic_generator.defects.injector import INJECTORS, InjectionContext
from app.synthetic_generator.scene_graph.builder import build_layout, sample_appearance


def _gt(seed=7, inject=None, renderer=None):
    s = build_layout(seed, "G", "D", "medium")
    sample_appearance(s, random.Random(seed), 0.0)
    s.occluders = []
    if inject:
        assert INJECTORS[inject](InjectionContext(s, random.Random(seed))) is not None
    r = renderer.render(s)
    return s, GroundTruth(s, r.annotations)


def test_counts_match_scene_spec(renderer):
    s, gt = _gt(renderer=renderer)
    for t in ("resistor", "capacitor", "diode", "ic"):
        assert gt.count_components(t) == sum(1 for c in s.components if c.type == t and c.present)


def test_missing_component_reduces_count(renderer):
    s0, gt0 = _gt(21, renderer=renderer)
    s1, gt1 = _gt(21, "missing_component", renderer)
    missing = next(c for c in s1.components if not c.present)
    assert gt1.count_components(missing.type) == gt0.count_components(missing.type) - 1
    assert len(gt1.empty_footprints()) == 1


def test_reversed_polarity_detected(renderer):
    s, gt = _gt(23, "reversed_polarity", renderer)
    d = s.defects[0]
    c = gt.comp[d.affected_component_ids[0]]
    assert gt.orientation_correct(c) is False
    others = [x for x in gt.ann.components if x.type == "diode" and x.id != c.id and gt.is_visible(x)]
    assert all(gt.orientation_correct(x) for x in others)


def test_rotated_nonpolar_detected(renderer):
    s, gt = _gt(24, "rotated_component", renderer)
    c = gt.comp[s.defects[0].affected_component_ids[0]]
    assert gt.orientation_correct(c) is False


def _fake_ann(points):
    comps = [ComponentAnnotation(id=f"c{i}", designator=f"R{i}", type="resistor", footprint_type="resistor", present=True, on_footprint=True,
                                 polarized=False, expected_rotation=0, actual_rotation=0, bbox=[x - 5, y - 5, x + 5, y + 5], centroid=(x, y),
                                 area_px=100, visible_fraction=1.0, label_visible_fraction=1.0, label_height_px=12) for i, (x, y) in enumerate(points)]
    return RenderAnnotations(board_id="F", width=1000, height=1000, homography=[[1, 0, 0], [0, 1, 0], [0, 0, 1]],
                             board_polygon=[(0, 0), (1000, 0), (1000, 1000), (0, 1000)], components=comps, defects=[])


class _S:  # minimal scene stand-in
    pass


def test_spatial_relations_and_ambiguity():
    gt = GroundTruth(_S(), _fake_ann([(100, 100), (300, 400), (310, 105)]), GTConfig())
    a, b, c = gt.ann.components
    assert gt.relation(a, b, "vertical") == "above"
    assert gt.relation(b, a, "horizontal") == "right"
    with pytest.raises(Ambiguous):
        gt.relation(a, c, "vertical")  # 5 px apart vertically -> ambiguous


def test_region_margin_rejects_boundary_points():
    gt = GroundTruth(_S(), _fake_ann([(100, 100)]), GTConfig())
    assert gt.region_of((200, 200)) == "upper_left"
    assert gt.region_of((800, 900)) == "lower_right"
    with pytest.raises(Ambiguous):
        gt.region_of((505, 200))


def test_nearest_requires_unique_winner():
    gt = GroundTruth(_S(), _fake_ann([(500, 500), (600, 500), (400, 500), (900, 900)]), GTConfig())
    with pytest.raises(Ambiguous):
        gt.nearest(gt.ann.components[0])
    gt2 = GroundTruth(_S(), _fake_ann([(500, 500), (560, 500), (700, 500)]), GTConfig())
    assert gt2.nearest(gt2.ann.components[0]).id == "c1"


def test_partially_visible_component_makes_count_ambiguous():
    ann = _fake_ann([(100, 100), (700, 700)])
    ann.components[1].visible_fraction = 0.4
    gt = GroundTruth(_S(), ann, GTConfig())
    with pytest.raises(Ambiguous):
        gt.count_components("resistor")


def test_iou():
    assert iou([0, 0, 1, 1], [0, 0, 1, 1]) == 1.0
    assert iou([0, 0, 1, 1], [2, 2, 3, 3]) == 0.0
    assert abs(iou([0, 0, 2, 2], [1, 1, 3, 3]) - 1 / 7) < 1e-9


def test_reference_answers_reproducible(samples):
    from app.question_generation.generator import QuestionGenerator
    from app.dataset_management.pipeline import derive_seed
    for gs in samples:
        again = QuestionGenerator(GroundTruth(gs.scene, gs.render.annotations, gs.gt.cfg),
                                  random.Random(derive_seed(gs.scene.seed, gs.scene.variant, "questions")))
        drafts = again.generate(len(gs.questions), capability_offset=int(gs.scene.board_id.split("_")[1]))
        assert [(q.question_text, q.gold_answer) for q in drafts] == [(q.question_text, q.gold_answer) for q in gs.questions]
