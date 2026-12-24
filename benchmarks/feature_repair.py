"""Run the sealed T3 feature-evidence experiment with a Copilot subscription."""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from hashlib import file_digest
import json
import os
from pathlib import Path
import shutil
import subprocess
from time import perf_counter
from typing import Any

from build123d import export_step, import_step
from nanocct.Standard import Standard_Failure, Standard_OutOfMemory
from pydantic import ValidationError

from benchmarks.benchcad import BenchCAD, Case, TASKS, render_views
from benchmarks.check_feature import FeatureQuery, check_feature
from benchmarks.checkpoint_profiles import ProfilePlan, compile_plan, proposal_schema

_MODEL = "gpt-6.2-sol"
_EFFORTS = ("low", "medium", "high", "xhigh", "max")
_ARMS = ("plain", "feature")
_PROBE = (
    "Using only the supplied public views and draft, choose one visible opening, recess, or gap that is likely missing or "
    "mis-built in this draft. Cite evidence from the public views, not the draft rendering. Locate it in the draft's coordinate "
    "system (the draft plan uses millimeters). Propose one +X, +Y, or +Z line from point_mm with increasing signed offsets "
    "clear_from_mm to clear_to_mm over which the proposed feature should be empty. Use the narrowest supported axial span. "
    "Mark depth unresolved if the visible views do not support that clear span. A rim alone does not establish a through hole. "
    "If no exact correspondence is supported, choose your best hypothesis and mark depth unresolved. Return only the feature query via yield."
)
_REPAIR = (
    "Review this frozen draft against the original four public views and return one complete replacement plan or retain the draft "
    "if it is already the best supported reconstruction. Use no tools except the final yield. Match world orientation and relative "
    "dimensions. The draft render, from nominal cameras, is evidence about the draft, not the target. Do not assume that the "
    "interior of a visible outline is filled, or claim a hidden depth based on a rim alone.\n\nFrozen draft plan:\n"
)
_REPAIR_SYSTEM = (
    "You are a CAD planner. Return one complete plan via the yield tool, not code. Use at most 12 ordered Boolean operations; "
    "start with add, change material with each operation, and end with exactly one connected solid. A box or cylinder origin is "
    "the lower XYZ bounding-box corner; the two transverse extents of a cylinder are its equal diameter. Coordinates are in "
    "millimeters and Z is up. To extrude an XY profile, supply start and each ordered endpoint to; optional via makes a circular "
    "arc. Close the loop by returning the last endpoint to start, and extrude +Z from z by a positive height."
)


def _read(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _write(path: Path, value: Any) -> None:
    with path.open("x", encoding="utf-8") as stream:
        json.dump(value, stream, indent=2, allow_nan=False)
        stream.write("\n")


def _sha(path: Path) -> str:
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def _model_call(directory: Path, schema: dict, system: str, prompt: str, images: dict[str, Path], *,
                model: str = _MODEL, effort: str = "medium") -> tuple[dict | None, dict]:
    directory.mkdir(mode=0o700)
    _write(directory / "schema.json", schema)
    _write(directory / "prompt.json", {"system": system, "prompt": prompt, "images": {k: _sha(v) for k, v in images.items()}})
    for name, source in images.items():
        shutil.copyfile(source, directory / name)
    env = {k: v for k, v in os.environ.items() if k not in {
        "OPENROUTER_API_KEY", "ANTHROPIC_API_KEY", "OPENAI_API_KEY", "BWS_ACCESS_TOKEN",
    }}
    command = [
        "omp", "--print", "--mode=json", f"--model=github-copilot/{model}", f"--thinking={effort}", "--no-session",
        "--no-tools", "--no-skills", "--no-rules", "--no-context-files", "--no-extensions", "--no-lsp",
        "--offline", "--no-prewalk", "--max-time=3m", "--output-schema=schema.json", "--system-prompt", system,
        *(f"@{name}" for name in images), prompt,
    ]
    start = perf_counter()
    with (directory / "events.jsonl").open("x") as stdout, (directory / "omp.stderr").open("x") as stderr:
        result = subprocess.run(command, cwd=directory.resolve(), env=env, stdout=stdout, stderr=stderr, timeout=210, check=False)
    seconds = perf_counter() - start
    assistant = []
    yields = []
    valid_images = False
    with (directory / "events.jsonl").open(encoding="utf-8") as stream:
        for event in map(json.loads, stream):
            if event.get("type") == "message_end":
                message = event["message"]
                if message.get("role") == "assistant":
                    assistant.append(message)
                elif message.get("role") == "user":
                    valid_images |= sum(part.get("type") == "image" for part in message.get("content", [])) == len(images)
            elif event.get("type") == "tool_execution_end" and event.get("toolName") == "yield":
                yields.append(event.get("isError") is False)
    usage = [message.get("usage") or {} for message in assistant]
    credits = [item.get("aiu", {}).get("nano") for item in usage]
    row = {
        "seconds": round(seconds, 3), "credits": sum(credits) / 1e9 if credits and all(n is not None for n in credits) else None,
        "exit_code": result.returncode, "assistant_turns": len(assistant), "first_yield_accepted": yields[:1] == [True],
        "requested_model": f"github-copilot/{model}", "requested_effort": effort,
        "usage": [{"provider": message.get("provider"), "model": message.get("model"), **item}
                  for message, item in zip(assistant, usage, strict=True)],
        "failure": "transport",
    }
    data = None
    if not result.returncode and len(assistant) == 1 and yields == [True] and valid_images:
        first = assistant[0]
        if (first.get("provider"), first.get("model"), first.get("stopReason")) == ("github-copilot", model, "toolUse"):
            calls = [part for part in first.get("content", []) if part.get("type") == "toolCall"]
            if len(calls) == 1 and calls[0].get("name") == "yield":
                payload = calls[0]["arguments"]["data"]
                data = json.loads(payload) if isinstance(payload, str) else payload
                _write(directory / "output.json", data)
                row["failure"] = None
    _write(directory / "usage.json", row)
    return data, row


def _stage(case_dir: Path, draft: Path, run: Path) -> Path:
    source = case_dir / "input" / "views.png"
    frozen = _read(draft / "freeze.json")
    step = draft / "candidate.step"
    if not frozen["valid_step"] or _sha(step) != frozen["step_sha256"]:
        raise ValueError("Draft STEP does not match its freeze")
    proposal = draft / "proposal.json"
    ProfilePlan.model_validate_json(proposal.read_bytes())
    run.mkdir(mode=0o700, parents=True)
    sources = {"public-views.png": source, "draft.step": step, "draft-plan.json": proposal}
    for name, path in sources.items():
        shutil.copyfile(path, run / name)
    if _sha(run / "draft.step") != frozen["step_sha256"]:
        raise ValueError("Staged STEP does not match draft")
    _write(run / "inputs.json", {"case": case_dir.name, "sha256": {name: _sha(run / name) for name in sources}})
    return run


def _inline(node: Any, definitions: dict) -> Any:
    if isinstance(node, list):
        return [_inline(item, definitions) for item in node]
    if isinstance(node, dict):
        if "$ref" in node:
            return _inline(definitions[node["$ref"].removeprefix("#/$defs/")], definitions)
        return {key: _inline(value, definitions) for key, value in node.items()}
    return node


def run_pair(case_dir: Path, draft: Path, run: Path, *, model: str = _MODEL, effort: str = "medium") -> None:
    _stage(case_dir, draft, run)
    solid, = import_step(run / "draft.step").solids()
    images = {name: run / name for name in ("public-views.png", "draft-views.png")}
    render_views(solid, images["draft-views.png"])
    target = TASKS["t3_part2step"][1]
    plan = json.dumps(_read(run / "draft-plan.json"), separators=(",", ":"))
    probe, probe_meta = _model_call(run / "probe", FeatureQuery.model_json_schema(),
                                    "You select one checkable visible CAD feature. Use only the supplied artifacts.",
                                    target + "\n" + _PROBE + "\nFrozen draft plan:\n" + plan, images,
                                    model=model, effort=effort)
    tool_start = perf_counter()
    report = None
    if probe is not None:
        try:
            query = FeatureQuery.model_validate(probe)
        except ValidationError as error:
            probe_meta.update(failure="query_validation", detail=str(error))
        else:
            report = check_feature(solid, query, images["draft-views.png"], run / "feature-overlay.png")
            _write(run / "feature-evidence.json", report)
    probe_meta["tool_seconds"] = round(perf_counter() - tool_start, 3)
    _write(run / "probe-status.json", probe_meta)

    schema = proposal_schema()
    definitions = schema.pop("$defs", {})
    schema = _inline(schema, definitions)

    def repair(arm: str) -> dict:
        prompt = target + "\n" + _REPAIR + plan
        attachments = images
        if arm == "feature" and report is not None:
            prompt += ("\n\nOne feature diagnostic follows. It tests a hypothesis against the DRAFT, not hidden target geometry. "
                       "Use it only with the cited input views; do not infer a depth marked not observable. Leave other features "
                       "alone unless the public views independently contradict them.\n" + json.dumps({"hypothesis": probe, "measurement": report}))
            overlay = run / "feature-overlay.png"
            if overlay.is_file():
                attachments = {**images, "feature-overlay.png": overlay}
        output = run / arm
        data, row = _model_call(output, schema, _REPAIR_SYSTEM, prompt, attachments, model=model, effort=effort)
        row.update(arm=arm, valid_step=False, geometry_evidence=arm == "feature" and report is not None)
        if data is not None:
            try:
                candidate = ProfilePlan.model_validate(data)
            except ValidationError as error:
                row.update(failure="schema", detail=str(error))
            else:
                try:
                    part = compile_plan(candidate)
                    step = output / "candidate.step"
                    if export_step(part, step) and step.stat().st_size:
                        row.update(valid_step=True, step_sha256=_sha(step), failure=None)
                    else:
                        row.update(failure="export")
                except Standard_OutOfMemory:
                    raise
                except (ValueError, RuntimeError, Standard_Failure) as error:
                    row.update(failure="kernel", detail=str(error))
        return row

    with ThreadPoolExecutor(max_workers=2) as pool:
        rows = dict(zip(_ARMS, pool.map(repair, _ARMS), strict=True))
    _write(run / "freeze.json", {"case": case_dir.name, "baseline": {"valid_step": True, "step_sha256": _sha(run / "draft.step")},
                                 "probe": probe_meta, **rows})


def grade_pair(bench: BenchCAD, case_dir: Path, run: Path, draft_grade: Path) -> None:
    case = Case.load(case_dir)
    row = _read(run / "freeze.json")
    if case.task != "T3" or row["case"] != case.directory.name:
        raise ValueError("Case does not match run freeze")
    baseline = _read(draft_grade)
    if baseline["case"] != row["case"] or baseline["step_sha256"] != row["baseline"]["step_sha256"]:
        raise ValueError("Saved baseline score does not match draft freeze")
    if _sha(run / "draft.step") != row["baseline"]["step_sha256"]:
        raise ValueError("Frozen draft changed before scoring")
    row["baseline"].update(score=baseline["score"], corrected_overlap=baseline["iou_term"], topology=baseline["topology"])
    for arm in _ARMS:
        track = row[arm]
        if not track["valid_step"]:
            track.update(score=None, corrected_overlap=None)
            continue
        step = run / arm / "candidate.step"
        if _sha(step) != track["step_sha256"]:
            raise ValueError("Frozen repair changed before scoring")
        metrics = bench.score(case, step)
        track.update(metrics, corrected_overlap=metrics.get("iou_term"))
    _write(run / "grade.json", row)


def main() -> None:
    cli = argparse.ArgumentParser(description=__doc__)
    ops = cli.add_subparsers(dest="op", required=True)
    run = ops.add_parser("run")
    run.add_argument("case", type=Path)
    run.add_argument("draft", type=Path)
    run.add_argument("output", type=Path)
    run.add_argument("--model", default=_MODEL, help="GitHub Copilot model ID (default: %(default)s)")
    run.add_argument("--effort", choices=_EFFORTS, default="medium")
    grade = ops.add_parser("grade")
    grade.add_argument("case", type=Path)
    grade.add_argument("output", type=Path)
    grade.add_argument("draft_grade", type=Path)
    grade.add_argument("--benchcad", type=Path, required=True)
    grade.add_argument("--scorer-python", type=Path, required=True)
    args = cli.parse_args()
    if args.op == "run":
        run_pair(args.case, args.draft, args.output, model=args.model, effort=args.effort)
    else:
        grade_pair(BenchCAD(args.benchcad.resolve(), args.scorer_python.absolute()), args.case, args.output, args.draft_grade)


if __name__ == "__main__":
    main()
