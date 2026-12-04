# Dataset schema

## On-disk layout

```
generated_data/datasets/<dataset_id>/
  manifest.json                     versions, seed, config, stats, per-image sha256, split, group
  samples/<board_id>/
    image.png                       RGB, model-visible
    instance_mask.png               uint16, pixel = component index + 1 (visible bodies only)
    defect_mask.png                 uint16, pixel = defect index + 1 (visible)
    scene.json                      SceneSpec
    annotations.json                RenderAnnotations
```

ZIP export adds `images/`, `masks/instances/`, `masks/defects/`, `scenes/`, `annotations/`, `questions.jsonl`
(with gold), `questions_public.jsonl` (no gold), `questions.json`, `questions.csv`, `annotations_coco.json`.

## SceneSpec (abridged)

```json
{
  "board_id": "PCB_00007", "design_id": "design_00007", "variant": "base", "generator_version": "1.0.0", "seed": 123456789,
  "canvas_width": 1024, "canvas_height": 1024,
  "board": {"x0": 60.1, "y0": 88.0, "width": 903.8, "height": 848.0, "color_name": "green", "color_rgb": [24, 96, 52],
            "silk_rgb": [236, 236, 228], "copper_finish": "hasl", "corner_radius": 14.2, "mounting_holes": true},
  "components": [{
    "id": "c004", "designator": "D2", "type": "diode", "footprint_type": "diode",
    "footprint_x": 512.0, "footprint_y": 300.0, "x": 512.0, "y": 300.0, "w": 38, "h": 19, "fp_w": 38, "fp_h": 19,
    "expected_rotation": 90, "actual_rotation": 270, "polarized": true, "present": true, "on_footprint": true, "pin_count": 2,
    "pads": [{"cx": 512.0, "cy": 277.0, "w": 12, "h": 20, "rotation": 90, "shape": "rect", "solder": "ok", "damaged": false}],
    "label_x": 512.0, "label_y": 262.0, "label_size": 15, "color_variant": 1, "marking": "", "surface_damage": null}],
  "test_pads": [{"id": "tp0", "cx": 140, "cy": 700, "r": 8}],
  "traces": [[[100, 200], [300, 200], [300, 260]]],
  "defects": [{"id": "d00", "category": "reversed_polarity", "group": "assembly", "affected_component_ids": ["c004"],
               "geometry": {"component_type": "diode"}, "severity": "severe", "severity_metric": {"rotation_error_deg": 180},
               "description": "D2 polarity marker is opposite to the silkscreen polarity mark"}],
  "lighting": {"intensity": 0.97, "direction_deg": 131, "gradient": 0.12, "glare_strength": 0.0, "glare_x": 0.4, "glare_y": 0.6,
               "glare_radius": 0.16, "shadow_length": 4.2, "color_temp": 0.1},
  "camera": {"rotation_deg": 1.8, "scale": 0.98, "tx": 2.1, "ty": -3.0, "perspective": 0.01, "corner_jitter": [[3, -2], [1, 4], [-2, 2], [0, -3]]},
  "occluders": [{"kind": "cable", "polygon": [[0, 400], [210, 395], [210, 420], [0, 425]], "color_rgb": [20, 20, 20]}],
  "quality": {"blur_sigma": 0.4, "noise_std": 2.1, "downscale": 1.0, "jpeg_quality": null},
  "background": {"kind": "mat", "rgb": [38, 62, 74]},
  "density": "medium", "difficulty_target": "medium"
}
```

Coordinates in the spec are board-plane canvas pixels (before the homography). Rotations are degrees clockwise in image space.

## RenderAnnotations

Per component: `bbox` (visible, image px `[x1,y1,x2,y2]`), `full_bbox`, `centroid`, `area_px`, `visible_fraction`,
`footprint_bbox`, `footprint_visible_fraction`, `label_bbox`, `label_visible_fraction`, `label_height_px`,
`polarity_vector` (unit vector body centre → polarity marker in image space), `mask_value`.
Per defect: `bbox`, `centroid`, `area_px`, `visible_fraction`, `contrast`, `observable`, `rejection_reason`,
`severity`, `severity_metric`, `mask_value`. Plus `homography` (3×3), `board_polygon`, `quality_metrics`, renderer settings.

## Question record

```json
{
  "question_id": "ds_..._PCB_00007_Q02", "image_id": "ds_..._PCB_00007", "capability": "counting",
  "difficulty": "medium", "difficulty_score": 0.21, "question_text": "How many diodes are visible on the board (count every body, mounted or not)?",
  "answer_type": "integer", "options": null, "answer_schema": null, "evaluation_method": "numeric_exact",
  "template_id": "cnt_type", "template_version": "1.0.0", "split": "train", "set_kind": "standard", "pair_key": null, "reasoning_steps": 1,
  "gold_answer": 4, "evidence_instances": ["c004", "c009", "c013", "c017"], "image_evidence": {"bbox": [210, 180, 790, 640]}
}
```

`gold_answer`, `evidence_instances` and `image_evidence` live in the separate `reference_answers` table and appear only
in inspector views and gold-bearing exports. Answer types: `integer`, `yes_no`, `choice`, `label`, `bbox` (normalised
0–1), `structured` (object with `answer_schema`).

## COCO export

Categories 1–7 are component types, 100–114 defect categories. Each annotation carries `bbox` `[x,y,w,h]`, `area`,
polygon `segmentation` from the warped visible mask, plus `instance_id`/`designator`/`visible_fraction` or
`defect_id`/`observable`/`severity`.

## Chart samples (`domain = "chart"`)

`image_samples.domain` is `pcb` (default) or `chart`. Older SQLite databases get the column through an additive
migration in `init_db`. Chart samples have no masks (`instance_mask_path` / `defect_mask_path` are null).
`scene_specifications.spec` holds the `ChartSpec` (exact values, labels, colours, axis range, knobs) and
`render_annotations` holds `ChartAnnotations` (pixel boxes of bars, points and slices, text boxes with readability,
legend box, legend-occluded elements, quality metrics). Chart questions use capabilities prefixed `chart_` and the
answer types `choice`, `integer`, `number`, `ranking` and `text`. Their reference answers carry
`derivation = "chart_spec_ground_truth"` and tags such as `chart_type`, `axis_span`, `gap_frac`, `percent` and
`tol_scale`. The dataset ZIP adds `chart_annotations.json`. See [CHARTS.md](CHARTS.md).
