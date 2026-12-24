# Checkpoint 10 — Can pose correction rescue the frozen shapes?

**Change from [09](09-feature-decomposition.md):** replace further prompting with an evaluator-only pose diagnostic. Check the unchanged candidate hash, reuse the pinned verifier's own-frame voxelizer and chance baseline, search its 24 proper rotations, and compare to the pinned pose. No reflection, geometry modification, reference feedback or candidate selection. The failed 09 exports remain failures and are not geometric observations.

| Frozen cohort | Pinned raw IoU | Best raw IoU | Chance floor | Pinned → best corrected overlap | Rotation index |
|---|---:|---:|---:|---:|---:|
| 09 / T3 case 1 direct | 21.99% | 26.54% | 35.97% | 0.00% → 0.00% | 10 |
| 09 / T3 case 2 decomposition | 28.78% | 31.42% | 31.18% | 0.00% → 0.35% | 1 |
| 08 / case 2 arc inline, recovered | 21.86% | 22.71% | 31.18% | 0.00% → 0.00% | 11 |
| 08 / case 2 arc referenced, recovered | 27.89% | 27.89% | 31.18% | 0.00% → 0.00% | 0 |
| 08 / case 2 polygon inline, recovered | 23.61% | 23.61% | 31.18% | 0.00% → 0.00% | 0 |
| 08 / case 2 polygon referenced, strict | 31.88% | 31.88% | 31.18% | 1.01% → 1.01% | 0 |
| Case 1 hand control, arc | 58.28% | 58.28% | 35.97% | 34.84% → 34.84% | 0 |
| Case 1 hand control, eight chords | 59.26% | 59.26% | 35.97% | 36.37% → 36.37% | 0 |

Neither primary candidate attained the **5% corrected-overlap** screen after rotation. Some raw overlap is recoverable, but these fixed candidates are not mainly correct shapes in the wrong axis orientation. The hand controls already prefer identity. Results do not rule out arbitrary-angle pose errors or make best-rotation oracle selection a production capability.

## Astra and next change

Astra deprioritized pose inference: use the existing pinned occupancy, without candidate-specific re-alignment, to attribute intrinsic disagreement by false-positive and false-negative material. Predefine a 3×2 axial/radial partition and require a concentrated model–hand gap before choosing a targeted modeling change. Keep all reference-derived diagnostics on the evaluator side.

**Evidence:** `.git/benchcad-run/loop-v3/rotation/{case1,case2}.jsonl` and input hash manifest. Local compute, zero new Sonnet turns; Astra via Copilot only.
