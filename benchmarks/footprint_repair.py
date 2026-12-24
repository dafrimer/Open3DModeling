"""Run and separately grade paired T3 repairs with a shared opening hypothesis."""

from __future__ import annotations

import argparse
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from functools import partial
import json
from pathlib import Path
import shutil
from subprocess import TimeoutExpired
from time import perf_counter

from build123d import export_step, import_step
from nanocct.Standard import Standard_Failure, Standard_OutOfMemory
from PIL import Image
from pydantic import ValidationError

from benchmarks.benchcad import BenchCAD, Case, TASKS, render_views
from benchmarks.check_footprint import FootprintQuery, check_footprint
from benchmarks.checkpoint_profiles import ProfilePlan, compile_plan, proposal_schema
from benchmarks.feature_repair import _ARMS, _MODEL, _REPAIR, _REPAIR_SYSTEM, _inline, _model_call, _read, _sha, _stage, _write

_TARGET = TASKS["t3_part2step"][1]
_PUBLIC_BORDER = 4  # BenchCAD envs/common/bench_views.py: frame and gutters of the 2x2 composite.
_ModelCall = Callable[[Path, dict, str, str, dict[str, Path]], tuple[dict | None, dict]]
_ONE_SHOT = (
    " Pick one plausible size, preserve proportions, use only operations in the schema, and do not invent a solid backing plate."
    " Reconcile the visible features across all views before constructing the solid. Distinguish actual material from the space enclosed by "
    "its apparent outline. Identify openings, recesses, gaps and visible wall thicknesses. Check each proposed addition against the other views "
    "for unsupported filling, and each removal for unintended loss of visible material. Choose the simplest faithful connected construction."
)
_HYPOTHESIS_SYSTEM = "You select one checkable visible CAD feature. Use only the supplied images and draft plan."
_HYPOTHESIS = (
    "Select one visible opening or recess on the public image and propose its correspondence in the draft. Prefer a defensible "
    "correspondence with a suspected footprint mismatch. Describe the feature and cite public-image evidence; use the other views "
    "only as context. Trace the actual mouth outline, not its far wall, hidden edges, or the outline you would like to see. Trace "
    "each outline in its own attached view 2 tile (the exact +X,+Y,+Z camera, top right on each sheet). Each [x,y] is normalized "
    "within the entire separate tile, with [0,0] at its top left and [1,1] at its bottom right; use neither full-sheet nor part-bound "
    "coordinates. Supply ordered boundary vertices without repeating the first. Use null for an absent, obscured, or uncertain "
    "outline; use null for both when you cannot identify a defensible correspondence. A visible outline does not establish depth. "
    "The attachments are the public sheet, draft sheet, public tile, and draft tile, in that order. Return only the footprint "
    "query via yield.\n\nFrozen draft plan:\n"
)
_SHARED_REVIEW = (
    "\n\nThe first image is the public sheet and the second is the nominal draft sheet. The shared feature hypothesis below is "
    "a proposal, not a geometric result. Its coordinates are normalized within each "
    "separate top-right tile, with x right and y down. Evaluate the named opening against the public views. If a measured "
    "footprint report is supplied, use it only conditional on the proposed correspondence; it does not establish depth or a "
    "through opening. Preserve unrelated features unless the public views independently contradict them.\n\nShared feature hypothesis:\n"
)


def _public_views(case_dir: Path) -> Path:
    source = case_dir / "input" / "views.png"
    if source.parent.is_symlink() or source.is_symlink():
        raise ValueError("Refusing symbolic-link public input")
    return source


def _schema(schema: dict) -> dict:
    return _inline(schema, schema.pop("$defs", {}))


def _call(directory: Path, schema: dict, system: str, prompt: str, images: dict[str, Path], *,
          model: str, effort: str) -> tuple[dict | None, dict]:
    start = perf_counter()
    try:
        return _model_call(directory, schema, system, prompt, images, model=model, effort=effort)
    except TimeoutExpired:
        row = {"seconds": round(perf_counter() - start, 3), "credits": None, "failure": "timeout",
               "requested_model": f"github-copilot/{model}", "requested_effort": effort}
        _write(directory / "usage.json", row)
        return None, row


def _candidate(data: dict | None, row: dict, step: Path) -> None:
    row.update(valid_step=False, step_sha256=None)
    if data is None:
        return
    try:
        plan = ProfilePlan.model_validate(data)
    except ValidationError as error:
        row.update(failure="schema", detail=str(error))
        return
    try:
        part = compile_plan(plan)
        if export_step(part, step) and step.stat().st_size:
            row.update(valid_step=True, step_sha256=_sha(step), failure=None)
        else:
            row.update(failure="export")
    except Standard_OutOfMemory:
        raise
    except (ValueError, RuntimeError, Standard_Failure) as error:
        row.update(failure="kernel", detail=str(error))


def _baseline(case_dir: Path, run: Path, draft: Path | None, schema: dict, call: _ModelCall) -> tuple[dict, dict]:
    source = _public_views(case_dir)
    public = run / "public-views.png"
    if draft is not None:
        original = _read(draft / "freeze.json")
        if original["case"] != case_dir.name:
            raise ValueError("Checkpoint 12 draft does not match the model case")
        _stage(case_dir, draft, run)
        inputs = _read(run / "inputs.json")["sha256"]
        if _sha(draft / "views.png") != inputs[public.name]:
            raise ValueError("Checkpoint 12 draft used a different public image")
        nano = [(item.get("usage") or {}).get("aiu", {}).get("nano") for item in original.get("usage", [])]
        row = {
            "source": "checkpoint12", "seconds": original.get("seconds"),
            "credits": sum(nano) / 1e9 if nano and all(n is not None for n in nano) else None,
            "valid_step": True, "step_sha256": inputs["draft.step"], "failure": None,
        }
    else:
        run.mkdir(mode=0o700, parents=True)
        shutil.copyfile(source, public)
        inputs = {public.name: _sha(public)}
        output = run / "baseline"
        data, row = call(output, schema, _REPAIR_SYSTEM, _TARGET + _ONE_SHOT, {public.name: public})
        row["source"] = "fresh"
        step = run / "draft.step"
        _candidate(data, row, step)
        if row["valid_step"]:
            plan = run / "draft-plan.json"
            shutil.copyfile(output / "output.json", plan)
            inputs.update({plan.name: _sha(plan), step.name: row["step_sha256"]})
        _write(run / "inputs.json", {"case": case_dir.name, "sha256": inputs})
    return row, inputs


def _crop_view_two(sheet: Path, destination: Path, border: int) -> None:
    with Image.open(sheet) as image:
        width, height = image.size
        tile_w, extra_w = divmod(width - 3 * border, 2)
        tile_h, extra_h = divmod(height - 3 * border, 2)
        if extra_w or extra_h or min(tile_w, tile_h) <= 0:
            raise ValueError(f"{sheet.name}: expected a 2x2 view sheet")
        left = tile_w + 2 * border
        with destination.open("xb") as stream:
            image.crop((left, border, left + tile_w, border + tile_h)).save(stream, format="PNG")


def _unobserved(reason: str) -> dict:
    return {"verdict": "not_observable", "reason": reason, "metrics": {}}


def _skip(reason: str) -> dict:
    return {"seconds": None, "credits": None, "failure": reason}


def _probe(run: Path, images: dict[str, Path], plan: str, call: _ModelCall) -> tuple[str, dict, dict]:
    tiles = {name: run / f"{name}-view-2.png" for name in ("public", "draft")}
    _crop_view_two(images["public-views.png"], tiles["public"], _PUBLIC_BORDER)
    _crop_view_two(images["draft-views.png"], tiles["draft"], 0)
    probe, row = call(run / "probe", _schema(FootprintQuery.model_json_schema()), _HYPOTHESIS_SYSTEM,
                      _TARGET + "\n" + _HYPOTHESIS + plan, {**images, **{tile.name: tile for tile in tiles.values()}})
    start = perf_counter()
    query = None
    hypothesis = json.dumps(probe, separators=(",", ":"))
    if probe is None:
        report = _unobserved("No accepted footprint hypothesis")
    else:
        try:
            query = FootprintQuery.model_validate_json(hypothesis)
        except ValidationError as error:
            row.update(failure="query_validation", detail=str(error))
            hypothesis = "null"
            report = _unobserved("The footprint hypothesis did not validate")
        else:
            report = check_footprint(query, tiles["public"], tiles["draft"], run / "feature-overlay.png")
    row.update(report, tool_seconds=round(perf_counter() - start, 3), feature=query.feature if query is not None else None,
               evidence=query.evidence if query is not None else None, actionable=report["verdict"] == "contradicted")
    return hypothesis, row, report


def run_pair(case_dir: Path, run: Path, *, draft: Path | None = None,
             model: str = _MODEL, effort: str = "medium") -> None:
    """Freeze a baseline and two candidates using only public images and the draft."""
    case_dir = case_dir.resolve()
    schema = _schema(proposal_schema())
    call = partial(_call, model=model, effort=effort)
    baseline, inputs = _baseline(case_dir, run, draft, schema, call)
    frozen = {"case": case_dir.name, "public_views_sha256": inputs["public-views.png"], "baseline": baseline,
              "model": f"github-copilot/{model}", "effort": effort}
    _write(run / "baseline-freeze.json", {**frozen, "inputs_sha256": inputs})
    if baseline["valid_step"]:
        part, = import_step(run / "draft.step").solids()
        images = {name: run / name for name in ("public-views.png", "draft-views.png")}
        render_views(part, images["draft-views.png"])
        plan = json.dumps(_read(run / "draft-plan.json"), separators=(",", ":"))
        hypothesis, probe, report = _probe(run, images, plan, call)
        prompt = _TARGET + "\n" + _REPAIR + plan + _SHARED_REVIEW + hypothesis
        actionable = probe["actionable"]
        treatment_prompt, treatment_images = prompt, images
        if actionable:
            treatment_prompt = prompt + "\n\nMeasured visible footprint comparison:\n" + json.dumps(report, separators=(",", ":"))
            overlay = run / "feature-overlay.png"
            treatment_images = {**images, overlay.name: overlay}

        def repair(arm: str) -> dict:
            evidence = arm == "feature" and actionable
            output = run / arm
            data, row = call(output, schema, _REPAIR_SYSTEM, treatment_prompt if evidence else prompt,
                             treatment_images if evidence else images)
            _candidate(data, row, output / "candidate.step")
            row.update(arm=arm, geometry_evidence=evidence)
            return row

        with ThreadPoolExecutor(max_workers=2) as pool:
            rows: dict[str, dict] = dict(zip(_ARMS, pool.map(repair, _ARMS), strict=True))
    else:
        report = _unobserved("No valid frozen draft to compare")
        probe = {**_skip("baseline_invalid"), "tool_seconds": None, "feature": None, "evidence": None,
                 "actionable": False, **report}
        rows = {arm: {**_skip("baseline_invalid"), "arm": arm, "valid_step": False,
                      "step_sha256": None, "geometry_evidence": False} for arm in _ARMS}
    _write(run / "feature-evidence.json", report)
    _write(run / "probe-status.json", probe)
    _write(run / "freeze.json", {**frozen, "probe": probe, **rows})


def grade_pair(bench: BenchCAD, case_dir: Path, run: Path) -> None:
    """Verify the sealed case and all candidate hashes before invoking the scorer."""
    case = Case.load(case_dir)
    run = run.resolve()
    row = _read(run / "freeze.json")
    if case.task != "T3" or row["case"] != case.directory.name:
        raise ValueError("Case does not match run freeze")
    for public in (_public_views(case.directory), run / "public-views.png"):
        if _sha(public) != row["public_views_sha256"]:
            raise ValueError("Public image does not match run freeze")

    steps = {"baseline": run / "draft.step", **{arm: run / arm / "candidate.step" for arm in _ARMS}}
    for arm, step in steps.items():
        if row[arm]["valid_step"] and _sha(step) != row[arm]["step_sha256"]:
            raise ValueError(f"Frozen {arm} STEP changed before scoring")
    scored = {}
    for arm, step in steps.items():
        track = row[arm]
        if not track["valid_step"]:
            track.update(score=None, corrected_overlap=None)
            continue
        digest = track["step_sha256"]
        if digest not in scored:
            scored[digest] = bench.score(case, step)
        metrics = scored[digest]
        track.update(metrics, score=metrics.get("score"), corrected_overlap=metrics.get("iou_term"))
    _write(run / "grade.json", row)


def main() -> None:
    cli = argparse.ArgumentParser(description=__doc__)
    ops = cli.add_subparsers(dest="op", required=True)
    run = ops.add_parser("run")
    run.add_argument("case", type=Path, metavar="MODEL_CASE_DIR")
    run.add_argument("output", type=Path, metavar="OUTPUT_DIR")
    run.add_argument("--draft", type=Path, metavar="CHECKPOINT12_DRAFT_DIR")
    run.add_argument("--model", default=_MODEL, help="GitHub Copilot model ID (default: %(default)s)")
    run.add_argument("--effort", choices=("low", "medium", "high", "xhigh", "max"), default="medium")
    grade = ops.add_parser("grade")
    grade.add_argument("case", type=Path, metavar="SCORE_CASE_DIR")
    grade.add_argument("output", type=Path, metavar="OUTPUT_DIR")
    grade.add_argument("--benchcad", type=Path, required=True)
    grade.add_argument("--scorer-python", type=Path, required=True)
    args = cli.parse_args()
    if args.op == "run":
        run_pair(args.case, args.output, draft=args.draft, model=args.model, effort=args.effort)
    else:
        grade_pair(BenchCAD(args.benchcad.resolve(), args.scorer_python.absolute()), args.case, args.output)


if __name__ == "__main__":
    main()
