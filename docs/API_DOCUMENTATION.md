# API

Interactive OpenAPI docs: `http://127.0.0.1:8000/docs` (Swagger) and `/redoc`. 🔒 = requires `X-Inspector-Token`
when `INSPECTOR_TOKEN` is set.

## Generation & datasets
| Method | Path | Notes |
|---|---|---|
| GET | `/api/generation/defaults` | default `GenerationConfig` + renderer availability |
| POST | `/api/datasets/generate` | body `GenerationConfig`; 202, runs in background; 429 if two generations already running |
| GET | `/api/datasets` · `/api/datasets/{id}` | status, progress, stats, versions |
| DELETE | `/api/datasets/{id}` | cascades to samples/questions/responses |
| GET | `/api/datasets/{id}/samples` | filters `split, defect, difficulty, capability, defective, search, set_kind, limit, offset` |
| GET | `/api/samples/{id}` | metadata; 🔒 adds `scene_spec` and `render_annotations` |
| GET | `/api/samples/{id}/image?kind=image` | model-visible PNG |
| GET | `/api/samples/{id}/image?kind=overlay&layers=component_boxes,defect_boxes,instance_masks,defect_masks` 🔒 | |
| GET | `/api/samples/{id}/image?kind=instance_mask|defect_mask` 🔒 | 16-bit PNGs |
| GET | `/api/samples/{id}/questions?include_gold=true` 🔒 | |
| POST | `/api/datasets/import-real` | `{folder_name, max_images, split_filter}` — folder under `generated_data/imports/` |

## Questions
| POST | `/api/questions/generate` | `{dataset_id, questions_per_image, seed, capabilities}` appends new questions recomputed from stored scenes |
|---|---|---|
| GET | `/api/questions` | public fields only; filters `dataset_id, capability, difficulty, split, set_kind` |
| GET | `/api/questions/{id}?include_gold=true` 🔒 | |

## Human review
| GET | `/api/review/sample?dataset_id&n&seed` 🔒 | stratified sample with gold |
|---|---|---|
| POST | `/api/review` 🔒 | `{question_id, reviewer, verdict: ok|flagged, flags[], reviewer_answer?, comment?}` |
| GET | `/api/review/summary?dataset_id` | counts, flags, OK rate, blind-answer agreement |

## Models
| GET | `/api/models` | registry with `ready` (credentials present) |
|---|---|---|
| POST | `/api/models/configure` | `{provider, model_id, display_name?, base_url?, api_key_env?, settings}` — secrets rejected |
| POST | `/api/models/reload` | re-sync `config/models.yaml` |
| GET | `/api/providers/status` | per-provider configured flag |

## Evaluations
| POST | `/api/evaluations/run` | `{dataset_id, model_ids[], capabilities?, splits?, set_kinds?, max_questions?, repeats, concurrency, force_new}`; returns `created:false` with the existing run for duplicates; 400 if a model lacks credentials |
|---|---|---|
| GET | `/api/evaluations` · `/api/evaluations/{id}` | record, versions, settings, scores |
| GET | `/api/evaluations/{id}/progress` | processed/correct/incorrect/failed/tokens/cost |
| POST | `/api/evaluations/{id}/cancel` | |
| GET | `/api/evaluations/{id}/results` 🔒 | per-response rows incl. raw text, parsed answer, gold, failure category |

## Analytics
| GET | `/api/analytics/overview` | totals and distributions from the DB |
|---|---|---|
| GET | `/api/analytics/leaderboard?dataset_id&include_mock` · `/api/analytics/leaderboard.csv` | latest completed run per (dataset, model) |
| GET | `/api/analytics/capabilities` | per-model capability metrics, difficulty, calibration, confusion, IoU, counting errors, robustness, counterfactual |
| GET | `/api/analytics/robustness` · `/api/analytics/difficulty` | |
| GET | `/api/analytics/failures?run_id&model_id&capability&failure_category` 🔒 | failure gallery |
| GET | `/api/analytics/compare/{question_id}` 🔒 | same question across models/repeats |

## Export
| GET | `/api/export/dataset/{id}?include_gold=true` 🔒 | ZIP (PNG, masks, scenes, annotations, JSONL/JSON/CSV questions, COCO, manifest) |
|---|---|---|
| GET | `/api/export/evaluation/{run_id}` 🔒 | ZIP (experiment.json, scores.json, responses.csv/jsonl) |
| GET | `/api/export/report/{run_id}?format=markdown|json` | research report (completed runs only) |

Errors: 400 validation/selection, 403 inspector gate, 404 unknown ids, 409 state conflicts, 422 schema validation, 429 generation concurrency.
