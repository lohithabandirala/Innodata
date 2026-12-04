# Chart understanding task family (`domain = "chart"`)

BoardSight-Bench also covers **synthetic chart understanding**. It renders bar, line and pie charts from seeded
specifications, asks template questions about them, and computes every reference answer from the **exact data in the
spec**. No model is involved in producing an answer. Chart samples go through the same dataset pipeline, provider
adapters, parser, scorer, evaluation runner and dashboard as the PCB boards. A dataset can hold PCB boards, charts, or both.

```
ChartSpec (seeded: values, labels, colours, axis range, title, legend, knobs)
   ├─► matplotlib Agg renderer ─► PNG + ChartAnnotations (pixel boxes of bars / points / slices, text boxes + readability)
   └─► ChartGroundTruth (spec only) ─► 17 templates ─► validation (near-ties, hidden labels, legend occlusion, flat trends)
                                                          └─► Question + protected ReferenceAnswer  ─► same evaluation runner
```

## Modules

| File | Responsibility |
|---|---|
| `backend/app/chart_generator/spec.py` | Pydantic `ChartSpec`, `ChartSeries`, `ChartQuality`, `ChartAnnotations`, `ChartElement`, `TextElement` |
| `backend/app/chart_generator/builder.py` | Seeded spec sampler (`sample_chart_spec`). Same seed gives the same spec and the same pixels |
| `backend/app/chart_generator/renderer.py` | Matplotlib object API (no pyplot global state). Pixel bounding boxes, text readability, legend-occlusion list, degradations |
| `backend/app/chart_generator/ground_truth.py` | `ChartGroundTruth`: extremum / count-above / ranking / trend / highest-series. Raises `Ambiguous` when an answer is not unique |
| `backend/app/chart_generator/questions.py` | 17 templates, 7 chart capabilities, difficulty from measured knobs |
| `backend/app/chart_generator/pipeline.py` | `make_chart_sample`, `make_chart_robustness_set` (DB-free) |
| `config/charts.yaml` | Generation profiles, validation margins, scoring tolerances, chart capability weights |

## Chart types and difficulty knobs

* **Bar**: vertical or horizontal, optionally grouped (2–3 series with a legend), optional value labels.
* **Line**: 1–4 series with markers and a legend when there is more than one series. The x axis is years or months.
* **Pie**: 3–8 slices with labels, and optional percentage labels.

Each difficulty profile in `config/charts.yaml` sets the following knobs:

| Knob | Effect |
|---|---|
| `categories` | number of bars / points / slices |
| `grid` | probability of gridlines |
| `value_labels` | probability of printed values on bars or slices |
| `rotate` | probability of rotated (30/45/60°) tick labels |
| `near_tie` | probability that the top two values are deliberately close, at 1.15–1.9× the rejection margin. The question is still valid but hard |
| `degrade` | probability of one robustness degradation: Gaussian noise, blur, JPEG compression or down-and-up-sampling |

Each question's difficulty is computed from measured properties: element density, gridlines, value labels, rotation,
degradation, the gap between compared values relative to the axis span, and reasoning steps. It uses the same
`difficulty_level` thresholds as the PCB questions.

**Robustness sets.** One clean chart is re-rendered as `original`, `jpeg` (q=12), `noise` (σ=14), `blur` (σ=1.6) and
`low_resolution` (0.4× and back). The questions and gold answers are identical across the five images. Degradations never
move geometry, so the annotation boxes stay valid. Accuracy retention is reported under `robustness`.

## Question templates

| Template | Capability | Chart | Answer type | Scoring |
|---|---|---|---|---|
| `chart_bar_tallest` | chart_extremum | bar | choice | exact, normalised label |
| `chart_bar_shortest` | chart_extremum | bar | choice | exact, normalised label |
| `chart_bar_value` | chart_value_reading | bar | number | tolerance |
| `chart_bar_difference` | chart_comparison | bar | number | tolerance ×2 |
| `chart_bar_count_above` | chart_counting | bar | integer | exact |
| `chart_bar_ranking` | chart_ranking | bar | ranking | exact order; score = (Kendall τ + 1)/2 |
| `chart_line_highest_series` | chart_extremum | line | choice | exact |
| `chart_line_max_point` | chart_extremum | line | choice | exact |
| `chart_line_value` | chart_value_reading | line | number | tolerance |
| `chart_line_trend` | chart_trend | line | choice (increasing/decreasing) | exact |
| `chart_pie_largest` | chart_extremum | pie | choice | exact |
| `chart_pie_smallest` | chart_extremum | pie | choice | exact |
| `chart_pie_percentage` | chart_value_reading | pie | number (%) | ± percentage points |
| `chart_pie_compare` | chart_comparison | pie | choice (A or B) | exact |
| `chart_count_categories` | chart_counting | all | integer | exact |
| `chart_read_title` | chart_text_reading | all | text | normalised text (case, quotes, punctuation, "Title:" prefix) |
| `chart_legend_color` | chart_text_reading | bar, line | choice | exact |

`GET /api/charts/templates` returns this registry.

## Validation (ambiguity rejection)

A candidate question is rejected, and counted as `<template>:<reason>` in the dataset's `rejections` stats, when:

* the compared values differ by less than `tie_margin_frac` × axis span (4%), or pie slices by less than
  `pie_tie_margin_pct` (2 pp) (`near_tie`)
* a value lies within `threshold_margin_frac` × span (3%) of a counting threshold (`value_near_threshold`)
* a referenced category label is cut off or overlaps another label in the rendered image (`label_not_visible`), or a
  needed legend entry is unreadable (`legend_not_visible`)
* an evidence bar or point overlaps the legend box (`evidence_occluded_by_legend`)
* a trend has |last − first| < 15% of the span, or the endpoints disagree with the least-squares slope
  (`trend_too_flat`, `trend_endpoints_disagree_with_slope`)
* a ranking would have more than 6 items or any adjacent gap inside the margin

## Scoring

* **Categorical** (`choice`): the reply is mapped onto the options with the existing tolerant parser (case-insensitive,
  whole-word), then matched exactly.
* **Numeric** (`number`): correct if `|pred − gold| ≤ max(numeric_rel_tol·|gold|, numeric_abs_tol_frac·span·tol_scale)`.
  The defaults are 5% relative, 2% of span absolute, and ×2 for differences. Pie percentages use ±`percent_abs_tol`
  (2.5 pp). The parser accepts `1,250`, `42%`, `$12`, `−3` and rejects ranges or several numbers.
* **Ranking**: exact order for `is_correct`. The partial score is `(τ + 1)/2`, and the mean is reported as
  `mean_kendall_score`.
* **Text**: `canonical_text` equality.

Failure categories: `chart_wrong_element`, `chart_value_misread`, `chart_order_error`, `chart_trend_error`,
`chart_text_misread`, `counting_error` and `object_missed`.

The aggregate adds `domain_scores` (`pcb`, `chart`), `by_domain`, `by_chart_type`, `by_template` and
`chart_template_by_type`. A chart-only run is scored with the chart weights only. A mixed run renormalises both weight
sets, so the two domains contribute equally to `overall_score`.

## Usage

```bash
python scripts/generate_charts.py --images 60 --seed 7                 # chart-only dataset
python scripts/generate_dataset.py --domain both --images 50 --chart-images 40
python scripts/run_evaluation.py --models mock:random-baseline mock:constant-baseline
python scripts/run_evaluation.py --models openai:gpt-4.1 --domains chart --max-questions 80
```

API: `POST /api/datasets/generate` with
`{"domain": "chart", "image_count": 40, "chart": {"chart_types": ["bar", "pie"], "robustness_sets": 1}}`.
`GET /api/datasets/{id}/samples?domain=chart&chart_type=bar` filters the samples.

In the dashboard, choose **Dataset Studio → Image domain**. **Explorer** has Domain and Chart-type filters, and the
inspector shows the exact data table and element/text overlays. **Analysis** has a *Chart understanding* section with
per-chart-type and per-template accuracy.

## Example

![bar chart](screenshots/chart_bar_example.png)

Spec values: Rome 11.5, Lima 11.0, Cairo 3.3, Seoul 5.9, Madrid 16.7 (axis 0–20).
*"Which category has the tallest bar?"* → gold `Madrid` = `argmax(values)`. The runner-up is 5.2 below, well above the
0.8 tie margin. A reply of `"the Madrid bar"` is normalised to `Madrid` and scored correct.

![line chart](screenshots/chart_line_example.png)

## Limitations

* The charts use a single renderer style (matplotlib defaults, DejaVu Sans). Real-world chart styles, 3-D charts,
  stacked bars, scatter plots and dual axes are not covered yet.
* Template phrasing is fixed, so models could learn template priors. Splits are grouped by chart design to limit leakage.
* Label readability is checked geometrically (inside the canvas, no overlap with neighbouring labels). Contrast and
  degradation-induced illegibility are not modelled, so heavy JPEG or blur variants can make small text hard to read
  even when it counts as visible.
* In mixed datasets, the PCB and chart robustness conditions share the `original` bucket in `robustness.conditions`.
