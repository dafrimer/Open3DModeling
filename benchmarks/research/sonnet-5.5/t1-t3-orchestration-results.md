# BenchCAD T1/T3 orchestration: development results

**Decision: keep the product's single-prompt workflow.** Neither three-call policy beat its shared one-shot baseline across the three examples. The model-selected policy chose the same action as the fixed policy on every case; their repair request hashes matched. Their different scores show variation between repair attempts, not a demonstrated advantage from choosing an action.

This run used the three shipped BenchCAD v2.1 examples (scorer `b3e96f65c015d5d83e5163eaf0bfa15197a6db2b`), Claude Sonnet 5.5 on the pinned Anthropic route, and requested medium reasoning. These are development scores, not a comparison to Kaggle's different Core cases and call budget. The 20-case Public pilot was not run: case files returned HTTP 401 without authentication and HTTP 403 with the available Hugging Face credential. An account that has accepted the dataset terms and a download-authorized token are required. The two shipped T3 examples belong to the same part family.

## Results

Official BenchCAD `part_v1` (partial credit). The 6,000-token arms share one initial draft per case; the 2,400-token one-shot is a separate sample.

| Case | One-shot 2,400 | One-shot 6,000 | Plain review | Measurements / drawing check | Render only | Both | Perturbed render | Fixed | Routed |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| T1 / 1 | 0.00% (no STEP) | 1.91% | 4.46% | 4.10% | — | — | — | 1.91% | 1.91% |
| T3 / 1 | 5.00% | 20.00% | 20.00% | 20.00% | 20.00% | 20.00% | 20.00% | 5.00% | 20.00% |
| T3 / 2 | 6.82% | 9.69% | 9.69% | 9.69% | 2.81% | 20.00% | 9.69% | 6.67% | 7.12% |

- **Completion vs. construction:** all 30 live calls finished normally; none used more than 1,469 completion tokens. The lower-budget T1 plan ended at 310 tokens and replayed as two disconnected solids. The higher-budget T1 sample exported, but this is not evidence that raising the cap fixed it. The current live run never entered the failed-draft diagnostics branch; targeted tests cover it.
- **Representation check:** hand plans using the current CAD schema got **15.58% on T1** and **5.00% on T3 / 1**. The T1 hand plan's maximum sorted extent error was 2.50 mm versus 5.00 mm for the higher-budget one-shot. On T3 / 1, best-proper-rotation corrected overlap of the hand plan was still zero. These are achievable examples, not a proof of the schema's ceiling.
- **Feedback vs. shape:** on T3 / 2, both inputs raised the score from **9.69% to 20.00%** while chance-corrected overlap fell from **5.87% to 0.00%**. The increase came from topology. Render-only regressed, and the single perturbed-render sample does not establish a camera effect.
- **Policy:** routed posted two wins and one tie versus fixed, but tied its draft twice and regressed on T3 / 2. Fixed and routed selected `measure_draft` on T1 and `render_draft` on both T3 cases. Neither policy improved validity over the higher-budget one-shot (all 3/3); a valid repair is not necessarily a better shape.

## Pricing

Actual OpenRouter model usage, USD, from the retained completed run. Shared first drafts are billed once in the spend table. Local scoring and hand plans made no paid model calls; local compute is not priced here.

| Item | Calls | Billed |
|---|---:|---:|
| 2,400-token calibration | 3 | $0.05196 |
| All 6,000-token experiment arms, shared first drafts deduplicated | 27 | $0.46367 |
| Offline GPT-6.3 Astra diagnosis | 1 | $0.15743 |
| **Completed run total** | **31** | **$0.67307** |

A separate observed T1 call from the interrupted attempt cost $0.01967 and is not in this table. Other calls from that attempt may have billed but its artifacts were not retained. The table is not a total-account charge.

Standalone average per case for the 6,000-token runs: **$0.0172 one-shot**, **$0.0453 fixed**, **$0.0453 routed** (about **2.6×** one-shot; A included in each policy). Median pre-scorer latency across the three cases was **4.4 s / 9.8 s / 9.5 s** respectively. This excludes the local verifier, which took about 23 minutes wall-clock for the two full T3 experiments in sequence. [Sonnet 5.5 standard Anthropic rates](https://openrouter.ai/anthropic/claude-sonnet-5.5) were $2/M input and $10/M output tokens; [Astra's standard OpenAI rates](https://openrouter.ai/openai/gpt-6.3-astra) were $8/M and $40/M. At these observed per-task costs, 10 T1 plus 10 T3 full experiments would be about **$3.06 for generation alone**, not a quote; prompt/image sizes, repairs, and caching can differ.

## Independent assessment and next decision

Astra reviewed the recorded scores, selected structured plans, original dev images and draft renders after candidate freeze. It did not score the artifacts or see reference STEP files. Its recommendation: test target geometry operations, replicate on diverse cases, and test a keep-versus-repair rule separately from model-selected inspection.

1. Compare a hand-authored current-schema approximation with one targeted capability on the same case: arc/profile extrusions for thin walls and openings, or a revolve for annular features. Track corrected overlap separately from topology before asking the model to use new operations.
2. Run the frozen Public pilot once authorized. Repeat cases across families and use the same draft for repair comparisons. Measure how often routing actually changes the action and whether the changed action improves corrected overlap.
3. Compare conservative keep-versus-repair selection against unconditional valid-repair selection. Do not promote routing without geometry gains, no loss in validity or T1 dimensional error, and a preregistered spend/latency budget.

Runner: [`benchmarks.benchcad`](../../benchcad.py). Aggregation: `python -m benchmarks.report RESULTS.jsonl [...]`. Local run data is under `.git/benchcad-run/` in this checkout; it is deliberately not tracked. Targeted runner/report tests: **8 passed**. Pyright on changed Python files: **0 errors**.
