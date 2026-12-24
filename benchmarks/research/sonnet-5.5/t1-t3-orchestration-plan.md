# BenchCAD T1/T3: assessment and orchestration plan

Scope: one editable solid from a dimensioned drawing (**T1**) or four rendered views (**T3**). This plan changes neither the product nor the benchmark runner. Assemblies, Try, and print readiness are out of scope.

## What the pilot showed

Sonnet 5.5, three checked-in BenchCAD v2.1 examples, one shared first draft per case. Scores are official `part_v1` partial credit, not pass rates. Times exclude scoring.

| Case | A: One-shot | B: Second look | C: CAD feedback |
|---|---:|---:|---:|
| T1 / case 1 | 0.00% (no STEP) | 4.04% | 4.66% |
| T3 / case 1 | 22.20% | 22.20% | 2.22% |
| T3 / case 2 | 20.75% | 20.86% | 20.75% |
| Valid STEP files | 2/3 | 3/3 | 3/3 |
| Mean latency | 11.7 s | 24.2 s | 30.1 s |

**Independent model assessment:** GPT-6.3 Astra reviewed the recorded metrics and harness constraints via OpenRouter. It did not inspect the generated STEP, plans, or renders: the [runner](../../benchcad.py) deleted them with its temporary workspace. The response reached its output limit; its completed findings and experiment recommendations are used below. Astra did not assign or override any score.

- **Most of the T3 score was topology, not shape.** Astra decomposed the [published metric](https://github.com/BenchCAD-org/benchcad-2-main/blob/v2.1/docs/METRICS.md#part_v1-t1-t3-and-per-part-inside-t2-t4-t5): all eight valid submissions had less than 6% chance-corrected overlap. In T3 case 1, C lost 19.97 points vs. B; 17.78 came from topology. A topology score of 1.0 means the counted features agree, not that the intended surfaces or placement agree.
- **T1 recovery is not reconstruction.** B and C both exported; the largest sorted extent error fell from 4.5 mm (B) to 1.0 mm (C), but both scored below 5%. C got a failure label, not measurements of a valid first draft. A used 2,400 completion tokens, of which 2,074 were reported as reasoning. Truncation is plausible, not confirmed: the runner did not retain the finish reason and grouped several failures together.
- **Neither the renderer nor the CAD vocabulary is a proven cause.** T3 C bundled numeric feedback and a nominal-camera render. Three target cameras were perturbed by 3–8°. With one clear regression and no saved drafts, we cannot attribute the regression to the render, pose, shape edits, or sampling. Identical scores do not imply identical solids.

Kaggle's independent Sonnet 5.5 references (84.6% T1, 57.6% T3) came from different, held-out cases in a multi-round Claude Code harness. They are context, not a head-to-head result.

## Proposed orchestration

```mermaid
---
config:
  htmlLabels: false
---
flowchart TD
    I["Stage T1 drawing or T3 views only"] --> P["Sonnet proposer: strict CAD plan"]
    P --> K["Kernel: validate, build and export shared draft A"]
    K --> F["Fixed control: predefined inspection or repair"]
    K --> R["Routing agent: choose one allowed action"]
    R -->|Keep or abstain| S["Keep valid draft; otherwise no submission"]
    R -->|Inspect or revise| T["Controller: run allowed tool on input or draft"]
    F --> T
    T --> E["Sonnet repairer: return revised plan or keep"]
    E --> V["Kernel: rebuild, check and select without reference"]
    V --> S
    K --> Z["Freeze A and both final branch outputs"]
    S --> Z
    Z --> G["BenchCAD v2.1 scorer"]
    H["Private reference STEP"] --> G
    G --> J["Offline Astra judge: explain outcomes, not score"]
    Z --> J
```

The **routing agent** can choose `keep`, `repair_schema`, `crop_input`, `measure_draft`, or `render_draft`, depending on the task and draft state. It returns a typed action and evidence pointer, never code. The **repairer** consumes the selected evidence and returns a plan or `keep`. The controller caps calls and tool access, rejects invalid revisions, and retains a valid A if a revision fails validation or introduces a measured violation of a task-visible hard constraint. If no hard check distinguishes two valid shapes, record the selection rationale; validity is not a quality ranking. Give the fixed and routed arms the same selection rule. No shell, arbitrary file access, reference dimensions, grader output, or hidden camera parameters enter the generation path. The offline judge cannot request a new candidate or change the result.

## Experiment order and decision gates

1. **Make every result inspectable.** Keep a local, opt-in artifact bundle: input and prompt hashes, model/settings/finish reason and token usage, raw response, parsed plan, STEP, camera-labeled draft renders, per-stage times and candidate lineage. Record provider/termination, parse, schema, kernel, export, and scorer failures separately. Save grading output separately; exclude secrets and keep gated case data local under its terms. Verify in tests that all candidates freeze before scoring, an invalid repair preserves valid A, and every call including any judge invoked during generation counts toward the cap.
2. **Separate completion and representation from prompting.** On the same dev cases compare the 2,400-token setting with a larger output allowance, holding prompt, schema, route, and effort fixed; report completion failures and geometry conditional on a valid STEP. In parallel, hand-author one T1 and one T3 plan under the current box/cylinder schema and grade them offline. A high score demonstrates attainable quality; a low score from one author does not prove a ceiling. If a concrete missing operation is identified, compare a targeted extension on the same case and scorer before widening the schema. For T3, use normalized extent ratios and optionally an offline best-proper-rotation diagnostic to separate pose from shape; official scoring stays pinned.
3. **Disentangle the evidence.** Preserve A/B/C as recorded controls. From the same A, give valid T3 drafts a single review with **no evidence**, **measurements only**, **render only**, or **both**. Pin the revision prompt and model settings; vary only the evidence. Test camera sensitivity separately with controlled renders. For failed T1 drafts, compare plain retry with precise failure diagnostics; for valid T1 drafts, compare plain review with drawing-visible dimension checks. Do not count recovery from an invalid draft as evidence that visual feedback improves valid geometry.
4. **Test routing against a strong fixed control.** Share A, use at most **two more model calls per branch** (inspection decision, then repair), and equal caps on tokens and tool calls. Same model and toolbox in both arms; constrain the control's tool choice to a fixed policy. Record actual calls and time when the router stops early. Keep Astra offline initially; evaluate an Astra live critic as a separate treatment so a model upgrade isn't mistaken for a routing gain.
5. **Decide on a frozen evaluation set.** Use the three examples for plumbing, then at least 10 fixed Public examples per task where available for internal evidence, separate from calibration. Report paired win/tie/loss, corrected overlap and topology, valid STEP rate, T1 dimensional error, cost, and p50/p95 latency by task. For promotion, require a positive paired score gain over the fixed control with a case-level interval excluding zero, no loss in valid STEP rate or worse T1 dimensional accuracy, and cost/latency within limits set before the run. If the sample is inconclusive, keep the single-prompt product path and collect more cases rather than shipping an automatic repair loop.
