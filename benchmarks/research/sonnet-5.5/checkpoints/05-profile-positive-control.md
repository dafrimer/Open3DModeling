# Checkpoint 05 — Image-only profile positive control

**Question from [03](03-subscription-feature-uptake.md):** Did Sonnet omit profiles because it could not express them, or because it was free to avoid them?

## Experiment

Two related shipped T3 dev images × two requirements: build one meaningful visible nonrectangular wall, shelf or recess using a closed polygon profile, or use at least one true circular `via` arc on such a feature. OMP GitHub Copilot Sonnet 5.5, medium effort, strict native Yield, original images only, 12-operation cap. First assistant turn is the submission budget; OMP's built-in schema retries were logged but do not earn first-pass credit.

| Case | Required profile | First Yield | Locally valid after transport correction | Official first-pass result |
|---|---|---|---|---|
| T3 / 1 | Polygon | Rejected: `mode_` invented | Yes | No submission |
| T3 / 1 | Arc | Rejected: `profile_extrusion: null` invented | Yes | No submission |
| T3 / 2 | Polygon | Rejected: `profile_extrusion: null` invented | Yes | No submission |
| T3 / 2 | Arc | Accepted, two profiles and three arcs | Yes | 5.00%; 0.00% corrected overlap |

The successful arc candidate built a semicircular base and curved wall. Its draft render lacks the target's main shelf separation and drive recess. Raw pinned IoU was 10.83%, below the 31.18% chance baseline. The experiment moves from **zero profile uptake when optional** to **demonstrated construction when required**, not better reconstruction. Three second turns fixed their payloads; these are diagnostic replays, not charged as successes or submitted for scoring. Seven actual Sonnet turns consumed **67,926 tokens / 12.10252 Copilot AI Credits** including the automatic retries. No OpenRouter.

## Astra and next change

Astra distinguished transport errors from geometry and picked exactly one change: compare the existing `$defs`/`$ref` transport schema with an equivalent inlined schema. Hold instructions, caps, field names, validation, provider, and first-turn accounting constant. Don't change feature inference until the effect of this change is measured. It proposed 20 independent attempts per arm for a decision trial; checkpoint 06 starts with a balanced small screen and treats any gain as provisional. Reference artifacts never enter generation.

**Evidence:** `.git/benchcad-run/loop-v3/proposals/05/`, retained OMP events and the frozen arc STEP, render, and pinned scorer output.
