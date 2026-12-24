# Checkpoint 03 — Can Sonnet use profile operations in one turn?

**Decision:** keep OMP Yield as the subscription test transport. Do not infer a geometry benefit from merely exposing a richer schema: none of the candidates used it. Feature inference is the next bottleneck to test.

## Experiment

Two shipped T3 dev images from the same family. In each case, compare (1) boxes and axis-aligned cylinders, (2) those primitives plus line-only XY profiles, and (3) those primitives plus line/arc XY profiles. Use fresh OMP `github-copilot/claude-sonnet-5.5` sessions, medium effort, the same provider-default generation limit, a 12-Boolean cap, and native `--output-schema` Yield-only transport. The same bare plan envelope and local kernel validator served all three arms. Only the allowed schema and its usage instructions varied. Each session got the original image and no score, hidden pose, reference STEP, hand-authored coordinates, file tools, or repair attempt. Check exact provider/model, one assistant turn and one successful `yield`, then validate and export. Hash each candidate STEP before invoking the independent scorer.

The [experimental profile compiler](../../../checkpoint_profiles.py) uses a bounded closed XY loop: `start` and up to 32 ordered `to` endpoints, with optional `via` for a three-point circular arc, extruded along +Z from `z` by `height`. `add` and `cut` use the same Boolean pipeline. Reject open loops, degenerate arcs, self-intersecting faces, out-of-bounds curved extrema, no-effect operations and invalid/disconnected final solids. This is a benchmark schema, not a product API change. The transport's tiny separate probe returned JSON as a string inside Yield; the CAD requests returned objects. The local reader initially assumed strings, then replayed the same six frozen OMP outputs, normalizing only serialization; no regeneration or semantic correction. Per-request latency was not retained by that first reader, so no speed comparison is reported.

| Case | Allowed operations | Valid STEP | `part_v1` | Corrected overlap | Topology | Booleans / sketch segments / arcs | Output tokens | AI Credits |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| T3 / 1 | Primitives | Yes | 7.17% | 2.71% | 0.25 | 6 / 0 / 0 | 304 | 1.8551 |
| T3 / 1 | + polygons | Yes | 20.00% | 0.00% | 1.00 | 6 / 0 / 0 | 303 | 2.4313 |
| T3 / 1 | + polygons and arcs | Yes | 5.00% | 0.00% | 0.25 | 7 / 0 / 0 | 341 | 2.6348 |
| T3 / 2 | Primitives | Yes | 5.00% | 0.00% | 0.25 | 6 / 0 / 0 | 303 | 1.1319 |
| T3 / 2 | + polygons | Yes | 20.00% | 0.00% | 1.00 | 7 / 0 / 0 | 343 | 2.4713 |
| T3 / 2 | + polygons and arcs | Yes | 5.00% | 0.00% | 0.25 | 7 / 0 / 0 | 340 | 2.6338 |

**6/6 valid STEPs; 0/4 profile-enabled submissions used a profile.** The polygon-enabled arm reached 20% through topology alone. Only one primitive candidate registered positive corrected overlap. This is evidence about **feature uptake and the output transport**, not about the accuracy of generated curves. There was one draw per arm per case and variant prompts differed in syntax and affordances, so differences among the primitive-only plans are not causal evidence.

**Usage:** 49,724 total tokens (1,934 output), **13.15814 Copilot AI Credits** for six requests. Separate Yield transport probe: 1,441 tokens and 0.40055 credits. Metered figures from OMP, not invoice charges. Astra's subscription review usage is separate and was not captured in these totals. No OpenRouter usage.

## Astra review and engineering response

1. **Run a labeled positive control.** From the image, have Sonnet identify one visible nonrectangular feature suitable for an XY extrusion and represent it with a closed profile in the final solid. For the optional arc control, ask it to encode a genuinely curved visible boundary. Supply syntax but no coordinates or case-specific dimensions. Requiring a profile is diagnostic only; it would bias a production comparison. Count *valid and visibly meaningful* usage, not just a JSON enum.
2. **Cross inference with representation.** Compare direct reconstruction vs. feature decomposition, each with primitives-only and profile-optional schemas. Ask the decomposition arm to identify layers, walls, openings, and recesses before constructing the final plan; don't require explanatory output that changes the envelope or budget. Hold model, images, defaults, transport and validation fixed, then repeat independent samples. Include invalid outputs and do not cherry-pick by profile usage.
3. **Separate capability, adoption, and utility gates.** Astra proposes ≥80% valid meaningful profile use in repeated positive controls; ≥50% optional adoption on independently identified suitable cases; then ≥3 pp median paired corrected-overlap gain over primitive decomposition, without validity or excessive credit regressions. Track topology and shape separately. These thresholds are proposed for later held-out trials, not met by this run.

**Evidence:** `events.jsonl`, `schema.json`, `freeze.json`, candidate STEP and `grade.json` per arm under `.git/benchcad-run/loop-v2/sonnet/`. Local verifier pinned to BenchCAD v2.1. Tests cover closed-profile extrusion and a real through cut, malformed sketches, no-effect cuts, and disconnected solids.
