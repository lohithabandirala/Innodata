# BoardSight-Bench Research Report
_Run `run_20261123034408_c90169` on dataset `demo` v1 (`ds_20261123034328_28886e`), generated 2026-11-23T03:47:18Z._

> **Demo-mode notice:** this run includes MOCK baselines (random/constant answer generators that never see the image). Their numbers are chance-level references, not frontier-model results.

## 1. Objective
Measure whether multimodal models genuinely understand complex industrial images (PCB inspection) — exact counting, fine-grained defect identification, spatial relations, orientation, localization and multi-step reasoning — rather than recognising familiar objects.

## 2. Methodology
- Scenes are procedurally generated from seeded scene specifications; defects are injected under explicit feasibility rules.
- Rendering pushes instance/defect masks through the same camera homography as the image; occluders are subtracted.
- Reference answers are computed by a deterministic ground-truth engine from the scene graph and rendered masks — no model is consulted.
- Questions come from deterministic templates; candidates whose answer is not uniquely supported by visible evidence are rejected.
- Models receive only the image and the question text, at temperature 0 where supported, and must answer in JSON.
- Overall score = weighted macro-average of capability accuracies (weights: Object recognition 10%, Defect detection 15%, Counting 15%, Localization 15%, Orientation 10%, Spatial reasoning 15%, Comparative reasoning 10%, Multi-step reasoning 10%); 95% CIs by bootstrap.

## 3. Dataset characteristics
- Images: 50 (38 defective, 12 defect-free controls)
- Questions: 196 — by capability: object_recognition: 25, defect_detection: 36, counting: 42, localization: 18, orientation: 27, spatial_reasoning: 16, comparative_reasoning: 16, multi_step_reasoning: 16
- Question difficulty: easy: 57, hard: 58, medium: 64, expert: 17
- Defects injected: incorrect_ic_orientation: 4, missing_solder: 7, extra_component: 4, damaged_pad: 3, missing_component: 4, surface_contamination: 3, damaged_component_surface: 13, misaligned_component: 5, reversed_polarity: 3, wrong_component: 4, solder_bridge: 4, solder_contamination: 2, scratch: 1, rotated_component: 8
- Counterfactual pairs: 4; robustness groups: 1; rejected question candidates: 173
- Questions evaluated in this run: 196 per model

## 4. Visual capabilities evaluated
Object recognition, Defect detection, Counting, Localization, Orientation, Spatial reasoning, Comparative reasoning, Multi-step reasoning.

## 5. Model comparison
| Model | Overall (0-100) | 95% CI | Object recognition | Defect detection | Counting | Localization | Orientation | Spatial reasoning | Comparative reasoning | Multi-step reasoning | Invalid | API fail |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| MOCK · Constant baseline (mock) | 30.89 | 27.4–34.9 | 24.0% | 72.2% | 7.1% | 0.0% | 81.5% | 18.8% | 43.8% | 12.5% | 0.0% | 0.0% |
| MOCK · Random baseline (mock) | 20.79 | 17.4–24.1 | 12.0% | 55.6% | 9.5% | 0.0% | 38.9% | 6.2% | 25.0% | 25.0% | 5.1% | 0.0% |

## 6. Category-wise findings
### MOCK · Random baseline (mock)
- Object recognition: accuracy 12.0% (n=50, CI 4%–22%); macro F1 0.11
- Defect detection: accuracy 55.6% (n=72, CI 43%–67%); binary P/R/F1 0.82/0.60/0.69
- Counting: accuracy 9.5% (n=84, CI 4%–17%); MAE 3.78
- Localization: accuracy 0.0% (n=36, CI 0%–0%); mean IoU 0.004, region acc 0.0%
- Orientation: accuracy 38.9% (n=54, CI 26%–52%)
- Spatial reasoning: accuracy 6.2% (n=32, CI 0%–16%)
- Comparative reasoning: accuracy 25.0% (n=32, CI 12%–41%)
- Multi-step reasoning: accuracy 25.0% (n=32, CI 12%–41%)
- By difficulty: easy 25.4% (n=114), expert 20.6% (n=34), hard 22.4% (n=116), medium 24.2% (n=128)
- Calibration: Brier 0.355, ECE 0.367 (n=372)

### MOCK · Constant baseline (mock)
- Object recognition: accuracy 24.0% (n=50, CI 12%–36%); macro F1 0.06
- Defect detection: accuracy 72.2% (n=72, CI 62%–82%); binary P/R/F1 0.76/1.00/0.87
- Counting: accuracy 7.1% (n=84, CI 2%–13%); MAE 1.81
- Localization: accuracy 0.0% (n=36, CI 0%–0%); mean IoU 0.004, region acc 0.0%
- Orientation: accuracy 81.5% (n=54, CI 70%–91%)
- Spatial reasoning: accuracy 18.8% (n=32, CI 6%–34%)
- Comparative reasoning: accuracy 43.8% (n=32, CI 28%–62%)
- Multi-step reasoning: accuracy 12.5% (n=32, CI 3%–25%)
- By difficulty: easy 38.6% (n=114), expert 17.6% (n=34), hard 32.8% (n=116), medium 39.1% (n=128)
- Calibration: Brier 0.250, ECE 0.148 (n=392)

## 7. Failure analysis
- MOCK · Random baseline: unsupported or hallucinated observation 51, incorrect object type 44, incorrect position 36, incorrect orientation 30, incorrect spatial relation 29, counting error 28, reasoning failure 27, defect not detected 25, invalid response format 20, object missed 6, incorrect defect classification 3
- MOCK · Constant baseline: unsupported or hallucinated observation 70, incorrect object type 40, incorrect position 38, incorrect spatial relation 26, counting error 24, reasoning failure 18, object missed 12, defect not detected 12, incorrect orientation 10, incorrect defect classification 4

## 8. Robustness and counterfactual findings
- MOCK · Random baseline robustness (accuracy, retention vs original): blurred 42%/1.00, high_glare 42%/1.00, low_light 42%/1.00, low_resolution 25%/0.60, noisy 17%/0.40, occluded 8%/0.20, original 42%/1.00, rotated 42%/1.00
- MOCK · Random baseline counterfactual: pair accuracy 0%, sensitivity 67% over 12 pairs
- MOCK · Constant baseline robustness (accuracy, retention vs original): blurred 50%/1.00, high_glare 50%/1.00, low_light 50%/1.00, low_resolution 50%/1.00, noisy 50%/1.00, occluded 50%/1.00, original 50%/1.00, rotated 50%/1.00
- MOCK · Constant baseline counterfactual: pair accuracy 0%, sensitivity 0% over 12 pairs

## 9. Limitations
- All images are procedurally rendered by a 2.5D Pillow/OpenCV renderer. Results measure visual understanding of this synthetic domain and are NOT equivalent to industrial AOI deployment performance.
- The renderer models solder-mask texture, lighting gradients, glare, shadows, perspective, blur, noise, resolution loss and occlusion, but not true 3D geometry, subsurface materials or real optics.
- Question templates are deterministic; models could in principle learn template-specific priors. Splits are by board design to limit leakage.
- Difficulty levels are computed from measured visual properties with documented thresholds; they are a benchmark policy, not a universal scale.
- Capability weights in the overall score are the benchmark's chosen policy (configurable), not a scientifically universal weighting.
- Small per-capability sample sizes give wide confidence intervals; treat differences inside overlapping 95% CIs as inconclusive.

## 10. Future improvements
- Blender/BlenderProc photorealistic backend with physically based materials and depth maps.
- Larger hidden test split with periodic rotation of templates to resist overfitting.
- Real-image transfer evaluation on licensed public datasets (e.g. VisA PCB1-4) using only their official annotations.
- Additional image families (connectors close-ups, BGA X-ray, through-hole boards) and question types (measurement, reading part codes).
- Human baseline accuracy on the same stratified sample.
