"""Summarize local BenchCAD T1/T3 JSONL results without running the scorer."""

import argparse
import json
import math
import random
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from statistics import fmean

FIXED = "fixed-policy"
ROUTED = "routed-policy"
TIE_TOLERANCE = 1e-12
BOOTSTRAP_SAMPLES = 10_000
SETTINGS = ("model", "benchcad_commit", "provider", "effort", "max_tokens")


@dataclass(frozen=True)
class Record:
    data: dict
    file: Path
    invocation: tuple
    calls: tuple


def _number(value, maximum=math.inf):
    if type(value) in (int, float) and 0 <= value <= maximum and math.isfinite(value):
        return value
    return None


def _identifier(value):
    return value if isinstance(value, str) and value else None


def _list(value):
    return value if isinstance(value, list) else ()


def _read(paths):
    records = []
    costs = {}
    conflicts = set()
    seen = set()
    for file in paths:
        source = file.resolve()
        if source in seen:
            continue
        seen.add(source)
        with file.open(encoding="utf-8") as stream:
            for line_number, line in enumerate(stream, 1):
                if not line.strip():
                    continue
                try:
                    row = json.loads(line)
                    if not isinstance(row, dict) or not all(_identifier(row.get(key))
                                                            for key in ("task", "case", "trial")):
                        raise ValueError("expected a result object with string task, case, and trial")
                except ValueError as error:
                    raise ValueError(f"{file}:{line_number}: {error}") from error
                run_id = _identifier(row.get("run_id"))
                invocation = ("run", run_id) if run_id is not None else ("file", source)
                ids = _list(row.get("call_ids"))
                usage = _list(row.get("usage"))
                count = row.get("calls")
                count = max(len(ids), len(usage), count if type(count) is int else 0)
                calls = []
                for index in range(count):
                    call_id = _identifier(ids[index]) if index < len(ids) else None
                    if call_id is not None:
                        key = ("id", invocation, call_id)
                    elif index == 0:
                        # Historical A/B/C rows share one initial draft per file/task/case.
                        key = ("first", invocation, row["task"], row["case"])
                    else:
                        key = ("row", source, line_number, index)
                    calls.append(key)
                    item = usage[index] if index < len(usage) else None
                    cost = _number(item.get("cost")) if isinstance(item, dict) else None
                    existing = costs.setdefault(key, cost)
                    if cost is not None:
                        if existing is None:
                            costs[key] = cost
                        elif cost != existing:
                            conflicts.add(key)
                records.append(Record(row, file, invocation, tuple(calls)))
    # A missing observation can be filled by another row; conflicting prices cannot.
    for key in conflicts:
        costs[key] = None
    return records, costs


def _spend(records, costs):
    keys = {key for record in records for key in record.calls}
    known = [costs[key] for key in keys if costs[key] is not None]
    subtotal = math.fsum(known)
    unknown = len(keys) - len(known)
    return {"known_usd": subtotal, "known_calls": len(known), "unknown_calls": unknown,
            "total_usd": None if unknown else subtotal}


def _mean(values):
    return fmean(values) if values else None


def _percentile(ordered, p):
    """Linearly interpolate, including a one-value sample; an empty sample has no percentile."""
    if not ordered:
        return None
    index = p * (len(ordered) - 1)
    lo, hi = math.floor(index), math.ceil(index)
    return ordered[lo] + (index - lo) * (ordered[hi] - ordered[lo])


def _scorer_failed(row):
    return bool(row.get("scorer_failure") or row.get("error"))


def _score(row):
    return None if _scorer_failed(row) else _number(row.get("score"), 1)


def _overlap(row, score, topology):
    has_direct_term = False
    for field in ("iou_term", "corrected_overlap", "iou24_norm", "iou_norm"):
        if field in row:
            has_direct_term = True
            if (value := _number(row[field], 1)) is not None:
                return value
    if has_direct_term or topology is None or row.get("coverage", 1) != 1:
        return None
    # Legacy v2.1 rows logged topology and the fused score, not the corrected term.
    # The historical `iou` column is raw 64³ IoU and is not a substitute.
    value = (score - 0.2 * topology) / 0.8
    return min(1., max(0., value)) if -TIE_TOLERANCE <= value <= 1 + TIE_TOLERANCE else None


def _trial(task, records, costs):
    scores, valid_scores, overlaps, topologies, extents, latencies = [], [], [], [], [], []
    valid_steps = known_steps = scorer_failures = 0
    finish_reasons, candidate_failures = Counter(), Counter()
    for record in records:
        row = record.data
        valid = row.get("valid_step")
        valid_steps += valid is True
        known_steps += type(valid) is bool
        failed = _scorer_failed(row)
        scorer_failures += failed
        finish_reasons.update(reason for reason in _list(row.get("finish_reasons")) if _identifier(reason))
        if failure := _identifier(row.get("failure")):
            candidate_failures[failure] += 1
        if (latency := _number(row.get("latency_seconds"))) is not None:
            latencies.append(latency)
        score = None if failed else _number(row.get("score"), 1)
        if score is None:
            continue
        scores.append(score)
        if valid is False:
            continue
        if valid is True:
            valid_scores.append(score)
        topology = _number(row.get("topology"), 1)
        if topology is not None:
            topologies.append(topology)
        if (overlap := _overlap(row, score, topology)) is not None:
            overlaps.append(overlap)
        if task == "T1":
            values = _list(row.get("sorted_extent_error_mm"))
            if len(values) == 3 and all(_number(value) is not None for value in values):
                extents.append(max(values))
    latencies.sort()
    summary = {
        "cases": len(records), "valid_steps": valid_steps, "step_observations": known_steps,
        "valid_step_rate": valid_steps / known_steps if known_steps else None,
        "scored_cases": len(scores), "scorer_failures": scorer_failures,
        "unscored_cases": len(records) - len(scores) - scorer_failures,
        "mean_score": _mean(scores), "mean_score_valid_step": _mean(valid_scores),
        "mean_corrected_overlap": _mean(overlaps), "corrected_overlap_cases": len(overlaps),
        "mean_topology": _mean(topologies), "topology_cases": len(topologies),
        "cost": _spend(records, costs), "latency_cases": len(latencies),
        "p50_latency_seconds": _percentile(latencies, .5), "p95_latency_seconds": _percentile(latencies, .95),
        "finish_reasons": finish_reasons, "candidate_failures": candidate_failures,
    }
    if task == "T1":
        summary.update(max_sorted_extent_error_mm=max(extents, default=None),
                       mean_max_sorted_extent_error_mm=_mean(extents), extent_cases=len(extents))
    return summary


def _case_bootstrap(deltas):
    if len(deltas) < 2:
        return None
    rng = random.Random(0)
    means = sorted(fmean(rng.choices(deltas, k=len(deltas))) for _ in range(BOOTSTRAP_SAMPLES))
    return [_percentile(means, .025), _percentile(means, .975)]


def _comparison(records):
    # Match arms within the invocation before collapsing repeated evaluations of a case.
    # Replicates of one case are not independent bootstrap samples.
    pairs = defaultdict(lambda: defaultdict(set))
    for record in records:
        row = record.data
        if row["trial"] in (FIXED, ROUTED):
            pairs[record.invocation, row["case"]][row["trial"]].add(_score(row))
    if not pairs:
        return None
    by_case = defaultdict(list)
    paired = 0
    for (_, case), arms in pairs.items():
        fixed = arms.get(FIXED)
        routed = arms.get(ROUTED)
        if fixed and routed and len(fixed) == len(routed) == 1 and None not in fixed and None not in routed:
            by_case[case].append(next(iter(routed)) - next(iter(fixed)))
            paired += 1
    case_deltas = {case: fmean(by_case[case]) for case in sorted(by_case)}
    deltas = list(case_deltas.values())
    wins = sum(delta > TIE_TOLERANCE for delta in deltas)
    losses = sum(delta < -TIE_TOLERANCE for delta in deltas)
    return {"paired_cases": len(deltas), "paired_observations": paired, "incomplete_pairs": len(pairs) - paired,
            "mean_delta": _mean(deltas), "wins": wins, "ties": len(deltas) - wins - losses, "losses": losses,
            "case_deltas": case_deltas, "bootstrap_95_ci": _case_bootstrap(deltas)}


def _settings(row):
    cap = row.get("max_tokens")
    cap = cap if type(cap) is int and cap > 0 else None
    return (*(_identifier(row.get(key)) for key in SETTINGS[:-1]), cap)


def _settings_metadata(settings):
    return dict(zip(SETTINGS, settings))


def _task(task, records, costs):
    trials = defaultdict(list)
    for record in records:
        trials[record.data["trial"]].append(record)
    return {"trials": {trial: _trial(task, rows, costs) for trial, rows in trials.items()},
            "fixed_vs_routed": _comparison(records)}


def summarize(paths):
    records, costs = _read(paths)
    by_task = defaultdict(lambda: defaultdict(list))
    by_run = defaultdict(lambda: defaultdict(list))
    for record in records:
        row = record.data
        settings = _settings(row)
        # With no recorded cap, different files cannot establish the same calibration setting.
        source = record.file if settings[-1] is None else None
        by_task[row["task"]][settings, source].append(record)
        by_run[record.file, _identifier(row.get("run_id")), settings][row["task"]].append(record)

    tasks = {}
    for task, variants in by_task.items():
        summaries = [{**_settings_metadata(settings), "file": str(source) if source is not None else None,
                      **_task(task, rows, costs)} for (settings, source), rows in variants.items()]
        tasks[task] = {"actual_spend": _spend((row for group in variants.values() for row in group), costs),
                       **(summaries[0] if len(summaries) == 1 else {"variants": summaries})}

    runs = [{"file": str(file), "run_id": run_id, **_settings_metadata(settings),
             "actual_spend": _spend((row for group in groups.values() for row in group), costs),
             "tasks": {task: _task(task, group, costs) for task, group in groups.items()}}
            for (file, run_id, settings), groups in by_run.items()]
    return {
        "actual_spend": _spend(records, costs), "tasks": tasks, "runs": runs,
        "notes": {
            "cost": "Trial costs include shared calls; only actual spend deduplicates across trials. "
                    "A known subtotal excludes unreported or conflicting call prices.",
            "score": "Mean partial score includes explicit no-STEP zeros, not scorer failures or missing scores. "
                     "Geometry summaries use only available measurements on scored submissions.",
            "latency": "Percentiles linearly interpolate the reported latency in seconds.",
            "comparison": "Deltas are routed minus fixed; only complete within-invocation pairs contribute. "
                          "Repeated pairs are averaged per case. The seeded percentile bootstrap resamples cases "
                          "and is omitted for fewer than two; tiny samples are exploratory.",
        },
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("files", type=Path, nargs="+", metavar="RESULTS.jsonl")
    args = parser.parse_args(argv)
    try:
        report = summarize(args.files)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2, sort_keys=True, allow_nan=False))


if __name__ == "__main__":
    main()
