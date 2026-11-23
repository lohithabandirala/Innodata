import random

import pytest

from app.dataset_management.pipeline import make_counterfactual_pair, make_robustness_set, make_standard_sample, CF_KINDS
from app.ground_truth.engine import GroundTruth
from app.question_generation.generator import CAPABILITIES, QuestionGenerator, validate_draft
from app.schemas.dataset import GenerationConfig
from app.synthetic_generator.defects.injector import INJECTORS, InjectionContext
from app.synthetic_generator.scene_graph.builder import build_layout, sample_appearance


@pytest.fixture(scope="module")
def many(renderer):
    cfg = GenerationConfig(image_count=40, questions_per_image=6, counterfactual_pairs=0, robustness_boards=0, seed=5)
    return [make_standard_sample(cfg, i, renderer) for i in range(16)]


def test_all_eight_capabilities_represented(many):
    caps = {q.capability for gs in many for q in gs.questions}
    assert caps == set(CAPABILITIES)


def test_every_question_valid(many):
    for gs in many:
        for q in gs.questions:
            assert q.answer_type in ("integer", "yes_no", "choice", "label", "bbox", "structured")
            assert q.evaluation_method in ("exact_match", "numeric_exact", "iou", "structured_exact")
            assert q.gold_answer is not None
            if q.answer_type == "choice":
                assert q.gold_answer in q.options
            assert validate_draft(q, gs.gt) is None


def test_questions_do_not_leak_answers(many):
    for gs in many:
        for q in gs.questions:
            if q.answer_type in ("choice", "label") and q.template_id not in ("cmp_types", "sp_vertical", "sp_horizontal", "ori_direction", "cmp_halves"):
                assert f"\"{str(q.gold_answer).lower()}\"" not in q.question_text.lower()


def test_evidence_is_visible(many):
    for gs in many:
        for q in gs.questions:
            for iid in q.evidence_instances:
                if iid in gs.gt.comp and gs.gt.comp[iid].present:
                    assert gs.gt.comp[iid].visible_fraction >= gs.gt.cfg.min_visible_fraction
                if iid in gs.gt.defect:
                    assert gs.gt.defect[iid].observable


def _fixture_scene(seed, inject, renderer):
    s = build_layout(seed, f"F{seed}", "D", "medium")
    sample_appearance(s, random.Random(seed), 0.0)
    s.occluders = []
    ctx = InjectionContext(s, random.Random(seed))
    for cat in inject:
        INJECTORS[cat](ctx)
    return GroundTruth(s, renderer.render(s).annotations)


TEMPLATE_FIXTURES = {
    "t_rec_label": [], "t_rec_point": [], "t_rec_near_ic": [], "t_det_any": ["scratch"], "t_det_category": ["solder_bridge"],
    "t_det_type_region": ["missing_component"], "t_cnt_type": [], "t_cnt_half": [], "t_cnt_empty": ["missing_component"],
    "t_cnt_bridges": ["solder_bridge"], "t_loc_quadrant": ["damaged_pad"], "t_loc_bbox_defect": ["surface_contamination"],
    "t_loc_bbox_comp": [], "t_ori_polarity": ["reversed_polarity"], "t_ori_direction": [], "t_ori_ic": ["incorrect_ic_orientation"],
    "t_ori_rotated": ["rotated_component"], "t_sp_vertical": [], "t_sp_horizontal": [], "t_sp_nearest": [], "t_sp_between": [],
    "t_cmp_halves": [], "t_cmp_difference": [], "t_cmp_defect_quadrant": ["scratch", "missing_solder"], "t_cmp_types": [],
    "t_ms_count_defect": ["misaligned_component"], "t_ms_missing": ["missing_component"], "t_ms_constraints": ["wrong_component"],
    "t_ms_density": [],
}


@pytest.mark.parametrize("template", sorted(TEMPLATE_FIXTURES))
def test_every_template_has_a_working_fixture(template, renderer):
    for seed in range(100, 130):
        gt = _fixture_scene(seed, TEMPLATE_FIXTURES[template], renderer)
        q = QuestionGenerator(gt, random.Random(seed)).run_template(template)
        if q is not None:
            assert validate_draft(q, gt) is None
            return
    pytest.fail(f"template {template} never produced a valid question")


def test_injected_defect_answers(renderer):
    gt = _fixture_scene(7, ["solder_bridge"], renderer)
    qg = QuestionGenerator(gt, random.Random(0))
    q = qg.run_template("t_det_category", {"cat": "solder_bridge"})
    assert q.gold_answer == ("yes" if gt.observable_defects("solder_bridge") else "no")


@pytest.mark.parametrize("j", range(len(CF_KINDS)))
def test_counterfactual_pairs_differ_in_intended_property(j, renderer):
    cfg = GenerationConfig(image_count=20, counterfactual_pairs=5, robustness_boards=0, seed=3)
    pair = make_counterfactual_pair(cfg, j, renderer)
    assert pair is not None
    a, b = pair
    assert a.scene.defects == [] and len(b.scene.defects) == 1
    assert b.scene.defects[0].category in {"reversed_polarity", "missing_component", "solder_bridge", "extra_component", "misaligned_component"}
    assert [q.question_text for q in a.questions] == [q.question_text for q in b.questions]  # identical wording
    assert all(qa.gold_answer != qb.gold_answer for qa, qb in zip(a.questions, b.questions))
    # nothing else changed: same layout except the targeted component(s)
    assert a.scene.lighting == b.scene.lighting and a.scene.camera == b.scene.camera


def test_robustness_variants_keep_ground_truth(renderer):
    cfg = GenerationConfig(image_count=20, counterfactual_pairs=0, robustness_boards=1, seed=8)
    rs = make_robustness_set(cfg, 0, renderer)
    assert len(rs) == 8
    conds = [s.scene.variant for s in rs]
    assert conds[0] == "original" and set(conds) == {"original", "low_light", "high_glare", "blurred", "rotated", "noisy", "low_resolution", "occluded"}
    base = rs[0]
    for s in rs[1:]:
        for qo, qv in zip(base.questions, s.questions):
            if qv is None:
                continue  # evidence destroyed -> question rejected for this variant
            assert qo.question_text == qv.question_text
            if qo.template_id in ("cnt_type", "det_category", "rec_label", "ori_polarity", "cnt_empty"):
                assert qo.gold_answer == qv.gold_answer
