# Checkpoint 11 — Locate excess and missing material

**Change from [10](10-proper-rotation-diagnostic.md):** reuse the identical eight pinned STEPs and compare voxel material, without any further alignment. Use the pinned verifier's tessellation, occupancy placement and individual part normalization. Require the reconstructed IoU to match the recorded pinned result within 10⁻¹². Divide the common normalized grid into lower/middle/upper Z thirds crossed with radius <0.25 vs. outer. The positive model–hand gap is defined against the mean of the two hand controls; each region's error is `(FP + FN) / total reference occupied voxels`. Fractions can exceed 1 when a candidate overfills the reference volume.

| Case 1 reconstruction | Excess voxels / reference | Missing voxels / reference | Total disagreement |
|---|---:|---:|---:|
| Sonnet 09 direct | 0.667 | 0.634 | 1.300 |
| Hand arc | 0.132 | 0.340 | 0.472 |
| Hand eight chords | 0.115 | 0.339 | 0.454 |

The middle-outer and upper-outer bins account for **67.20% of the summed positive model–hand gap**. Added excess contributes more than added missing material there against either hand control. The lower-outer plus middle-outer pair also clears the 50% screen (**59.58%**), so the attribution is not a unique location. On case 2, all five frozen candidates have more excess than missing (excess **0.641–2.278**, missing **0.283–0.542**), but one strongly underfills the outer region while overfilling the core. These are single-case repeated candidate comparisons, not independent families or evidence for uniformly shrinking the entire solid.

## Astra and next change

Astra chose **negative-space reasoning**, not an axis- or case-specific correction. Compare the unchanged checkpoint 09 decomposition prompt with one replacement paragraph: infer openings, recesses, gaps and visible wall thicknesses from multiple views, and challenge adds that fill unsupported space as well as cuts that remove visible material. One fresh paired Sonnet attempt per case, same inline schema and budget. No spatial partition, reference metrics, answers or dimensions enter the prompt. Advance only with **≥3 pp** corrected-overlap utility improvement, no case or validity regression, and a mutually valid comparison where reduced excess outweighs added missing material. A topology-only win or smaller artifact is insufficient.

**Evidence:** `.git/benchcad-run/loop-v3/spatial/{partition,report}.json` and `spatial.py`. No new Sonnet turns; Astra via Copilot; reference STEP accessed only by evaluator.
