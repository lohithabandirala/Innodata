"""Chart-understanding task family: determinism, spec-only ground truth, ambiguity rejection, scoring, end-to-end."""
import copy
import io
import json
import random
import zipfile

import numpy as np
import pytest

from app.chart_generator.builder import sample_chart_spec
from app.chart_generator.config import chart_config
from app.chart_generator.ground_truth import ChartGroundTruth
from app.chart_generator.pipeline import finish_chart, make_chart_robustness_set, make_chart_sample
from app.chart_generator.questions import CHART_TEMPLATES, ChartQuestionGenerator
from app.chart_generator.renderer import render_chart
from app.chart_generator.spec import ChartQuality
from app.evaluation.parsing import parse_response
from app.evaluation.prompting import CHART_SYSTEM_PROMPT, PublicQuestion, build_user_prompt, system_prompt_for
from app.evaluation.scoring import aggregate, kendall_tau, numeric_tolerance, score_item
from app.ground_truth.engine import Ambiguous
from app.schemas.dataset import GenerationConfig

CC = chart_config()


def _gt(spec):
    return ChartGroundTruth(spec, render_chart(spec).annotations, CC["validation"])


def _clean_bar(seed=5, n_series=1):
    spec = sample_chart_spec(seed, "T", "T", "easy", "bar")
    spec.quality = ChartQuality()
    spec.series = spec.series[:n_series]
    return spec


@pytest.fixture(scope="module")
def ccfg():
    return GenerationConfig(name="charts", domain="chart", image_count=12, questions_per_image=5, seed=42)


# ------------------------------------------------------------------ determinism
def test_same_seed_same_spec_and_pixels(ccfg):
    a, b = make_chart_sample(ccfg, 3), make_chart_sample(ccfg, 3)
    assert a.spec.model_dump() == b.spec.model_dump()
    assert np.array_equal(a.render.image, b.render.image)
    assert [q.question_text for q in a.questions] == [q.question_text for q in b.questions]
    assert [q.gold_answer for q in a.questions] == [q.gold_answer for q in b.questions]


def test_different_seed_differs(ccfg):
    other = GenerationConfig(**{**ccfg.model_dump(), "seed": 43})
    assert make_chart_sample(ccfg, 0).spec.model_dump() != make_chart_sample(other, 0).spec.model_dump()


def test_chart_types_and_knobs_are_produced(ccfg):
    samples = [make_chart_sample(ccfg, i) for i in range(9)]
    assert {s.spec.chart_type for s in samples} == {"bar", "line", "pie"}
    for s in samples:
        assert s.render.image.shape == (s.spec.height, s.spec.width, 3)
        assert all(e.bbox for e in s.render.annotations.elements if e.kind != "point") or s.spec.chart_type == "line"


# ------------------------------------------------------------------ ground truth from spec
def test_tallest_and_shortest_bar_equal_spec_argmax_argmin():
    checked = 0
    for seed in range(40):
        spec = _clean_bar(seed)
        gt = _gt(spec)
        gen = ChartQuestionGenerator(gt, random.Random(seed))
        vals = spec.series[0].values
        for tid, fn in (("chart_bar_tallest", np.argmax), ("chart_bar_shortest", np.argmin)):
            q = gen.run_template(tid)
            if q is None:
                continue
            assert q.gold_answer == spec.categories[int(fn(vals))]
            checked += 1
    assert checked >= 30


def test_tallest_bar_also_tallest_in_rendered_pixels():
    """Independent check: the gold bar from the spec has the largest pixel extent in the rendered annotations."""
    for seed in range(15):
        spec = _clean_bar(seed)
        spec.orientation = "vertical"
        ann = render_chart(spec).annotations
        heights = {e.category: e.bbox[3] - e.bbox[1] for e in ann.elements}
        assert max(heights, key=heights.get) == spec.categories[int(np.argmax(spec.series[0].values))]


def test_value_difference_count_and_pie_gold():
    spec = _clean_bar(11)
    gt = _gt(spec)
    gen = ChartQuestionGenerator(gt, random.Random(0))
    q = gen.run_template("chart_bar_value")
    vals = dict(zip(spec.categories, spec.series[0].values))
    assert q.gold_answer == vals[q.tags["params"]["category"]]
    d = gen.run_template("chart_bar_difference")
    p = d.tags["params"]
    assert d.gold_answer == pytest.approx(vals[p["a"]] - vals[p["b"]])
    c = gen.run_template("chart_bar_count_above")
    if c is not None:
        assert c.gold_answer == sum(v > c.tags["threshold"] for v in vals.values())
    pie = sample_chart_spec(8, "P", "P", "easy", "pie")
    pie.quality = ChartQuality()
    pg = ChartQuestionGenerator(_gt(pie), random.Random(1))
    pv = dict(zip(pie.categories, pie.series[0].values))
    big = pg.run_template("chart_pie_largest")
    if big is not None:
        assert big.gold_answer == max(pv, key=pv.get)
    pct = pg.run_template("chart_pie_percentage")
    cat = pct.tags["params"]["category"]
    assert pct.gold_answer == pytest.approx(pv[cat] / sum(pv.values()) * 100, abs=0.01)


def test_line_trend_and_highest_series():
    spec = sample_chart_spec(21, "L", "L", "hard", "line")
    spec.quality = ChartQuality()
    n = len(spec.categories)
    spec.series[0].values = [10.0 + 0.08 * spec.axis_max * i for i in range(n)]
    spec.series[0].values = [min(v, spec.axis_max * 0.97) for v in spec.series[0].values]
    gt = _gt(spec)
    assert gt.trend(spec.series[0].name) == "increasing"
    if len(spec.series) > 1:
        for cat in spec.categories:
            try:
                name, _ = gt.highest_series_at(cat)
            except Ambiguous:
                continue
            i = spec.categories.index(cat)
            assert name == max(spec.series, key=lambda s: s.values[i]).name


# ------------------------------------------------------------------ validation / rejection
def test_ties_within_margin_are_rejected():
    spec = _clean_bar(3)
    vals = spec.series[0].values
    top = int(np.argmax(vals))
    other = (top + 1) % len(vals)
    vals[other] = vals[top] - 0.5 * CC["validation"]["tie_margin_frac"] * spec.axis_max  # inside the margin
    gt = _gt(spec)
    with pytest.raises(Ambiguous):
        gt.extremum(dict(zip(spec.categories, vals)), "max", gt.margin)
    gen = ChartQuestionGenerator(gt, random.Random(0))
    assert gen.run_template("chart_bar_tallest") is None
    assert gen.rejections.get("chart_bar_tallest:near_tie") == 1
    assert all(q.template_id != "chart_bar_tallest" for q in gen.generate(10))


def test_exact_tie_in_pie_rejected():
    pie = sample_chart_spec(4, "P", "P", "easy", "pie")
    pie.quality = ChartQuality()
    v = pie.series[0].values
    v[1] = v[0] = max(v)
    gen = ChartQuestionGenerator(_gt(pie), random.Random(0))
    assert gen.run_template("chart_pie_largest") is None


def test_hidden_label_rejected():
    spec = _clean_bar(9)
    gt = _gt(spec)
    for c in spec.categories:
        gt.ann.label_visible[c] = False
    gen = ChartQuestionGenerator(gt, random.Random(0))
    for t in ("chart_bar_tallest", "chart_bar_value", "chart_bar_difference"):
        assert gen.run_template(t) is None
    assert any(k.endswith("label_not_visible") for k in gen.rejections)


def test_threshold_near_value_and_flat_trend_rejected():
    spec = _clean_bar(2)
    gt = _gt(spec)
    vals = dict(zip(spec.categories, spec.series[0].values))
    with pytest.raises(Ambiguous):
        gt.count_above(vals, list(vals.values())[0] + 0.001)
    line = sample_chart_spec(5, "L", "L", "easy", "line")
    line.series[0].values = [50.0 * line.axis_max / 100] * len(line.categories)
    with pytest.raises(Ambiguous):
        _gt(line).trend(line.series[0].name)


# ------------------------------------------------------------------ parsing + scoring
def test_numeric_tolerance_scoring():
    tags = {"axis_span": 100.0}
    tol = numeric_tolerance(40.0, tags)
    assert tol == pytest.approx(max(0.05 * 40, 0.02 * 100))
    ok = score_item("chart_value_reading", "chart_bar_value", "number", 40.0, "ok", 41.9, tags)
    bad = score_item("chart_value_reading", "chart_bar_value", "number", 40.0, "ok", 43.0, tags)
    assert ok.is_correct and not bad.is_correct and bad.failure_category == "chart_value_misread"
    assert bad.abs_error == pytest.approx(3.0)
    pct = {"percent": True, "axis_span": 100}
    assert score_item("chart_value_reading", "chart_pie_percentage", "number", 31.3, "ok", 33.5, pct).is_correct
    assert not score_item("chart_value_reading", "chart_pie_percentage", "number", 31.3, "ok", 34.0, pct).is_correct
    diff = {"axis_span": 100.0, "tol_scale": 2.0}
    assert score_item("chart_comparison", "chart_bar_difference", "number", 5.0, "ok", 8.9, diff).is_correct


def test_number_text_ranking_parsing_and_scoring():
    assert parse_response('{"answer": "1,250 units"}', "number").answer == 1250.0
    assert parse_response('{"answer": "42%"}', "number").answer == 42.0
    assert parse_response('{"answer": "between 20 and 30"}', "number").status == "invalid_format"
    p = parse_response('{"answer": "Title: \\"Visitors by City\\""}', "text")
    assert score_item("chart_text_reading", "chart_read_title", "text", "Visitors by City", p.status, p.answer).is_correct
    opts = ["Apples", "Figs", "Kiwis"]
    r = parse_response('{"answer": "figs > apples > kiwis"}', "ranking", opts)
    assert r.answer == ["Figs", "Apples", "Kiwis"]
    assert parse_response('{"answer": ["Figs", "Figs", "Kiwis"]}', "ranking", opts).status == "invalid_format"
    s = score_item("chart_ranking", "chart_bar_ranking", "ranking", ["Figs", "Apples", "Kiwis"], "ok", ["Figs", "Kiwis", "Apples"])
    assert not s.is_correct and 0 < s.score < 1 and s.failure_category == "chart_order_error"
    assert kendall_tau(["a", "b", "c"], ["a", "b", "c"]) == 1.0
    assert kendall_tau(["a", "b", "c"], ["c", "b", "a"]) == -1.0
    # categorical: normalized label matching through the choice options
    c = parse_response('{"answer": "the Tokyo bar"}', "choice", ["Delhi", "Tokyo"])
    assert c.answer == "Tokyo"


def test_oracle_answers_score_perfectly(ccfg):
    """Feeding each gold answer back through the parser/scorer must be correct: templates and scorer agree."""
    n = 0
    for i in range(9):
        s = make_chart_sample(ccfg, i)
        for q in s.questions:
            raw = json.dumps({"answer": q.gold_answer, "confidence": 0.9})
            p = parse_response(raw, q.answer_type, q.options, q.answer_schema, s.spec.width, s.spec.height)
            sc = score_item(q.capability, q.template_id, q.answer_type, q.gold_answer, p.status, p.answer, q.tags)
            assert sc.is_correct, (q.template_id, q.gold_answer, p)
            n += 1
    assert n >= 30


def test_chart_prompt_has_no_gold_and_uses_chart_system_prompt():
    q = PublicQuestion("Q", "Which category has the tallest bar?", "choice", ("A", "B"), None, "chart")
    assert system_prompt_for(q) == CHART_SYSTEM_PROMPT
    assert "gold" not in json.dumps(q.__dict__)
    assert "JSON list" in build_user_prompt(PublicQuestion("Q", "Order", "ranking", ("A", "B"), None, "chart"))
    assert system_prompt_for(PublicQuestion("Q", "How many?", "integer")) != CHART_SYSTEM_PROMPT


def test_template_registry_covers_all_methods():
    for tid in CHART_TEMPLATES:
        assert hasattr(ChartQuestionGenerator, "t_" + tid)


def test_robustness_set_shares_questions(ccfg):
    rs = make_chart_robustness_set(ccfg, 0)
    assert [s.pair_role for s in rs] == ["original", "jpeg", "noise", "blur", "low_resolution"]
    golds = [[q.gold_answer for q in s.questions] for s in rs]
    assert all(g == golds[0] for g in golds)
    assert not np.array_equal(rs[0].render.image, rs[2].render.image)


def test_aggregate_breaks_down_by_chart_type_and_template():
    rows = []
    for ct, tid, ok in [("bar", "chart_bar_tallest", True), ("bar", "chart_bar_tallest", False), ("pie", "chart_pie_largest", True)]:
        rows.append({"capability": "chart_extremum", "template_id": tid, "answer_type": "choice", "gold": "A", "pred": "A" if ok else "B",
                     "is_correct": ok, "score": float(ok), "abs_error": None, "iou": None, "confidence": None, "difficulty": "easy",
                     "failure_category": None if ok else "chart_wrong_element", "status": "ok", "set_kind": "standard", "pair_key": None,
                     "pair_role": None, "chart_type": ct})
    agg = aggregate(rows)
    assert agg["by_chart_type"]["bar"]["accuracy"] == 0.5 and agg["by_chart_type"]["pie"]["accuracy"] == 1.0
    assert agg["by_template"]["chart_bar_tallest"]["n"] == 2
    assert "object_recognition" not in agg["missing_capabilities"]   # PCB weights not applied to chart-only runs
    assert agg["domain_scores"]["chart"] == agg["overall_score"]


# ------------------------------------------------------------------ end to end (DB + mock evaluation + API)
def test_end_to_end_mixed_dataset_and_mock_evaluation():
    from fastapi.testclient import TestClient

    from app.database.session import SessionLocal, init_db
    from app.dataset_management.service import create_dataset_record, run_generation
    from app.evaluation.registry import sync_registry
    from app.evaluation.runner import RunRequest, create_run, execute_run
    from app.main import app
    from app.models.entities import Dataset, EvaluationRun, EvaluationScore

    init_db()
    with SessionLocal() as db:
        sync_registry(db)
        ds = create_dataset_record(db, GenerationConfig(name="e2e-charts", domain="both", image_count=6, questions_per_image=3,
                                                        counterfactual_pairs=0, robustness_boards=0, seed=5,
                                                        chart={"image_count": 9, "robustness_sets": 1}))
        did = ds.id
    run_generation(did)
    with SessionLocal() as db:
        ds = db.get(Dataset, did)
        assert ds.status == "completed", ds.message
        assert ds.stats["by_domain_images"] == {"pcb": 6, "chart": 9}
        assert ds.stats["by_domain_questions"]["chart"] > 0
        run, _ = create_run(db, RunRequest(dataset_id=did, model_ids=["mock:random-baseline"], domains=["chart"]))
        rid = run.id
    execute_run(rid)
    with SessionLocal() as db:
        assert db.get(EvaluationRun, rid).status == "completed"
        m = db.query(EvaluationScore).filter_by(run_id=rid).one().metrics
        assert set(m["by_domain"]) == {"chart"}
        assert set(m["by_chart_type"]) <= {"bar", "line", "pie"} and m["by_chart_type"]
        assert all(k.startswith("chart_") for k in m["by_template"])
        assert m["robustness"] and "jpeg" in m["robustness"]["conditions"]
    with TestClient(app) as c:
        items = c.get(f"/api/datasets/{did}/samples?domain=chart&limit=50").json()["items"]
        assert len(items) == 9 and all(i["domain"] == "chart" and i["chart_type"] for i in items)
        sid = items[0]["id"]
        assert c.get(f"/api/samples/{sid}/image?kind=overlay&layers=component_boxes,defect_boxes").status_code == 200
        qs = c.get(f"/api/samples/{sid}/questions").json()
        assert qs and all("gold_answer" not in q for q in qs)
        caps = c.get(f"/api/analytics/capabilities?dataset_id={did}").json()["models"]
        assert caps and caps[0]["by_chart_type"]
        z = zipfile.ZipFile(io.BytesIO(c.get(f"/api/export/dataset/{did}").content))
        assert "chart_annotations.json" in z.namelist()
        assert c.get("/api/charts/templates").json()["templates"]
        assert c.post("/api/questions/generate", json={"dataset_id": did, "questions_per_image": 1, "seed": 9}).status_code == 200


def test_evidence_under_legend_is_rejected():
    spec = sample_chart_spec(301, "L", "L", "hard", "line")
    gt = _gt(spec)
    gt.ann.occluded_elements = [e.id for e in gt.ann.elements]   # pretend the legend covers every point
    gen = ChartQuestionGenerator(gt, random.Random(0))
    assert gen.run_template("chart_line_value") is None
    assert any(k.endswith("evidence_occluded_by_legend") for k in gen.rejections)
