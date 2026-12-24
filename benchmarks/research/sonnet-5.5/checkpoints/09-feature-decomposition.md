# Checkpoint 09 — One-turn feature decomposition vs. direct reconstruction

**Change from [08](08-rescue-fidelity.md):** test geometry reasoning before further execution or schema work. The treatment adds one instruction to reconcile axes and bounding proportions across views, then reason about material layers and missing regions before selecting Booleans. Both arms use fresh Sonnet 5.5 Copilot turns, the same image bytes, inline optional arc/polygon schema, 12-op cap, medium effort, strict kernel and one native Yield. No coordinates, hand recipes, extra model calls, kernel recovery or evaluation feedback. One contemporaneous pair per dev case, not a six-pair replication.

| Case | Prompt | Valid STEP | `part_v1` | Corrected overlap | Pinned IoU | Max normalized extent error |
|---|---|---|---:|---:|---:|---:|
| T3 / 1 | Direct | Yes | 5.00% | 0.00% | 21.99% | 0.136 |
| T3 / 1 | Decompose | No: disconnected final solid | — | — | — | — |
| T3 / 2 | Direct | No: no-effect add | — | — | — | — |
| T3 / 2 | Decompose | Yes | 5.00% | 0.00% | 28.78% | 0.221 |

All four first Yields passed. Each arm exported **1/2**, on opposite cases, and used **zero profiles**. Mean corrected-overlap utility was **0.00% in both arms**, with unavailable exports assigned zero utility, not measured zero shape overlap. There are no mutually valid pairs. The screen does not meet the +3 pp / both-positive-case gate and cannot show equivalence or isolate how the prompt affected intrinsic shape quality. **Four turns, 37,911 tokens, 6.35416 Copilot AI Credits.**

## Astra and next change

Before more prompt calls, Astra chose an evaluator-only proper-rotation diagnostic on the two frozen STEP outputs. Hold the shape fixed and test whether the pinned score is dominated by wrong world orientation or by poor geometry even under the best tested orientation. Use already-scored hand reconstructions as geometry controls if useful, and do not feed any scorer alignment back to Sonnet. A post-hoc rotation upper bound is not an admissible production selector.

**Evidence:** `.git/benchcad-run/loop-v3/proposals/09/`. No product changes or OpenRouter calls.
