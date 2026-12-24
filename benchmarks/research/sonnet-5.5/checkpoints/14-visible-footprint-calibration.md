# Checkpoint 14 — Visible-opening evidence on new Public T3 cases

**Decision: calibrate evidence collection before investing in another repair trial.** The footprint checker delivered **zero actionable contradictions in eight eligible pairs**. Differences between the repair arms are variation under identical inputs, not a footprint effect. No product change.

## Frozen design

Replaced [checkpoint 13](13-feature-evidence-repair.md)'s hidden-depth query with a visible-footprint query. Of the 23 authorized BenchCAD Public v2.1 T3 cases, sampled ten distinct input hashes deterministically before generation, excluding duplicate example images. The dataset does not disclose family labels; this is a new-input development sample, not a demonstrated family holdout or a Core leaderboard result. Dataset revision `1ef73a9bb7410977c40bebf182c6016127982b3c`, scorer `b3e96f65c015d5d83e5163eaf0bfa15197a6db2b`. Downloaded through a Paseo terminal with the named read secret; expected hashes and upstream canary preserved. Kept images, candidate files, per-trial outputs and references out of tracked reports. No benchmark assets were posted. OMP reported an Enterprise Copilot account, whose customer data [GitHub does not use for model training](https://docs.github.com/en/copilot/how-tos/manage-your-account/manage-policies#model-training-and-improvements).

Each case received one Sonnet 5.5 draft, medium effort, 12-op strict CAD kernel. For a valid draft, both arms got one shared opening hypothesis, the same image sheet, frozen plan and nominal draft views, then one independent repair call each. Only a verified footprint contradiction would add a report and contour overlay in the treatment arm. Both repairs still ran on abstention. Unavailable drafts stayed in the denominator. Extra transport retry turns were billed but did not earn submission credit. Reference and hidden pose files were evaluator-only; all ten cases were frozen before any scored. Primary endpoint: paired corrected-overlap utility (unavailable exports count as zero utility, not measured zero shape overlap). Gate: at least one actionable contradiction, at least +3 pp mean overlap utility versus plain, and no STEP validity regression.

## What stopped the treatment

[`check_footprint`](../../../check_footprint.py) compares proposed contours on the exact top-right public and nominal draft tiles. It requires local image contrast over at least 88% of each trace and limits contiguous unsupported arcs. Shape comparison uses independent centering and uniform scaling without rotation or reflection, and neither verifies position/size nor establishes depth. It conditions on the proposed feature correspondence. Two supported outlines with normalized IoU ≤0.78 contradict; ≥0.90 is consistent; intermediate, missing, or unsupported evidence abstains. Synthetic tests exercise both positive and negative controls. With the real inputs:

| Endpoint | Count |
|---|---:|
| Initial STEP valid | 8/10 |
| Shared hypothesis accepted in one turn | 6/8 |
| No usable contour returned | 3/8 (two draft, one target) |
| Draft contour too weakly supported | 3/8 |
| Confirmed footprint contradictions | **0/8** |
| Mutually valid repairs | 8/8 |

The two invalid drafts failed locally on disconnected geometry and a no-effect cut. Neither reached repair. The eight repair prompt and attachment records were identical within pairs. There were no scorer failures.

## Measured outcomes

| Arm | Valid STEP | Mean `part_v1` utility | Mean corrected overlap utility |
|---|---:|---:|---:|
| Frozen draft | 8/10 | 21.21% | 10.74% |
| Plain repair with shared hypothesis | 8/10 | 24.02% | 12.98% |
| Nominal feature arm, **no evidence delivered** | 8/10 | 28.98% | 19.34% |

Plain vs draft: **+2.81 pp** official and **+2.23 pp** overlap utility. Nominal feature vs plain: **+4.96 pp** official and **+6.36 pp** overlap utility. This is a same-input repeatability measurement. Corrected overlap had **2 wins, 4 losses and 4 ties** across all ten rows, including two pairs not attempted. A single repeat dominated; excluding that observation descriptively gives **−0.02 pp**. Raw pinned IoU was worse in six of eight valid pairs. Do not infer a tool gain from the mean; the actionability gate failed before repair efficacy could be measured.

## Metered usage

| Component | Attempts | Assistant turns | Copilot AI Credits | Mean wall-clock per attempted call |
|---|---:|---:|---:|---:|
| Draft | 10 | 10 | 19.82364 | 9.01 s |
| Shared hypothesis | 8 | 10 | 17.11162 | 9.21 s |
| Plain repair | 8 | 8 | 18.83756 | 14.10 s |
| Nominal feature repair | 8 | 8 | 18.48556 | 13.32 s |
| **Total** | **34** | **36** | **74.25838** | — |

**367,220 tokens**, including two rejected second turns; all from Sonnet via OMP Copilot. Shared hypothesis billed once per pair. Local footprint check time was 0.148 s total, excluding draft render, crop staging and scoring. Credits are metering, not verified cash charges. Astra used the separate OMP Copilot tab and saw only the protocol and redacted aggregate; its usage is separate. No OpenRouter.

## Astra review and next test

Replay the eight frozen eligible pairs with **two independent, score-blind human annotators** tracing corresponding outlines while explicitly permitting abstention. Preregister matching and contradictory synthetic controls; leave the view, normalization and verifier thresholds unchanged. Record human traceability and agreement before seeing verifier results, then measure detector acceptance and actionable contradictions. No new repair calls or scoring. If agreed human traces recover at least two reproducible contradictions missed by Sonnet, prioritize contour acquisition. If agreed contradictory traces fail the unchanged detector, inspect its assumptions. If humans cannot establish correspondence, reconsider the single-view premise. Do not tune thresholds to this run's scores.

**Reproducibility:** [`footprint_repair`](../../../footprint_repair.py) runs and grades separate frozen inputs. Workspace-local results and anonymized per-trial SVGs are at `.git/benchcad-run/checkpoint14/{aggregate.json,chart-data.json,charts/}`; gains and usage charts are not checked in with gated trial records. Recreate with `python -m benchmarks.feature_trial_charts .git/benchcad-run/checkpoint14/chart-data.json .git/benchcad-run/checkpoint14/charts`. Numerical chart data were reconciled to every frozen score and credit record; both SVGs rendered in Chromium.
