# Checkpoint 12 — Negative-space audit vs. generic decomposition

**Decision: keep the current release workflow.** The final experiment produced more valid STEPs, but no corrected 3D overlap. Stop tuning against the two shipped T3 examples and move the comparison to independent families when access is available.

## Experiment

[Checkpoint 11](11-material-error-attribution.md) found recurring excess material without a consistent spatial location. Test whether a generic instruction to distinguish material from negative space helps, without supplying any reference-derived coordinates or case-specific dimensions. One fresh paired Sonnet 5.5 Copilot attempt per shipped T3 image. The control is byte-identical to checkpoint 09's decomposition prompt; the treatment replaces its final paragraph with a cross-view audit of openings, recesses, gaps, visible wall thickness and unsupported fills. Inputs and inline optional-profile schema are byte-identical within each pair. Both use medium reasoning, a 12-operation cap, one native Yield and the strict compiler. No model retry, kernel elimination, selection by score, or reference access during generation. Hash all submitted STEPs before pinned v2.1 scoring.

| Case and arm | Valid STEP | `part_v1` | Corrected overlap | Pinned raw IoU | Excess / missing / total material disagreement |
|---|---|---:|---:|---:|---:|
| T3 / 1 decomposition | No: disconnected final solid | — | — | — | — |
| T3 / 1 negative-space audit | Yes | 5.00% | 0.00% | 20.37% | 0.441 / 0.706 / 1.147 |
| T3 / 2 decomposition | No: no-effect add | — | — | — | — |
| T3 / 2 negative-space audit | Yes | 5.00% | 0.00% | 26.62% | 1.379 / 0.367 / 1.746 |

All four first Yields passed and none used profile operations. **STEP validity: 0/2 → 2/2. Official score utility: 0.00% → 5.00%. Corrected-overlap utility: 0.00% → 0.00%.** Utility assigns unavailable exports zero, not a measured geometry result. Both treatment scores came from topology (0.25); neither raw overlap exceeded its chance floor. The error pattern differed: case 1 predominantly missed material, while case 2 predominantly added it. The gate required ≥3 pp overlap utility gain, no case or validity regression, and a mutually valid comparison in which reducing excess outweighed any increase in missing material. It was not met: there was no overlap gain and no mutually valid pair to assess the mechanism. The paired validity gain is a signal for replication, not proof of a reliable prompt effect.

## Astra's cumulative assessment

| Checkpoints | What changed, and what did not |
|---|---|
| [05](05-profile-positive-control.md) → [06](06-inline-schema-screen.md) | Required profiles demonstrated constructibility. Inlining removed one first-turn rejection but export yield stayed 2/4 per arm. |
| [07](07-certified-no-effect-replay.md) → [08](08-rescue-fidelity.md) | A conservative local guard raised exports from 4/8 to 7/8 with unchanged strict-valid geometry. All three recovered STEPs scored zero corrected overlap. |
| [09](09-feature-decomposition.md) → [10](10-proper-rotation-diagnostic.md) | Generic feature decomposition did not improve corrected-overlap utility. Best tested proper rotations raised the two usable samples to only 0.00% and 0.35%; hand controls already preferred identity. |
| [11](11-material-error-attribution.md) → 12 | Material disagreement, not just pose, explains the observed gap. Negative-space guidance improved this tiny screen's export count but did not improve shape. |

Astra's leading hypothesis is poor inference of the material distribution and relationships between features across views. Lack of uptake of optional profiles remains a competing explanation. Neither an execution guard nor a better topology score demonstrates better reconstruction. All eight new iterations followed the same two related T3 examples; T1 was not rerun. No tracked product or harness behavior changed.

## Next evaluation, not yet run

Astra recommends freezing the two checkpoint 12 prompts and moving to **10 unseen authorized T3 cases across at least five families**, with three fresh randomized pairs per case (60 generation calls). Use family-balanced paired corrected-overlap utility over all attempts as the primary endpoint, and report first-pass validity and failure causes separately. Require ≥3 pp utility gain, no validity regression, and reduced material disagreement. For a mechanism claim, require at least 20/30 mutually valid pairs spanning all five families. Report family-level uncertainty. Do not tune on those holdouts or promote from an inconclusive result. No authorized new cases were used in this loop.

## Metered usage

| Checkpoint | Task attempts | Assistant turns including schema retries | OMP tokens | Copilot AI Credits |
|---|---:|---:|---:|---:|
| 05 | 4 | 7 | 67,926 | 12.10252 |
| 06 | 8 | 9 | 84,345 | 15.45790 |
| 09 | 4 | 4 | 37,911 | 6.35416 |
| 12 | 4 | 4 | 38,100 | 10.57870 |
| **Total Sonnet** | **20** | **24** | **228,282** | **44.49328** |

07, 08, 10 and 11 were local replays or scorer diagnostics, with no Sonnet turns. Astra reviewed each round in the separate OMP Copilot judge tab; its usage is not included above. No OpenRouter calls. Copilot credits are OMP usage, not verified out-of-pocket charges.

**Evidence:** `.git/benchcad-run/loop-v3/proposals/12/` (prompt, schema, raw events, hashes and grades). Intermediate results are linked through the checkpoint chain above.
