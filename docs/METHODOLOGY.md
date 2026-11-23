# Methodology

## Research question and hypotheses

Can frontier VLMs genuinely understand complex industrial images? The benchmark tests the hypothesis that models may
recognise familiar parts yet fail at exact counting, fine-grained defect identification, spatial relations,
orientation, precise localization, multi-step reasoning, robustness to degradation/occlusion, and generalisation to
unseen layouts. Each hypothesis maps to measurable quantities:

| Hypothesis | Measurement |
|---|---|
| Recognition ≠ understanding | Recognition accuracy vs counting/orientation/spatial accuracy on the same images |
| Exact counting | Counting exact-match accuracy, MAE, signed error distribution |
| Fine-grained defects | Defect-type confusion matrix; binary P/R/F1 |
| Spatial relations | Relation / nearest / between accuracy |
| Orientation | Polarity, pin-1 and rotation questions; counterfactual polarity pairs |
| Localization | IoU distribution, IoU@0.5, quadrant accuracy |
| Multi-step reasoning | Structured exact-answer accuracy |
| Degradation & occlusion | Accuracy retention across 8 controlled conditions |
| Genuine visual sensitivity | Counterfactual pair accuracy and answer-change sensitivity |
| Generalisation to unseen layouts | Split by board design; compare train/validation/test accuracy |

## Scene generation

Each board is a seeded `SceneSpec`: board size/colour/finish, component inventory (resistor, electrolytic capacitor,
diode, SOIC IC, pin-header connector, SOT-23 transistor, SMD inductor), footprints with pads and solder state,
silkscreen designators and polarity marks (diode cathode bar, capacitor “+”, IC pin-1 dot), copper traces, test pads,
lighting, camera, image quality, background and occluders. Placement uses rejection sampling with keep-out rectangles
so footprints and labels never overlap.

Silkscreen markings are what make assembly defects *visually* decidable without access to a reference board: a
footprint labelled `R3` carrying a diode body is a wrong component; a diode band opposite the silkscreen bar is reversed.

## Defects (15 categories)

Physical: scratch, damaged pad, solder bridge, solder contamination (stray balls), surface contamination (flux/grime),
missing solder (bare copper pads), damaged component surface (chipped package corner).
Assembly/logical: missing, extra, misplaced, misaligned, reversed polarity, incorrect IC orientation, rotated, wrong component.

Rules: one defect per component; defect regions do not overlap; bridges only on present, correctly placed ICs; missing
and misplaced parts leave visible pads with unreflowed paste; extra parts are placed on bare board away from
footprints. Severity is geometric (scratch length, damaged-area fraction, bridged-pin count, offset ratio + skew angle,
ball count, stain radius, unsoldered-pad fraction).

**Observability** is verified from rendered pixels: visible defect area ≥ 30 px, ≥ 70% of the defect mask visible after
occlusion, mean RGB contrast vs a surrounding ring ≥ 9 for physical defects, polarity defects rejected under heavy blur,
and reference markings (labels, footprints) visible. Unobservable defects stay in the spec but are flagged, and any
question whose answer would depend on them is rejected.

## Rendering and annotation correspondence

The board plane is drawn at 2× supersampling with textured solder mask, traces, pads with fillet highlights,
silkscreen, soft directional shadows and component bodies, then downsampled. Lighting applies a directional gradient,
colour temperature and an optional specular glare lobe. A homography (rotation, scale, translation, corner jitter for
perspective) warps the image. Instance, footprint, label and defect masks are rasterised in the board plane and
warped with the identical homography using nearest-neighbour interpolation; occluder pixels are then removed. All
image-space facts — bboxes, centroids, visible fractions, label heights, polarity direction vectors — are computed from
these warped masks, so annotations follow the image exactly (tested). Degradations (resolution loss, blur, noise) are
applied after annotation geometry is fixed and keep the image size, so coordinates remain valid.

## Ground truth

The engine answers only from the spec and warped masks. Uniqueness safeguards:

- **Visibility**: a component counts as visible at ≥ 70% mask visibility (configurable). Partially visible parts make a count ambiguous.
- **Region margin**: points within 4.5% of the board size from a split line are ambiguous for half/quadrant questions.
  The dominant-quadrant query uses interval bounds: the winner must win even if every boundary component is assigned against it.
- **Spatial margin**: above/below and left/right need ≥ 24 px separation; nearest needs d1 < 0.8·d2; “between” needs
  exactly one part on the segment and no near-misses.
- **Orientation**: rotation equality modulo 360° for polarized parts and 180° for non-polarized; directions within 20° of a diagonal are rejected.
- **Labels**: label-referencing questions need ≥ 95% label visibility and ≥ 8 px rendered height.

## Questions (8 capabilities, 29 templates)

Recognition (type at label / at coordinate / nearest the IC); defect detection (any defect, specific category,
single defect type in a quadrant); counting (by type, by half, empty footprints, solder bridges); localization
(quadrant of a unique defect, defect bbox, component bbox); orientation (polarity, cathode direction, IC pin-1, rotated
across pads, seated on pads); spatial (above/below, left/right, nearest label, between); comparative (half with more,
signed difference, quadrant with most defects, which type is more numerous); multi-step (count in half + any assembly
problem, missing part type + quadrant, full placement-constraint check, densest quadrant + anomaly).

Every candidate passes generic validation: allowed answer type, gold present, choice gold within options, evidence
bbox inside the image, normalised bbox valid, evidence instances visible/observable, and no answer leakage in the text.
Rejected candidates are counted per template and reason and stored in dataset stats.

## Difficulty

`visual_difficulty` ∈ [0,1] is a weighted sum of measured properties: component density, blur σ, noise σ, glare
strength, perspective + camera rotation, resolution loss, occluded fraction and evidence size (small evidence is
harder). Question score = visual + 0.20 × (reasoning steps − 1). Levels: easy < 0.14 ≤ medium < 0.28 ≤ hard; expert
when ≥ 3 reasoning steps on a visual score ≥ 0.15, or score ≥ 0.55. These thresholds are a documented policy.

## Counterfactual and robustness sets

Counterfactual pairs: identical seed, layout, lighting and camera; one property changes (diode reversal, one resistor
missing, one solder bridge, one extra capacitor, one shifted part). Identical question wording on both images; the
pair is kept only if every paired gold answer changes and the injected defect is observable.

Robustness: one clean defective board rendered as original, low light, high glare, blur, 12° rotation, noise, 0.42×
resolution, and occlusion. The same parameterised questions are re-derived on each variant from its own warped masks;
questions whose evidence is destroyed are dropped for that variant, and a variant losing more than half of its
questions causes the whole board to be regenerated.

## Splits and leakage

Splits are assigned per group: a standard board's design, a counterfactual pair, or a robustness board with all its
variants. Groups are shuffled with a seed derived from the dataset seed and allocated by proportion, guaranteeing at
least one group per split when possible. Tests assert that no group appears in two splits.

## Human QA

The review page draws a stratified sample (capability × difficulty). Reviewers answer blind, reveal the reference,
and flag unclear images, rendering errors, ambiguous questions, wrong annotations, invisible defects or wrong
reference answers. The summary reports review count, flag counts, OK rate and blind-answer agreement with gold.

## Real-image transfer

`POST /api/datasets/import-real` imports a VisA-format folder (`image_anno.csv`). Only official labels/masks are used:
defect presence (yes/no) and, when a mask has a single connected region, a defect bounding box. Other capabilities
are recorded as unsupported. These datasets are tagged `real_transfer` and reported separately.
