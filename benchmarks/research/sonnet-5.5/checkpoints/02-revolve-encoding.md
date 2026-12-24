# Checkpoint 02 — Revolve or a larger primitive budget?

**Decision:** defer revolve as a geometry requirement for stepped housings. The existing kernel can build this shape when given one more primitive operation than the product schema allows. Test the budget separately before introducing a new feature type.

## Experiment

Use the T1 case 1 hand reconstruction from the prior calibration, not the weaker original primitive approximation. Encode the *same* stepped annular sections as full-turn meridian revolves or as aligned cylinder stacks. Breakpoints, radii, bores, supporting frame, mounting cuts, and exterior pose are fixed. For each stepped section, a smaller full-length cylinder provides volumetric overlap for the wider stages; bores use a small exposed-end overrun without changing their interior breakpoints. Measure both directional Boolean differences before grading.

| T1 case 1 | `part_v1` | Corrected overlap | Topology | Volume (mm³) | XYZ extents (mm) |
|---|---:|---:|---:|---:|---|
| Original hand primitives, context only | 15.58% | 17.80% | 0.0666 | — | — |
| Stepped meridian revolves | 18.38% | 21.31% | 0.0666 | 5,881.795 | 40.5 × 25 × 39 |
| Same stepped geometry, cylinder stacks | 18.37% | 21.30% | 0.0666 | 5,881.795 | 40.5 × 25 × 39 |

The matched solids had **zero audited symmetric difference** and identical dimensions. The 0.01 pp score drift does not establish a shape difference; tessellation or numerical scoring variation is plausible, not established. Both preserved the same dimensions and omissions, including unmodeled mounting details. This is not a test of sloped or non-stepped profiles.

## Constraint check

The matched stacks use three housing adds and three housing cuts. A complete compact recipe uses **13 primitive operations (5 adds, 8 cuts)**. In response to Astra's audit, replayed the actual compact flat plan through `app.plans.solid()` with the same individually validated `Operation`s. It returned the same extents and volume and **zero Boolean symmetric difference** from the revolved STEP. `Plan` itself correctly rejected the exact recipe as `too_long` under the product's 12-operation cap. The test bypassed only plan length for this offline hand replay; no production limits changed. Thirteen is a demonstrated count, **not** a lower bound. The plan using separate frame boxes was estimated at 14 operations, not replayed.

## Astra review and engineering response

Astra distinguished **encoding compression** from the ability to make a shape. The earlier score increase was explained by the revised section, which fits the existing primitive geometry kernel. Its proposed paired next study is 12 primitive ops vs. 16 primitive ops vs. 12 ops including a bounded, axis-aligned revolve. Retain the same images, model, schema transport, local validation, repair allowance and scoring. Track absolute dimensional error on T1, actual operation count, first-pass validity and completion tokens. Use genuinely sloped annular sections to test added geometry; use equivalent stepped sections to test compression. Favor a larger budget if the geometry and reliability are equivalent. Astra's proposed revolve threshold is ≥3 pp corrected overlap on non-stepped cases or ≥25% fewer median completion tokens at ≤1 pp overlap loss without a dimensional or validity regression.

The next subscription iteration prioritizes generic profiles per [checkpoint 01](01-profile-ablation.md); this T1 budget/revolve factorial was **not** run with Sonnet. Only one T1 dev target is available.

**Evidence:** scorer text, `matched-geometry-audit.json` and `t1-flat-audit.json` under `.git/benchcad-run/loop-v2/geometry/`. Local recipes: `.git/benchcad-run/matched-geometry.py` and `.git/benchcad-run/loop-v2/flat_revolve.py`. Both encodings and flattening were local CAD work; Astra used Copilot; no OpenRouter calls.
