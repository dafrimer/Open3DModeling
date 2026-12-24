# Checkpoint 04 — Does a score-blind repair guard protect shape?

**Decision:** keep the one-shot product workflow. Treat dimension checks as necessary constraints and silhouette similarity as diagnostic evidence, not as permission to replace a valid draft.

## Experiment

Replay the existing shared-draft pairs from the [previous pilot](../t1-t3-orchestration-results.md): T1 `one-shot` vs. `drawing-check`; both T3s `one-shot` vs. `cad-feedback`. Compare always keep A, always take the valid repair, and the same repair guarded by public evidence. [The selector](../../../checkpoint_selection.py) re-opens each frozen STEP and checks provenance, one valid positive-volume solid, and available evidence. It keeps A on invalid or inconclusive evidence; this replay evaluates revision of *valid* A, not rescue of missing A.

- **T1 dimensions:** match two distinct measured axes to the drawing's visible overall 40.5 and 39 mm extents, minimizing the sum of absolute errors (axis assignment may differ by candidate). Accept at least **0.5 mm** total error reduction with no individual loss greater than **0.05 mm**. These are two documented constraints, not feature metrology.
- **T3 silhouettes:** rasterize the triangle union at the four nominal directions with world +Z up. Segment the input into four foreground masks; center each visible silhouette and normalize using one isotropic scale per sheet, without fitting camera pose, rotating, reflecting, or permuting views. Compute binary IoU per view and average. Accept if the mean rises by **≥0.03** with no view losing more than **0.02**. The supplied example renders may have perturbed viewpoints; the guard does not access hidden camera parameters.

Ran selection in a physical copy containing **no grader, scores, reference STEP or hidden camera**. Apart from the root path, its freeze matched the full-tree replay byte for byte. Only after the decision freeze, joined the existing official scores using same-run candidate IDs. The experiment is retrospective, not a fresh held-out threshold test. Zero new Sonnet calls; it tests which already-generated candidate to submit, not what generation costs could be saved.

| Case | Public evidence, A → repair | Selected | Official `part_v1`, A → selected | Corrected overlap, A → selected |
|---|---|---|---:|---:|
| T1 / 1 | Combined error across two visible extents improved 5.5 mm; neither worsened | Repair | 1.91% → 4.10% | 2.28% → 5.02% |
| T3 / 1 | Mean silhouette IoU 0.7162 → 0.7162 | Keep A | 20.00% → 20.00% | 0.00% → 0.00% |
| T3 / 2 | Mean silhouette IoU 0.7453 → 0.7789; every view improved | Repair | 9.69% → 20.00% | 5.87% → 0.00% |
| **Mean** | | **Gated** | **10.53% → 14.70%** | **2.72% → 1.67%** |

Unconditional repair had the **same mean score and shape overlap** as gated selection. The only rejected repair tied its draft. T3 / 2 is a direct counterexample: better outer outlines in *all* views and a better composite benchmark score did not preserve 3D shape overlap. The score rose through better topology despite the geometry regression.

## Astra review and next study

**Dimension checks and silhouettes answer different questions.** T1 checks directly observable constraints and accepted a useful repair in this replay, but best-axis assignment can hide conflicting semantic orientation or missing features. Use independently transcribed, axis-linked dimensions and visible feature placement beyond the bounding box. T3 silhouettes mainly constrain outer outlines: normalized projections miss occluded geometry, internal material and many recess details. Log them with visible openings, internal boundaries and consistent multi-view feature placement. Do not raise the threshold retroactively to reject this one counterexample.

**Sequence:** obtain authorized Public cases and freeze a family-separated evaluation set; run the [feature-capability and decomposition controls](03-subscription-feature-uptake.md); prioritize generic profiles and a primitive-budget pilot over exact arcs or revolve until [the matched geometry gates](01-profile-ablation.md) are met; evaluate repair policies on identical frozen pairs. Keep routing out until a policy actually chooses different useful actions and has measurable geometry benefit.

**Proposed promotion gate:** on independent families, at least **+3 pp mean paired corrected overlap** vs. both A and unconditional repair with a family-clustered 95% interval excluding zero; no official-score, STEP validity, or T1 dimensional regression; explicit predeclared credit and latency limits. Require enough disagreements to evaluate the selector itself. The three dev cases and two related T3 images cannot satisfy that gate. No deployment or product defaults changed.

**Evidence:** `.git/benchcad-run/loop-v2/selection/freeze.json`, separate `score-join.json`, per-view masks, and the score-free replay at `selection-sealed/freeze.json`. Reproduce selection with `python -m benchmarks.checkpoint_selection RUNROOT --output NEW_DIR`. Astra reviewed each of the four checkpoints using OMP/Copilot in the existing judge tab; no OpenRouter calls.
