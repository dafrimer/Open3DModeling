# Checkpoint 07 — Certify redundant Booleans before dropping them

**Change from [06](06-inline-schema-screen.md):** keep frozen model outputs and test only execution policy. No new prompts or geometry optimization. For each otherwise rejected zero-effect Boolean, build a valid operand and Boolean result first; prove the add is contained or the cut has no material intersection, require one valid solid before and after, and check both directional solid differences. The actual guard requires no returned solid in the differences, not just a small scalar volume change. Continue remaining operations unchanged; do not relax schema or final solid checks.

| Endpoint | Strict | Certified replay |
|---|---:|---:|
| First-turn schema compliant | 7/8 | 7/8 |
| Valid STEP, all attempts | 4/8 | **7/8** |
| Valid STEP, compliant attempts | 4/7 | **7/7** |
| Valid STEP, T3 case 2 only | 1/4 | **4/4** |

All three recoveries eliminated a contained `cylinder_z` add; maximum observed volume delta was 2.91×10⁻¹¹ mm³. The four strict-valid STEPs matched the replayed solids with zero measured symmetric-difference volume. The schema-rejected attempt never entered the replay. Synthetic controls certified one contained add and one missed cut; rejected a disconnected construction, a destructive cut, and a self-crossing sketch; and preserved an actual **0.002 mm³** edge cut and **0.00004 mm³** boss. These are OpenCascade-level observations at its tolerance, not proof of modeling intent or arbitrary small-feature resolution.

## Astra and next change

The guard met the recovery gate, but the recovered volumes and proportions disagree, and validity alone was not the goal. Astra recommends scoring the three recovered artifacts and the contemporaneous strict-valid T3 case 2 comparator, unchanged and hash-checked. Report three rescued shapes separately and a four-attempt end-to-end accounting where missing exports get zero utility, not measured zero shape overlap. The development screen advances the guard as a fidelity candidate only if at least two rescued shapes reach **5% corrected overlap**. Production is unchanged.

**Evidence:** `.git/benchcad-run/loop-v3/no-effect-replay/freeze.json` and three frozen STEP hashes; scratch replay `.git/benchcad-run/loop-v3/replay.py`. Zero new Sonnet turns; Astra via Copilot only.
