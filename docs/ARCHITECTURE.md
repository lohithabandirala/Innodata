# Architecture

## Modules and responsibilities

| Layer | Package | Responsibility |
|---|---|---|
| Scene generation | `synthetic_generator/scene_graph` | Seeded board geometry, component placement with keep-outs, silkscreen labels/polarity marks, traces, test pads, mounting holes; lighting/camera/quality/background/occluder sampling |
| Component library | `synthetic_generator/components` | Footprints (pads), body sizes, polarity/pin-1 marker geometry for 7 component types; pads and solder joints are rendered per footprint |
| Defects | `synthetic_generator/defects` | 15 injectors, each with feasibility checks, conflict prevention (one defect per component, no overlapping defect regions) and a geometric severity metric |
| Rendering | `synthetic_generator/renderers` | `PillowRenderer`: board plane at 2× supersampling → downsample → lighting → homography → occluders → degradation. Masks are rasterised in the board plane and warped with the *same* homography (nearest neighbour). `BlenderRenderer`: runtime-detected optional backend |
| Charts | `chart_generator/` | Second image family: seeded `ChartSpec` → matplotlib render + pixel annotations → spec-only `ChartGroundTruth` → 17 templates (see CHARTS.md). Stored as `ImageSample(domain="chart")`, scored by the shared runner |
| Ground truth | `ground_truth/engine.py` | Pure functions over `SceneSpec` + `RenderAnnotations`; every query returns a unique answer or raises `Ambiguous` |
| Questions | `question_generation` | 29 templates in 8 capabilities; generic validation; difficulty from measured properties |
| Datasets | `dataset_management` | Pure pipeline (`pipeline.py`) and persistence (`service.py`): counterfactual pairs, robustness variants, group-level splits, manifest, checksums |
| Evaluation | `evaluation` | `PublicQuestion` prompt builder (no gold field), provider adapters, tolerant parser, provider-independent scoring, background runner, model registry |
| Services | `services` | Analytics, report builder, exports (ZIP, COCO, JSONL, CSV), overlay rendering, real-image import |
| API | `api` | FastAPI routers, inspector gate, input validation |
| Dashboard | `frontend/` | 9 pages (8 required + Human QA) |

## Ground-truth isolation

- `questions` holds only model-visible fields; `reference_answers` (1:1) holds gold, evidence instances, evidence bbox.
- The runner builds a `PublicQuestion` dataclass (id, text, answer type, options, schema) — it has no gold field, so a
  reference answer cannot reach a provider by construction. A test asserts this.
- Gold answers, overlays, results, failure gallery and exports are gated by `INSPECTOR_TOKEN` when it is set.

## Long-running work

Dataset generation and evaluation runs execute in background threads with their own DB sessions and persist progress
(`datasets.progress`, `evaluation_runs.processed/correct/incorrect/failed`). The UI polls progress endpoints. Runs are
idempotent (hash of dataset, models, filters, repeats); identical requests return the existing run unless
`force_new`. Responses are unique per (run, question, model, repeat), so an interrupted run can be resumed. On restart,
jobs left in `running` are marked `failed` (tracked failed jobs).

## Rendering backends

`get_renderer(name)` returns an object with `render(SceneSpec) -> RenderResult(image, instance_mask, defect_mask,
annotations)`. A new backend only has to produce the RGB image and instance/defect index masks; annotation
derivation (bboxes, visibility, polarity vectors, observability) should reuse `PillowRenderer._annotate`. The Blender
scaffold (`scripts/blender_render_scene.py`) builds meshes with `pass_index = component index + 1` so its IndexOB pass
maps directly to the instance mask convention.

## Extending

- **New component type**: add footprint/body in `components/library.py`, drawing in `PillowRenderer._body`, prefix + display name.
- **New defect**: write an injector returning a `DefectSpec`, add drawing + mask in the renderer, add to `DEFECT_TYPES`.
- **New question template**: add a `t_*` method that calls the ground-truth engine, register it in `TEMPLATES`, add a fixture in `tests/test_questions.py`.
- **New provider**: subclass `BaseVisionModel` (`build_request`, `extract`), register in `PROVIDERS`, add to `config/models.yaml`.
- **New image family**: implement a spec builder, renderer and ground truth, persist rows with a new `ImageSample.domain`, and prefix the capabilities (as `chart_generator/` does with `chart_*`). The runner, parser, scorer and analytics are domain-agnostic.

## Database

SQLite by default; all types are portable (`JSON`, `DateTime(timezone=True)`), so `DATABASE_URL=postgresql+psycopg://…`
works unchanged. Cascades: dataset → samples → (scene, annotations, questions → reference, reviews); run → responses, scores, reports.
