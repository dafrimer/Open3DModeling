# Checkpoint 06 — Inline vs. reference-based Yield schema

**Change from [05](05-profile-positive-control.md):** removed `$defs` / `$ref` indirection from one arm of the strict transport schema, preserving fields, semantics and the local validator. No prompting or geometry change. Four matched blocks (each of two T3 images × polygon/arc requirement), one attempt per schema per block, balanced execution order. Prompt and input bytes matched within every pair. First assistant turn only; one automatic runtime retry was metered but excluded.

| Endpoint | Referenced | Inline |
|---|---:|---:|
| First-turn accepted with required operation | 3/4 | 4/4 |
| First-turn valid STEP | 2/4 | 2/4 |
| Invented-field rejections | 1 (`profile_note`) | 0 |
| Accepted plans rejected on redundant add | 1 | 2 |

The first-pass gain is one discordant block (one matched gain, no losses; two-sided exact McNemar p = 1). The STEP pairs disagree in opposite directions. This is a screening run, not Astra's proposed 20 attempts per arm or evidence of schema superiority. It measured transport and execution, not 3D fidelity. **Nine Sonnet turns, 84,345 tokens, 15.45790 Copilot AI Credits.** No OpenRouter.

## Astra and next change

Both encodings now encounter the same downstream bottleneck: three of seven accepted plans contain an add rejected as not changing volume. Astra recommends replaying exactly those frozen plans with one policy change: skip only independently proven zero-effect Booleans. Check operand relation and symmetric difference, not just volume. Retain existing strict behavior for genuine material changes, ambiguous near-zero effects, malformed operands, invalid or disconnected results. Keep geometry scoring separate from recovery, and use no new model calls for this replay.

**Evidence:** `.git/benchcad-run/loop-v3/proposals/06/`; same native Yield transport and local compiler as checkpoint 05. No product change.
