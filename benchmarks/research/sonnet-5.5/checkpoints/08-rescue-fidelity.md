# Checkpoint 08 — A recovered STEP is not a recovered shape

**Change from [07](07-certified-no-effect-replay.md):** score each of the three frozen recovered T3 case 2 STEPs and the strict-valid contemporaneous comparator. Candidate hashes matched their manifests; no regeneration, selection, or new calls. BenchCAD v2.1 official scoring runs only after freeze.

| Case 2 submission | Origin | `part_v1` | Corrected overlap | Pinned IoU | Topology | Max normalized extent error |
|---|---|---:|---:|---:|---:|---:|
| Arc, inline | Recovered | 5.00% | 0.00% | 21.86% | 0.25 | 0.241 |
| Arc, referenced | Recovered | 20.00% | 0.00% | 27.89% | 1.00 | 0.107 |
| Polygon, inline | Recovered | 20.00% | 0.00% | 23.61% | 1.00 | 0.241 |
| Polygon, referenced | Strict-valid | 5.81% | 1.01% | 31.88% | 0.25 | 0.022 |

The pinned IoU chance baseline was approximately **31.18%**. **0/3** recoveries crossed the predeclared 5% corrected-overlap screen. Over the four contiguous case 2 attempts, setting missing strict exports to zero *utility* gives **1.45% → 12.70%** mean official score but **0.253% → 0.253%** corrected-overlap utility. Three missing observations became actual measured zeros. This does not describe the four unscored case 1 attempts or three independent part families.

## Astra and next change

Execution recovery is useful as a diagnostic, not evidence to ship relaxed Boolean behavior. The strict comparator also had substantially smaller normalized extent errors, but four variants on one target cannot establish proportions as the cause. Astra chose a single prompt intervention: compare direct reconstruction with image-only reasoning over shared frame, relative extents, material levels and openings. In both arms keep the optional inline profile schema and strict compiler; no call, allowed-operation, ranker, or retry changes. Use predeclared paired corrected-overlap utility as primary, and check validity and per-case direction. The next checkpoint is a small screen, not the judge's proposed 12-call replication.

**Evidence:** `.git/benchcad-run/loop-v3/no-effect-replay/*-grade.json`. Zero new Sonnet calls; Astra via Copilot, no OpenRouter.
