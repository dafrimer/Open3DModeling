# Checkpoint 01 — Does exact curvature explain the T3 gain?

**Decision:** keep closed planar profiles as the first modeling capability to test. Exact arcs did not improve fidelity in the matched control; test whether they reduce plan complexity instead.

## Experiment

The [previous pilot](../t1-t3-orchestration-results.md) left geometry, topology, and valid STEP distinct. The later T3 case 1 hand reconstruction reached 30.09% with arc sketches, but compared against an unrelated box/cylinder approximation with different ribs, slot, recess, and dimensions. This checkpoint isolates the **sketch boundary encoding**: replace every three-point arc in that same hand reconstruction with eight straight chords sampled on its circle, including the same endpoints. Keep numerical design inputs, Boolean sequence, nominal frame, cylindrical flange, and radial/side-entry cylindrical cuts. Build both designs without the reference; grade the submitted STEP at the pinned pose with BenchCAD v2.1 (`b3e96f65c015d5d83e5163eaf0bfa15197a6db2b`).

| T3 case 1 | `part_v1` | Corrected overlap | Topology | Volume (mm³) |
|---|---:|---:|---:|---:|
| Original box/cylinder hand plan, context only | 5.00% | 0.00% | 0.2500 | — |
| Exact-arc hand rebuild | 30.09% | 34.84% | 0.1111 | 8,402.100 |
| Same reconstruction, eight chords per arc | **31.32%** | **36.37%** | 0.1111 | 8,219.217 |

Both matched arms were valid single solids with the same nominal 40.0 × 40.0 × 24.4 mm bounding box. The chord result added 14.516 mm³ and removed 197.372 mm³ relative to the exact-arc reconstruction; symmetric difference was 211.888 mm³. The score delta was **+1.23 percentage points** for the chords; overlap rose **+1.53 pp** with unchanged topology. The chord control has line-profile extrusion, not the product's current box/cylinder-only schema.

## Astra review and engineering response

Astra (OMP/GitHub Copilot, offline) flagged that the 2.18% net volume reduction might compensate for wall-size errors inferred from images. This is not evidence that faceting generally improves geometry. The control was also given deterministic chord coordinates; a model would have to infer and emit them. Count sketch segments and completion tokens, not just Boolean operations. The next model test therefore compares **primitives / polygon profiles / polygon profiles plus arcs** with the same encoder, kernel, and one-turn allowance. Keep the original image as the only target evidence; do not feed the tuned hand dimensions to Sonnet.

**Proposed follow-on gate:** exact arcs earn priority if matched repetition improves corrected overlap by ≥3 pp, or preserves overlap within 1 pp while reducing median completion tokens by ≥25%, without hurting validity. One dev case cannot establish this. Output is research-only; neither schema nor product defaults were changed by this calibration.

**Evidence:** scorer text and geometry audit in `.git/benchcad-run/loop-v2/geometry/`; build recipe `.git/benchcad-run/matched-geometry.py` using the locally retained hand designs. No model calls for geometry construction or scoring. Astra review used the Copilot subscription; no OpenRouter calls.
