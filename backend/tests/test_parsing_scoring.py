from app.evaluation.parsing import parse_response
from app.evaluation.scoring import aggregate, bootstrap_ci, calibration, prf, score_item

OPTS = ["upper_left", "upper_right", "lower_left", "lower_right"]


def test_parse_clean_json():
    p = parse_response('{"answer": 5, "confidence": 0.8}', "integer")
    assert p.status == "ok" and p.answer == 5 and p.confidence == 0.8


def test_parse_fenced_and_extra_text():
    p = parse_response('Sure! Here you go:\n```json\n{"answer": "Top-Left", "confidence": 90}\n```\nHope that helps', "choice", OPTS)
    assert p.status == "ok" and p.answer == "upper_left" and p.confidence == 0.9


def test_parse_invalid_json_fallback_text():
    p = parse_response("Answer: yes, there is a bridge", "yes_no")
    assert p.status == "ok" and p.answer == "yes" and "fallback_text_parse" in p.notes


def test_parse_ambiguous_text_is_invalid():
    p = parse_response("It could be yes or no depending on lighting", "yes_no")
    assert p.status == "invalid_format"


def test_parse_refusal():
    p = parse_response("I'm sorry, I can't help with analysing this image.", "integer")
    assert p.status == "refusal"


def test_invalid_answer_never_becomes_correct():
    p = parse_response('{"answer": "several"}', "integer")
    assert p.status == "invalid_format"
    s = score_item("counting", "cnt_type", "integer", 3, p.status, p.answer)
    assert not s.is_correct and s.failure_category == "invalid_response_format"


def test_parse_choice_out_of_options_invalid():
    p = parse_response('{"answer": "center"}', "choice", OPTS)
    assert p.status == "invalid_format"


def test_parse_bbox_pixels_normalised():
    p = parse_response('{"answer": [100, 200, 300, 400]}', "bbox", width=1000, height=1000)
    assert p.answer == [0.1, 0.2, 0.3, 0.4]


def test_parse_structured():
    schema = {"count": "integer", "any_assembly_defect": "yes|no"}
    p = parse_response('{"answer": {"count": "3", "any_assembly_defect": "No"}}', "structured", schema=schema)
    assert p.answer == {"count": 3, "any_assembly_defect": "no"}


def test_scoring_types():
    assert score_item("counting", "cnt_type", "integer", 4, "ok", 4).is_correct
    s = score_item("counting", "cnt_type", "integer", 4, "ok", 2)
    assert s.abs_error == 2 and s.failure_category == "object_missed"
    assert score_item("counting", "cnt_type", "integer", 0, "ok", 2).failure_category == "unsupported_or_hallucinated_observation"
    b = score_item("localization", "loc_bbox_defect", "bbox", [0.1, 0.1, 0.3, 0.3], "ok", [0.12, 0.1, 0.3, 0.32])
    assert b.is_correct and b.iou > 0.8
    assert score_item("defect_detection", "det_any", "yes_no", "yes", "ok", "no").failure_category == "defect_not_detected"
    assert score_item("defect_detection", "det_any", "yes_no", "no", "ok", "yes").failure_category == "unsupported_or_hallucinated_observation"
    assert score_item("orientation", "ori_ic", "yes_no", "no", "ok", "yes").failure_category == "incorrect_orientation"
    assert score_item("spatial_reasoning", "sp_vertical", "choice", "above", "ok", "below").failure_category == "incorrect_spatial_relation"
    assert score_item("x", "y", "integer", 1, "ok", None, provider_status="api_error").failure_category == "api_failure"
    ms = score_item("multi_step_reasoning", "ms_count_defect", "structured", {"count": 3, "any_assembly_defect": "no"}, "ok",
                    {"count": 2, "any_assembly_defect": "no"})
    assert not ms.is_correct and ms.failure_category == "counting_error"


def _row(cap, correct, conf=None, diff="easy"):
    return {"capability": cap, "template_id": "t", "answer_type": "yes_no", "gold": "yes", "pred": "yes" if correct else "no",
            "is_correct": correct, "score": float(correct), "abs_error": None, "iou": None, "confidence": conf, "difficulty": diff,
            "failure_category": None if correct else "x", "status": "ok", "set_kind": "standard", "pair_key": None, "pair_role": None}


def test_macro_average_not_dominated_by_large_category():
    rows = [_row("counting", True) for _ in range(90)] + [_row("orientation", False) for _ in range(10)]
    pol = {"weights": {"counting": 0.5, "orientation": 0.5}, "iou_threshold": 0.5, "bootstrap_samples": 200}
    agg = aggregate(rows, pol)
    assert agg["raw_accuracy"] == 0.9
    assert agg["overall_score"] == 50.0  # macro: (100% + 0%) / 2


def test_weights_renormalised_and_missing_reported():
    rows = [_row("counting", True) for _ in range(6)]
    agg = aggregate(rows)
    assert agg["overall_score"] == 100.0 and "orientation" in agg["missing_capabilities"]


def test_calibration_and_ci():
    c = calibration([(0.9, True), (0.9, False), (0.1, False), (0.2, False)])
    assert 0 <= c["ece"] <= 1 and c["brier"] > 0
    ci = bootstrap_ci([1, 0, 1, 1, 0, 1, 1, 0, 1, 1], 300)
    assert ci[0] <= 0.7 <= ci[1]


def test_prf():
    m = prf([("yes", "yes"), ("yes", "no"), ("no", "yes"), ("no", "no")])
    assert m["precision"] == 0.5 and m["recall"] == 0.5
