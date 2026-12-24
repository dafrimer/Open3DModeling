# Checkpoint 13 — Axial feature evidence vs. plain repair

**Decision: do not add axial probing to the release workflow.** Neither case improved corrected 3D overlap or official score. Both probes abstained on the target depth, so this run did not test whether a confirmed geometric contradiction helps Sonnet repair a part.

![Per-case gain versus the frozen draft and paired repair control](charts/t3-feature-repair-gains.svg)

## Design and leakage boundary

Reuse each of the two valid Sonnet T3 drafts from [checkpoint 12](12-negative-space-audit.md). Both arms see the same four public views, draft plan, and nominal draft render. In the treatment, a separate one-turn Sonnet query selects a candidate opening, cites visible views, and proposes an axis and a clear axial span. [`check_feature`](../../../check_feature.py) intersects that line with the draft's exact CAD faces, classifies intervals for occupancy, and marks the probe on the nominal draft render. It distinguishes a measured draft obstruction from unresolved public depth. It does not fit the target camera, measure the public feature outline, or establish target geometry.

Both repairs use Sonnet 5.5 on OMP Copilot, medium effort, one native schema-validated Yield, and the same 12-operation kernel. Only the treatment sees the hypothesis, measurement and overlay, plus an instruction to preserve unrelated features unless contradicted by the public views. The total inference budget is not matched: the treatment incurs one extra model call to locate the feature. Run and grade are separate commands; only the independent grader uses BenchCAD's reference. Candidate STEP hashes were checked before scoring. BenchCAD v2.1 scorer `b3e96f65c015d5d83e5163eaf0bfa15197a6db2b`.

Two shipped examples, one part family, one pair per case. The [larger Public set](https://huggingface.co/datasets/BenchCAD/benchcad-2.0-public/tree/v2.1) remains unverified for this session: unauthenticated file request returned 401, the previous authenticated request with the named Hugging Face secret returned 403, and the vault was unavailable for a new authenticated check. No held-out cases were used.

## Results

| Case | Valid STEP, draft / plain / feature | Official `part_v1`, all arms | Corrected overlap, all arms | Raw pinned IoU, draft → plain → feature |
|---|---|---:|---:|---:|
| T3 / 1 | Yes / Yes / Yes | 5.00% | 0.00% | 20.37% → 12.09% → 20.37% |
| T3 / 2 | Yes / Yes / Yes | 5.00% | 0.00% | 26.62% → 26.06% → 26.61% |

Official score and corrected overlap changed by **0.00 percentage points** versus the draft and between arms. Each official score comes entirely from topology (0.25). Feature-assisted raw pinned IoU was **+8.28 pp** and **+0.55 pp** over plain review, respectively, because plain review regressed; feature repair did not improve on either frozen draft in raw IoU. All raw results remained below each case's chance baseline.

Both queries cited views 1 and 2 for the central flange recess or bore, then marked its depth unresolved. Neither probe found a solid interval along the requested line. Case 2 had a boundary contact at an endpoint. Both returned `not_observable`: apparent public feature location plus an empty line in the draft does not establish the target's required clear span. A centerline also cannot distinguish a square pocket from a cross-shaped opening that shares the same axis.

## Usage

![Per-case elapsed time and Copilot credit use, with feature selection separate](charts/t3-feature-repair-usage.svg)

| Workflow component | Sonnet turns | Reported Copilot AI Credits | Mean call wall-clock |
|---|---:|---:|---:|
| Plain repair | 2 | 5.66062 | 14.00 s |
| Feature repair only | 2 | 5.72012 | 10.13 s |
| Feature selection | 2 | 4.38660 | 7.95 s |
| Feature workflow (selection + repair) | 4 | **10.10672** | **18.09 s** |

Across all six turns: **61,458 tokens / 15.76734 credits**. Feature workflow credits were **78.5% higher** than plain. The local feature checks took **0.073 s total**; timings above exclude local checks, shared draft rendering and scoring. Credits are OMP-reported subscription usage, not verified cash charges. Astra's separate Copilot judge turn is not included. No OpenRouter calls.

## Astra review and next experiment

Separate the **visible footprint** of an opening from its **hidden depth**. Astra recommends comparing a public-image-supported opening boundary to the corresponding nominal draft projection. Start with a feature that has a defensible visible contour; check a cross vs. square footprint and report uncertainty when camera correspondence or visibility is ambiguous. Give **both** arms the same feature hypothesis and the same calls; only treatment sees the geometric comparison. Count actionable contradictions and abstentions separately before comparing repairs. A proposed advancement gate is an observable contradiction and at least **+3 pp** mean corrected overlap over control, without a validity regression. If evidence collection cannot establish a contradiction, repair effectiveness remains untested. Repeat on independent families before interpreting a gain as a release result.

**Reproducibility:** [`feature_repair`](../../../feature_repair.py) runs and grades frozen pairs. Chart input is [`t3-feature-repair-results.json`](charts/t3-feature-repair-results.json); rerender with `python -m benchmarks.feature_trial_charts benchmarks/research/sonnet-5.5/checkpoints/charts/t3-feature-repair-results.json benchmarks/research/sonnet-5.5/checkpoints/charts`. Raw events, projected overlays, STEP hashes, and grades are retained locally under `.git/benchcad-run/checkpoint13/`. No product behavior changed.
