# Checkpoint 15 — Trial 8: isolate the pose, then check what the images can prove

**Result:** the plain repair already contained a good shape. A rigid quarter-turn about world Z was sufficient to beat the higher-scoring Sonnet repeat. The new human-tracing protocol is ready but has not collected human annotations. No product changes or new model calls.

## What the ablation changes

[Checkpoint 14](14-visible-footprint-calibration.md) found a large difference between two same-input repairs on Trial 8. Neither saw measured feature evidence. Their plans changed three things together: world orientation, channel depth, and the layout and depth of the four hole cuts. The ablation starts with the frozen plain repair and crosses those three factors: original vs. quarter-turn; original vs. repeat channel depth; original vs. repeat hole layout **and** depth as one bundle. The pure rotation is a rigid CAD transform, not a regenerated plan. The two direction controls (+90° and −90°) were geometrically equivalent for this symmetric part.

The builder had no reference access. Nine arms were frozen with SHA-256 hashes and one valid solid each. The rotation preserved volume, and the combined rebuild had zero measured difference from the retained repeat under Boolean subtraction in both directions. The pinned evaluator scored six frozen arms fresh and reused three earlier grades only after verifying exact bytes or geometric equivalence. Grade provenance marks the difference. Equivalent STEP encodings can differ slightly in tessellation; do not interpret sub-point differences as robust effects.

All four unrotated variants had zero corrected overlap, with unchanged topology. **Rotation alone produced the strongest shape agreement, beating the repeat that also changed geometry.** Once rotated, changing channel depth substantially reduced overlap. The hole bundle had a small effect by itself; this does not separate placement from depth. Individual scores are retained locally. The quarter-turn does not explain every case: the [earlier proper-rotation diagnostic](10-proper-rotation-diagnostic.md) found little recoverable overlap on different parts. Pose and material errors are distinct, and each can dominate on different cases.

The production hypothesis is not “always rotate 90°.” It is “check a visible feature's direction against the published camera frame, correct a defensible axis contradiction while holding geometry fixed, and abstain otherwise.” The evaluator found the high-scoring orientation after freeze; this is not proof that the harness can pick it from the images. Test that with unused cases and score-blind selection. Log sorted extents and topology as diagnostics, not substitutes for axis evidence.

## What the tracing calibration can establish

The exact view #2 tiles for the eight eligible drafts are staged in a private, local packet along with two original synthetic controls: a matching outline and a contradictory outline. The annotator page shows only the pixels and opaque card labels. It does not show scores, plans, references, other annotations, or the expected control verdicts. Each of two independent human annotators should trace the **same corresponding visible feature** in the target and draft, or abstain with a reason; an outline is not evidence of depth. The packet preserves the upstream canary and must not be redistributed.

The evaluator verifies the packet and image hashes and freezes inter-annotator agreement before running the unchanged footprint checker on each trace. Per-image annotator agreement uses IoU of the two traced polygons in that image's coordinates (no alignment; ≥0.65 on both images). This measures whether both people traced the same region, not whether the two shapes match. The footprint checker keeps its prior contrast, shape, and abstention thresholds. Report the number jointly traceable, agreed, edge-supported, and classified as contradiction by **both**. If the controls fail, the calibration is not interpretable. The browser flow and both synthetic checker controls passed; **no human traceability or contradiction rate has been measured**.

- **If at least two reproducible contradictions are recovered:** prioritize extracting the visible contours that Sonnet missed, then compare repair with and without delivered evidence at the same call budget.
- **If annotators agree on a real discrepancy but the unchanged checker rejects it:** examine rendering and edge support before changing thresholds.
- **If annotators cannot agree on correspondence:** try a second public view or a more directly observable feature, rather than asking the repair model to guess.

The [illustrated guide](../benchcad-explained.md) explains the input-to-STEP pipeline, metrics, causal comparisons, and the difference between geometric evidence and a valid export.

**Local artifacts:** `.git/benchcad-run/checkpoint15/ablation/summary.json` contains freeze provenance, factor contrasts, and cached/fresh grade sources. The separate private tracing page is `.git/benchcad-run/checkpoint15/trace-packet/trace.html`. After two independent submissions, use `python -m benchmarks.footprint_annotations review PACKET_DIR FIRST.json SECOND.json NEW_OUTPUT_DIR`. No gated images or reference geometry are included in this report.
