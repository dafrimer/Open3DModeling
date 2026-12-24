# Claude Sonnet 5.5 BenchCAD research

Historical Open3DModeling research on single-part T1 (dimensioned drawings) and T3 (four rendered views). The shared benchmark code is in [`benchmarks/`](../..), separate from this model's reports. These results are not Core leaderboard submissions.

- [Illustrated BenchCAD guide](benchcad-explained.md): plans, STEP files, scoring, and how to interpret a paired experiment.
- [Initial assessment and orchestration plan](t1-t3-orchestration-plan.md) and [results](t1-t3-orchestration-results.md).
- [Checkpoints 01–15](checkpoints): geometry controls, subscription transport, iterative repairs, evidence delivery, and orientation diagnostics. Charts and illustrations from unrestricted or synthetic inputs stay with their reports.

For historical model replay, explicitly pass `--model anthropic/claude-sonnet-5.5` to `python -m benchmarks.benchcad` (OpenRouter), or `--model claude-sonnet-5.5 --effort medium` to the `run` command of `benchmarks.feature_repair` or `benchmarks.footprint_repair` (OMP/Copilot). Match the remaining settings and case cohort from the specific checkpoint. Gated datasets, reference geometry, case-level outputs, traces, and provider event logs are not included.
