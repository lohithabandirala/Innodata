# Evaluation protocol

1. Select a completed dataset and one or more registered models whose credentials are present on the backend.
2. Select questions (capabilities, splits, question sets, optional stratified `max_questions` cap) and repeats.
3. For every (model, repeat, question): load the PNG, build the prompt from `PublicQuestion` only, call the provider.
4. Store the raw response text unchanged, plus latency, token usage and the provider settings actually used.
5. Parse tolerantly, normalise to the answer type, score against the protected reference, classify failures.
6. Aggregate per model; persist an `EvaluationScore` and expose analytics, exports and the report.

## Prompt

System prompt (hash stored per run): answer only from the image; return one JSON object with `answer` (required),
`confidence` (0–1), optional `evidence_bbox` (normalised) and optional one-sentence `evidence_description`; no
step-by-step reasoning. The user message holds the question text and an answer-format line (allowed options for
choice questions, key schema for structured ones). Wording and image bytes are identical across providers.

## Provider settings

| Provider | Endpoint | Determinism |
|---|---|---|
| OpenAI | `POST /v1/chat/completions`, `image_url` data URI, `detail: high`, `response_format: json_object` | `temperature: 0` (dropped automatically if a model rejects it; logged) |
| Gemini | `POST /v1beta/models/{model}:generateContent`, `inline_data`, `responseMimeType: application/json` | `temperature: 0`; optional `thinkingBudget` |
| Anthropic | `POST /v1/messages`, base64 image block | `temperature: 0` |
| OpenRouter / OpenAI-compatible | `/chat/completions` on the configured base URL | `temperature: 0` |
| Mock random / constant | none (never sees image or gold) | deterministic by question id + repeat |

Retries: up to `PROVIDER_MAX_RETRIES` on 408/409/425/429/5xx/529 and transport errors with exponential backoff,
honouring `Retry-After`. Timeouts are recorded as `timeout`. Non-retryable HTTP errors are `api_error`.

## Parsing and normalisation

Order: JSON object (also inside code fences or surrounded by text, with a lenient repair pass) → structured object
without `answer` wrapper → refusal detection → single-candidate free-text fallback (`fallback_text_parse` note).
Normalisers: integers (digits or number words), yes/no, choices (exact, snake-case, synonyms such as “top-left”,
“electrolytic capacitor”; ambiguous matches rejected), labels (`R12`), bboxes (lists, dicts, strings; pixel coordinates
normalised by image size), structured objects (every key required). Anything unmappable is `invalid_format` and scores 0.

## Scoring

| Answer type | Rule |
|---|---|
| integer | exact match; absolute error kept for MAE |
| yes/no, choice | exact match after normalisation |
| label | case-insensitive exact |
| bbox | IoU ≥ 0.5 (configurable) counts as correct; IoU stored |
| structured | every field exact; count error kept when present |

Capability metrics: recognition accuracy + macro P/R/F1 over types; defect detection accuracy, binary P/R/F1 (positive =
defect present) and macro P/R/F1 over defect types; counting exact accuracy + MAE; localization mean IoU, IoU@0.5 and
region accuracy; orientation, spatial, comparative, multi-step accuracy. Robustness: accuracy per condition and retention
vs original. Calibration: Brier score and 10-bin ECE. Counterfactual: pair accuracy and answer-change sensitivity.
Repeats: per-question answer agreement.

**Overall score (0–100)** = weighted mean of capability accuracies (macro over capabilities), weights from
`config/models.yaml` (default 10/15/15/15/10/15/10/10). Weights are renormalised over capabilities present and missing
ones are listed. 95% CI by bootstrap (1000 resamples within each capability). These weights are the benchmark's chosen
policy, not a universal standard.

## Failure classification

`api_failure`, `invalid_response_format` (incl. refusals) first; then by capability and answer comparison: recognition →
`incorrect_object_type`; defect yes/no → `defect_not_detected` (missed) or `unsupported_or_hallucinated_observation`
(false alarm); defect type → `incorrect_defect_classification`; counting → `object_missed` (under-count),
`unsupported_or_hallucinated_observation` (non-zero on gold 0) or `counting_error`; localization → `incorrect_position`;
orientation → `incorrect_orientation`; spatial → `incorrect_spatial_relation`; multi-step → the first wrong field's
category (count, type, position) or `reasoning_failure`; comparative → `reasoning_failure`.

## Reporting rules

The leaderboard shows only models with completed results; ranks only for non-mock models. Mock runs carry a MOCK badge
and a demo-mode notice in reports. Real-image transfer datasets are reported separately. Reports contain only stored
numbers plus fixed methodology/limitations text.
