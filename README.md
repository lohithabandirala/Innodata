# BoardSight-Bench

**Benchmarking visual intelligence in frontier multimodal AI models.**

BoardSight-Bench is a research platform that asks: *can vision-language models genuinely understand complex
industrial images, or do they only recognise familiar objects?* It procedurally generates printed-circuit-board
(PCB) scenes, injects controlled defects, renders them with pixel-exact masks, generates template questions whose
reference answers are computed **independently of every evaluated model**, evaluates multimodal models through
provider adapters, scores them objectively and diagnoses their failures in a research dashboard.

> Synthetic benchmark. Results on these images are **not** equivalent to industrial deployment performance.

**Two image domains, one evaluation stack.** The same pipeline also generates **synthetic charts** (bar, line and pie)
with known data values. It asks 17 kinds of template questions (tallest bar, value of a category, difference, count
above a threshold, ranking, highest series at x, trend, largest slice, slice percentage, title and legend reading) and
auto-verifies the answers against the chart specification. A dataset can contain PCB boards, charts, or both, and
analytics break accuracy down by chart type and question template. See [docs/CHARTS.md](docs/CHARTS.md).

| Feature | PCB boards | Charts |
|---|---|---|
| Seeded procedural generator | scene graph, 7 component types, 15 defect injectors | bar (vertical/horizontal, grouped), line (multi-series), pie |
| Pixel annotations | instance + defect masks, bboxes | bboxes of every bar / point / slice, text boxes + readability |
| Ground truth | scene-graph engine | exact spec values (`chart_generator/ground_truth.py`) |
| Templates | 29 in 8 capabilities | 17 in 7 chart capabilities |
| Ambiguity rejection | visibility, uniqueness, leakage | near-ties, hidden labels, legend occlusion, flat trends, threshold margins |
| Scoring | exact / IoU / structured | exact + normalised labels, numeric tolerance (`config/charts.yaml`), Kendall τ ranking, normalised text |
| Robustness | 8 rendering conditions | original / JPEG / noise / blur / low resolution |

```
scene spec (seeded) ──► defect injection ──► renderer (image + instance/defect masks, same homography)
        │                                                    │
        └──────────► ground-truth engine ◄───────────────────┘
                              │
                   template question generator ──► validation (visibility, uniqueness, leakage)
                              │
      protected reference answers            model-visible question (image + text only)
                              │                         │
                              └──► scoring ◄── provider adapters (OpenAI · Gemini · Anthropic · OpenAI-compatible · mock)
                                       │
                         analytics · leaderboard · failure gallery · reports
```

## Project structure

```
boardsight-bench/
├── backend/
│   ├── app/
│   │   ├── api/                  FastAPI routers (datasets, questions, review, models, evaluations, analytics, export)
│   │   ├── core/                 settings (.env), versions, JSON logging
│   │   ├── database/             SQLAlchemy engine/session (SQLite default, PostgreSQL-compatible)
│   │   ├── models/               ORM entities (11 required + HumanReview + ReferenceAnswer)
│   │   ├── schemas/              Pydantic SceneSpec / RenderAnnotations / GenerationConfig
│   │   ├── synthetic_generator/
│   │   │   ├── components/       7 component types + pads/solder joints, footprints, polarity markers
│   │   │   ├── scene_graph/      seeded layout, labels, traces, test pads, lighting/camera/quality sampling
│   │   │   ├── defects/          15 defect injectors with feasibility + severity rules
│   │   │   └── renderers/        Pillow/OpenCV renderer (default) + optional Blender backend scaffold
│   │   ├── chart_generator/      chart specs, matplotlib renderer, spec-only ground truth, 17 chart templates
│   │   ├── ground_truth/         independent answer engine (counting, regions, orientation, spatial, board-level)
│   │   ├── question_generation/  29 deterministic templates in 8 capabilities, validation, difficulty
│   │   ├── dataset_management/   pipeline, counterfactual pairs, robustness variants, splits, manifest
│   │   ├── evaluation/           prompting, provider adapters, parsing, scoring, runner, registry
│   │   ├── services/             analytics, report, exports (ZIP/COCO/CSV/JSONL), overlays, real-image import
│   │   └── main.py
│   ├── tests/                    131 tests (20 for charts in test_charts.py)
│   ├── generated_data/           images, masks, scene/annotation JSON, SQLite DB (git-ignored)
│   └── requirements.txt
├── frontend/                     React + TypeScript + Vite + Tailwind + Recharts + Lucide
│   └── src/{pages,components,charts,hooks,services,layouts,lib}
├── config/models.yaml            model registry + scoring policy (weights, IoU threshold)
├── config/generation.yaml        default demo dataset configuration
├── config/charts.yaml            chart generation knobs, ambiguity margins, numeric tolerance, chart weights
├── docs/                         ARCHITECTURE, METHODOLOGY, EVALUATION_PROTOCOL, DATASET_SCHEMA, API_DOCUMENTATION
├── scripts/                      generate_dataset.py (--domain pcb|chart|both), generate_charts.py, run_evaluation.py, blender_render_scene.py
├── .env.example · docker-compose.yml · LICENSE
```

## Installation

Requirements: Python 3.11+ and Node 18+ (20 recommended). No GPU needed.

```bash
cd boardsight-bench
cp .env.example .env                 # add any provider keys you have (all optional)

# backend
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r backend/requirements.txt

# frontend
cd frontend && npm install && cd ..
```

## Environment variables

| Variable | Purpose |
|---|---|
| `OPENAI_API_KEY` | OpenAI models (Chat Completions with image input) |
| `GEMINI_API_KEY` | Google Gemini (`generateContent`) |
| `ANTHROPIC_API_KEY` | Anthropic Claude (Messages API) |
| `OPENROUTER_API_KEY` | OpenRouter (OpenAI-compatible) |
| `OPENAI_COMPATIBLE_BASE_URL`, `OPENAI_COMPATIBLE_API_KEY` | vLLM / LM Studio / any OpenAI-compatible VLM server |
| `INSPECTOR_TOKEN` | If set, gold answers, overlays, results and exports require header `X-Inspector-Token` (enter it in the dashboard sidebar) |
| `DATABASE_URL` | SQLAlchemy URL (default SQLite in `backend/generated_data/`) |
| `BOARDSIGHT_DATA_DIR` | where images/masks are written |
| `PROVIDER_TIMEOUT_S`, `PROVIDER_MAX_RETRIES` | provider call policy |

Keys are read only by the backend. The frontend never sees them and `POST /api/models/configure` refuses secrets.

## Run

```bash
# terminal 1 — API on :8000 (Swagger at http://127.0.0.1:8000/docs)
cd backend && uvicorn app.main:app --reload --port 8000

# terminal 2 — dashboard on :5173 (proxies /api to :8000)
cd frontend && npm run dev
```

Single-process alternative: `cd frontend && npm run build`, then start only the backend and open
http://127.0.0.1:8000 — FastAPI serves `frontend/dist`.

Docker: `docker compose up --build` → dashboard http://localhost:5173, API http://localhost:8000.

## Generate the first dataset

From the dashboard: **Dataset Studio → Start generation** (defaults = demo config).
Or from the CLI (≈40 s on a laptop CPU):

```bash
python scripts/generate_dataset.py                  # 50 images, ~200 validated questions
python scripts/generate_dataset.py --images 300 --questions-per-image 6 --seed 11 --name large
```

The demo config yields 34 standard boards (≈25% defect-free controls), 4 counterfactual pairs and one robustness
board rendered under 8 conditions; splits are assigned per board-design group (train/validation/test ≈ 60/20/20).

## Generate a chart dataset

```bash
python scripts/generate_charts.py --images 60 --seed 7                    # bar / line / pie, ~5 questions each
python scripts/generate_dataset.py --domain both --images 50 --chart-images 40   # PCB boards + charts in one dataset
python scripts/run_evaluation.py --models mock:random-baseline --domains chart    # evaluate chart questions only
```

Dashboard: **Dataset Studio → Image domain → Charts** (or *PCB + charts*), then choose the chart types and robustness
sets. Example: a bar chart rendered from the spec `{Rome: 11.5, Lima: 11.0, Cairo: 3.3, Seoul: 5.9, Madrid: 16.7}`
gets the question *"Which category has the tallest bar?"*. The gold answer is `Madrid`, computed as `argmax` over the
spec values with no model involved. A reply of `{"answer": "the Madrid bar"}` is normalised to `Madrid` and scored
correct. If two bars were within 4% of the axis span, the question would be rejected as a near-tie.

<img src="docs/screenshots/chart_bar_example.png" width="420" alt="synthetic bar chart"> <img src="docs/screenshots/chart_line_example.png" width="420" alt="synthetic line chart">

## Configure a multimodal model

1. Put the key in `.env` (e.g. `OPENAI_API_KEY=sk-...`) and restart the backend.
2. Edit `config/models.yaml` so `model_id` is a model the provider currently serves (IDs there are examples, not
   assumptions), or register one in **Evaluation Lab → register model** / `POST /api/models/configure`.
3. Optional per-model settings: `temperature`, `max_tokens`, `json_mode`, `image_detail`, `thinking_budget`,
   `pricing: {input_per_mtok, output_per_mtok}` for cost estimates.
4. `python scripts/run_evaluation.py --list-models` shows which models are READY.

For a local open-source VLM: `vllm serve Qwen/Qwen2.5-VL-7B-Instruct --port 8001`, set
`OPENAI_COMPATIBLE_BASE_URL=http://localhost:8001/v1`, and use the `vllm:local-vlm` registry entry.

## Run the first evaluation

Dashboard: **Evaluation Lab** → choose dataset, tick models, categories, repeats → **Run evaluation**. Progress,
correct/incorrect/failed counts, duration, tokens and estimated cost update live. Results land in **Leaderboard**,
**Research Analysis**, **Experiments** and **Research Report**.

CLI:

```bash
python scripts/run_evaluation.py --models mock:random-baseline mock:constant-baseline   # demo mode, no keys
python scripts/run_evaluation.py --models openai:gpt-4.1 gemini:gemini-2.5-flash --max-questions 60
```

Mock baselines (random / constant answers) never see the image or the gold answer. They are labelled MOCK
everywhere, flagged in reports, and never ranked.

## Tests

```bash
cd backend && python -m pytest -q          # 131 passed (111 PCB/platform + 20 chart)
cd frontend && npm run build               # tsc type-check + production build
```

Covered: seed reproducibility (scene JSON and pixels), mask ↔ annotation correspondence, annotations following the
camera homography, occlusion visibility, every one of the 15 defect categories rendered and observable, missing parts
leaving empty pads, solder bridges covering separate pads, no conflicting defects, ground-truth counting / regions /
orientation / spatial / nearest / ambiguity rejection, reproducible reference answers, all 8 capabilities present, a
working fixture for each of the 29 templates, no answer leakage, evidence visibility, counterfactual pairs differing
only in the intended property, robustness variants preserving ground truth, tolerant parsing (JSON, fences, extra
text, invalid JSON, refusals), invalid answers never scored correct, scoring and failure classification, macro
averaging, calibration and bootstrap CIs, provider request shapes, retries on 429, persistent 5xx, timeouts,
temperature-unsupported adaptation, gold never reachable by providers, API end-to-end (generation, splits without
design leakage, inspector gating, mock evaluation, dedup of identical runs, leaderboard rules, report, ZIP/COCO/CSV
exports, failure gallery, cross-model comparison, human review agreement, path-traversal protection, real-image import).
Chart tests (`test_charts.py`): determinism by seed (spec and pixels), tallest/shortest bar = argmax/argmin of the spec
values (checked against rendered pixel heights too), value / difference / count / pie-percentage gold, trend and
highest-series gold, rejection of near-ties, exact pie ties, hidden labels, threshold-adjacent values, flat trends and
legend-occluded evidence, numeric tolerance, number/text/ranking parsing, Kendall τ, oracle answers scoring 100%,
the chart system prompt, robustness sets sharing gold answers, and an end-to-end mixed PCB + chart dataset with a mock
evaluation, API filters, chart overlays and ZIP export.

## Limitations

- No frontier-model results are included: this build environment had no provider keys, so only adapters (unit-tested
  against mocked HTTP) and mock baselines were exercised. The first real run is yours.
- The default renderer is a 2.5D technical renderer (Pillow/OpenCV), not photorealistic 3D. Blender was not installed;
  the Blender backend is a detected-at-runtime scaffold whose output ingestion is not implemented.
- Provider adapters call the documented REST endpoints directly via `httpx` (the official SDKs wrap the same
  endpoints); swap in SDK clients inside `evaluation/providers/adapters.py` if you prefer.
- Template questions carry answer priors. In the demo dataset an always-"yes" constant baseline scores 81% on orientation
  because most mounted parts are correctly oriented; read every capability against the mock constant/random baselines
  (or rebalance by raising the defect rate / adding orientation counterfactual pairs).
- Difficulty thresholds and capability weights are documented policies, not universal constants.
- Charts use a single matplotlib style. Stacked bars, scatter plots, dual axes and real-world chart images are not
  covered yet, and label readability is checked geometrically, not perceptually (see docs/CHARTS.md).
- Real-image transfer (VisA) supports only defect presence and single-region defect boxes; all other capabilities are
  reported as unsupported.
