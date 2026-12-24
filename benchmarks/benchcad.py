"""Run the Open3DModeling pilot and experiments against BenchCAD v2.1 T1/T3 STEP scorers."""

from __future__ import annotations

import argparse
import base64
from contextlib import contextmanager
from dataclasses import dataclass, field
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import perf_counter
from typing import TYPE_CHECKING, TypeGuard, cast
from uuid import uuid4

import httpx
from build123d import Vector, export_step
from nanocct.Standard import Standard_Failure, Standard_OutOfMemory
from PIL import Image, ImageDraw
from pydantic import ValidationError

from app.openrouter import INSTRUCTIONS, SCHEMA as APP_SCHEMA, URL, Proposal
from app.plans import Plan, solid

if TYPE_CHECKING:
    from build123d.topology.shape_core import Shape

SCHEMA = cast(dict, APP_SCHEMA)
DEFAULT_MODEL = "openai/gpt-6.2-sol"
DEFAULT_MAX_TOKENS = 2400
TASKS = {
    "t1_drawing2part": ("T1", "Reconstruct the part in millimeters from the drawing and its dimensioned views."),
    "t3_part2step": ("T3", "Reconstruct the part from the four orthographic views. Match their world orientation "
                     "and relative dimensions; choose one convenient global scale. In reading order the views "
                     "are approximately (-1,-1,1), exactly (1,1,1), approximately (-1,1,-1), and "
                     "approximately (1,-1,-1). World +Z is up."),
}
SYSTEM = INSTRUCTIONS + "\nFor this benchmark use a custom plan, not a recipe, and set fixture to null."
REVIEW = "Review the first response against the original input. Return a complete corrected plan or retain it if correct."
NOMINAL_DIRECTIONS = ((-1, -1, 1), (1, 1, 1), (-1, 1, -1), (1, -1, -1))
_MAX_EXPERIMENT_CALLS = 10  # A, at most five single-review arms, and at most two calls in each policy arm.
_KERNEL_ERRORS = (ValueError, RuntimeError, Standard_Failure)
_MEMORY_ERRORS = (MemoryError, Standard_OutOfMemory)


def _write_json(path: Path, value) -> None:
    with path.open("x", encoding="utf-8") as stream:
        json.dump(value, stream, indent=2, allow_nan=False)
        stream.write("\n")


def _text_sha256(text: str) -> str:
    return sha256(text.encode()).hexdigest()


def _file_sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


@dataclass(frozen=True)
class Case:
    directory: Path
    task: str
    instruction: str

    @classmethod
    def load(cls, directory: Path):
        manifest = json.loads((directory / "case.json").read_text())
        task = TASKS.get(manifest.get("env"))
        if task is None:
            raise ValueError(f"{directory}: only T1 and T3 cases are supported")
        source = directory / "input"
        if source.is_symlink() or not source.is_dir():
            raise ValueError(f"{directory}: expected a local input/ directory")
        return cls(directory.resolve(), *task)


def _is_number(value: object) -> TypeGuard[int | float]:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


@dataclass
class Reply:
    content: str
    usage: dict
    seconds: float
    finish_reason: str | None = "stop"
    failure: str | None = None
    failure_detail: str | None = None
    raw_content: str | None = None
    provider: str | None = None
    reported_model: str | None = None
    http_status: int | None = None
    request: dict = field(default_factory=dict)
    call_id: str | None = None

    @property
    def cost_usd(self) -> float | None:
        cost = self.usage.get("cost")
        return cost if _is_number(cost) and 0 <= cost < float("inf") else None


@dataclass
class Candidate:
    step: Path | None
    measurements: dict
    part: Shape | None = None
    directory: Path | None = None
    call_id: str | None = None
    stage_seconds: dict = field(default_factory=dict)


@dataclass(frozen=True)
class BenchCAD:
    root: Path
    python: Path

    def run(self, source: str, *args: Path | str) -> str:
        env = os.environ.copy()
        env.pop("OPENROUTER_API_KEY", None)
        return subprocess.check_output(
            [str(self.python), "-c", source, *(str(arg) for arg in args)],
            cwd=self.root, text=True, timeout=900, stderr=subprocess.DEVNULL, env=env,
        )

    def stage(self, case: Case, directory: Path) -> list[Path]:
        source = case.directory / "input"
        if source.is_symlink():
            raise ValueError("Refusing symbolic-link case input directory")
        if case.task == "T3":
            return [source / "views.png"]
        drawing = source / "drawing.pdf"
        if drawing.is_symlink():
            raise ValueError("Refusing symbolic-link drawing input")
        pdf = directory / drawing.name
        shutil.copyfile(drawing, pdf)
        self.run("import sys; from pathlib import Path; from envs.common.sandbox import _rasterize_pdf; "
                 "_rasterize_pdf(Path(sys.argv[1]))", pdf)
        return [directory / "drawing.png", *sorted(p for p in directory.glob("drawing*.png")
                                                   if p.name != "drawing.png")]

    def score(self, case: Case, step: Path, *, shape_only: bool = False) -> dict:
        result = self.run(
            """import json, sys
from pathlib import Path
from envs.common.score_case import score_case
case, step = map(Path, sys.argv[1:3])
gt = case / 'gt/gt.step'
if not gt.is_file():
    raise ValueError('Missing reference STEP')
result = score_case(case, step)
if result.get('metric') != 'part_v1':
    raise RuntimeError('Expected the BenchCAD part_v1 scorer')
metrics = {key: result[key] for key in (
    'score', 'iou', 'topology', 'coverage', 'iou_term', 'iou24_norm', 'iou_norm', 'iou24', 'iou_pinned',
) if key in result}
error = result.get('error')
if error and error.startswith('submission unusable:') and metrics.get('score') == 0:
    metrics['submission_failure'] = 'unusable_step'
elif error or result.get('iou_error') or 'topology' in result.get('missing', {}):
    metrics = {'score': None, 'scorer_failure': 'verifier_reported_error'}
else:
    from cadquery import importers
    def extents(path):
        bb = importers.importStep(str(path)).val().BoundingBox()
        return sorted((bb.xlen, bb.ylen, bb.zlen))
    try:
        actual, reference = extents(step), extents(gt)
        if sys.argv[3] == 'T1':
            metrics['sorted_extent_error_mm'] = [abs(a - b) for a, b in zip(actual, reference)]
        else:
            metrics['normalized_sorted_extent_error'] = [
                abs(a / actual[-1] - b / reference[-1]) for a, b in zip(actual, reference)
            ]
    except Exception:
        metrics['extent_diagnostic_failure'] = 'extent_measurement_failed'
print(json.dumps(metrics, default=float, allow_nan=False))
""",
            case.directory, step, case.task,
        )
        metrics = _json_result(result)
        if shape_only and _unit_interval(metrics.get("score")) and not metrics.get("submission_failure"):
            # Keep the optional reorientation outside the official pinned scorer and its failure path.
            try:
                result = self.run(
                    """import json, sys
from pathlib import Path
from envs.common.part_metric import iou_terms, load_shape
case, step = map(Path, sys.argv[1:])
r = iou_terms(load_shape(case / 'gt/gt.step'), load_shape(step), search=True)
print(json.dumps({'best_proper_rotation_iou': r['iou24'], 'best_proper_rotation_corrected_overlap': r['iou_term'],
                  'rotation_index': r['rotation_index']}, default=float, allow_nan=False))
""",
                    case.directory, step,
                )
                metrics["t3_shape_only"] = _json_result(result)
            except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
                metrics["t3_shape_only_failure"] = "diagnostic_unavailable"
        return metrics


def _json_result(result: str) -> dict:
    lines = result.splitlines()
    value = json.loads(lines[-1]) if lines else None
    if not isinstance(value, dict):
        raise ValueError("Expected a JSON object from the scorer")
    return value


def image_part(path: Path) -> dict:
    if path.is_symlink():
        raise ValueError(f"Refusing symbolic-link image input: {path.name}")
    encoded = base64.b64encode(path.read_bytes()).decode("ascii")
    return {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{encoded}"}}


def _provider_identifier(value, key: str) -> str | None:
    if isinstance(value, str) and (not key or key not in value) and re.fullmatch(r"[\w./: ()-]{1,128}", value):
        return value
    return None


def _usage(value) -> dict:
    """Keep numeric accounting fields, never free-form provider metadata or error messages."""
    if not isinstance(value, dict):
        return {}
    usage = {}
    for name, item in value.items():
        if not re.fullmatch(r"[a-z][a-z0-9_]{0,63}", name):
            continue
        if isinstance(item, dict):
            usage[name] = _usage(item)
        elif item is None or isinstance(item, (bool, int)) or (isinstance(item, float) and abs(item) < float("inf")):
            usage[name] = item
    return usage


def ask(client: httpx.Client, key: str, model: str, images: list[dict], instruction: str, *,
        max_tokens: int = DEFAULT_MAX_TOKENS, provider: str | None = None, effort: str | None = None,
        schema: dict = SCHEMA, system: str = SYSTEM, name: str = "cad_proposal") -> Reply:
    start = perf_counter()
    routing: dict[str, bool | list[str]] = {"require_parameters": True}
    if provider is not None:
        routing.update(only=[provider], allow_fallbacks=False)
    payload = {
        "model": model, "max_tokens": max_tokens, "provider": routing,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": [
            {"type": "text", "text": instruction}, *images,
        ]}],
        "response_format": {"type": "json_schema", "json_schema": {
            "name": name, "strict": True, "schema": schema,
        }},
    }
    if effort is not None:
        payload["reasoning"] = {"effort": effort}
    request = client.build_request("POST", URL, headers={"Authorization": f"Bearer {key}"}, json=payload)
    metadata = {
        "model": model, "provider": provider, "routing": routing, "effort": effort, "max_tokens": max_tokens,
        "schema_name": name, "schema_sha256": _text_sha256(json.dumps(schema, sort_keys=True)),
        "prompt_sha256": _text_sha256(instruction), "system_sha256": _text_sha256(system),
        "request_sha256": sha256(request.content).hexdigest(),
    }
    reply = Reply("", {}, 0.0, finish_reason=None, request=metadata)

    def failed(detail: str) -> Reply:
        reply.seconds = perf_counter() - start
        reply.failure, reply.failure_detail = "provider", detail
        return reply

    try:
        response = client.send(request)
        reply.http_status = response.status_code
        response.raise_for_status()
    except httpx.TimeoutException:
        return failed("request_timeout")
    except httpx.HTTPStatusError:
        return failed("http_status")
    except httpx.HTTPError:
        return failed("transport_error")
    try:
        body = response.json()
    except ValueError:
        return failed("invalid_response_envelope")
    if not isinstance(body, dict):
        return failed("invalid_response_envelope")
    reply.usage = _usage(body.get("usage"))
    reply.provider = _provider_identifier(body.get("provider"), key)
    reply.reported_model = _provider_identifier(body.get("model"), key)
    if body.get("error"):
        return failed("provider_error")
    choices = body.get("choices")
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        return failed("invalid_response_envelope")
    choice = choices[0]
    reply.finish_reason = _provider_identifier(choice.get("finish_reason"), key)
    if choice.get("error"):
        return failed("provider_error")
    message = choice.get("message")
    if reply.finish_reason is None or not isinstance(message, dict):
        return failed("invalid_response_envelope")
    content = message.get("content")
    if isinstance(content, str) and reply.finish_reason != "error":
        reply.raw_content = content.replace(key, "[redacted]") if key and key in content else content
    if reply.finish_reason == "stop":
        reply.content = reply.raw_content or ""
    else:
        reply.failure = "termination"
    reply.seconds = perf_counter() - start
    return reply


def render_views(shape, destination: Path, *, directions=NOMINAL_DIRECTIONS) -> None:
    """Orthographic draft views from supplied directions, never reference cameras."""
    start = perf_counter()
    vertices, triangles = shape.tessellate(0.15)
    center = shape.bounding_box().center()
    offsets = [vertex - center for vertex in vertices]
    scale = 136 / max(vertex.length for vertex in offsets)
    tile_size = 320
    directions = tuple(directions)
    cols = min(2, len(directions))
    rows = (len(directions) + cols - 1) // cols
    result = Image.new("RGB", (cols * tile_size, rows * tile_size), "white")
    draw = ImageDraw.Draw(result)
    views = []
    world_up = Vector(0, 0, 1)
    for i, direction in enumerate(directions):
        eye = Vector(direction).normalized()
        vertical = world_up if abs(world_up.dot(eye)) < 0.999999 else Vector(0, 1, 0)
        right = vertical.cross(eye).normalized()
        up = eye.cross(right)
        coords = [(v.dot(right), v.dot(up), v.dot(eye)) for v in offsets]
        row, col = divmod(i, cols)
        cx, cy = (col + 0.5) * tile_size, (row + 0.5) * tile_size
        pixels = [(cx + x * scale, cy - y * scale) for x, y, _ in coords]
        for face in sorted(triangles, key=lambda ids: sum(coords[j][2] for j in ids)):
            a, b, c = (offsets[j] for j in face)
            n = (b - a).cross(c - a)
            if n.length == 0:
                continue
            shade = int(155 + 75 * abs(n.normalized().dot(eye)))
            draw.polygon([pixels[j] for j in face], fill=(shade - 35, shade - 15, shade))
        label = f"View {i + 1}: ({', '.join(f'{x:+.3g}' for x in direction)})"
        draw.text((col * tile_size + 8, row * tile_size + 6), label, fill="black")
        views.append({"label": label, "row": row, "column": col, "direction": list(direction)})
    with destination.open("xb") as stream:
        result.save(stream, format="PNG")
    _write_json(destination.with_suffix(".render.json"), {
        "renderer": "draft_orthographic", "image": destination.name, "tile_size_px": tile_size, "views": views,
        "center_mm": list(center), "scale_px_per_mm": scale, "seconds": perf_counter() - start,
    })


def _nonfinite_json_value(_constant):
    raise ValueError("Non-finite JSON number")


def _build(reply: Reply, directory: Path, *, retain_part: bool = False, hand_plan: bool = False) -> Candidate:
    directory.mkdir(mode=0o700)
    stage_seconds = {}
    normalized_files = {}

    def finish(measurements, *, step=None, part=None):
        _write_json(directory / "status.json", {
            "call_id": reply.call_id, "finish_reason": reply.finish_reason, "measurements": measurements,
            "step": step.name if step is not None else None, "stage_seconds": stage_seconds, **normalized_files,
        })
        return Candidate(step, measurements, part if retain_part else None, directory, reply.call_id, stage_seconds)

    if reply.failure == "provider":
        return finish({"failure": "provider", "detail": reply.failure_detail})
    if reply.finish_reason != "stop":
        return finish({"failure": "termination", "finish_reason": reply.finish_reason})
    start = perf_counter()
    try:
        value = json.loads(reply.content, parse_constant=_nonfinite_json_value)
    except ValueError as error:
        stage_seconds["parse"] = perf_counter() - start
        detail = {"line": error.lineno, "column": error.colno} if isinstance(error, json.JSONDecodeError) else None
        return finish({"failure": "parse", "detail": detail})
    stage_seconds["parse"] = perf_counter() - start
    start = perf_counter()
    try:
        if hand_plan and isinstance(value, dict) and "operations" in value:
            proposal = Proposal(recipe=None, plan=Plan.model_validate(value), clarification="")
        else:
            proposal = Proposal.model_validate(value)
    except ValidationError as error:
        stage_seconds["schema"] = perf_counter() - start
        codes = sorted({e["type"] for e in error.errors(include_input=False, include_context=False, include_url=False)})
        return finish({"failure": "schema", "detail": codes})
    stage_seconds["schema"] = perf_counter() - start
    normalized = proposal.model_dump(mode="json")
    normalized_files["proposal"] = "proposal.json"
    _write_json(directory / normalized_files["proposal"], normalized)
    if proposal.plan is not None:
        normalized_files["plan"] = "plan.json"
        _write_json(directory / normalized_files["plan"], normalized["plan"])
    if proposal.plan is None or proposal.plan.fixture is not None:
        return finish({"failure": "clarification" if proposal.clarification else "not_a_plain_part"})
    start = perf_counter()
    try:
        part = solid(proposal.plan.operations)
        dimensions = [round(n, 3) for n in part.bounding_box().size]
    except _MEMORY_ERRORS:
        raise
    except _KERNEL_ERRORS as error:
        stage_seconds["kernel"] = perf_counter() - start
        return finish({"failure": "kernel", "detail": type(error).__name__})
    stage_seconds["kernel"] = perf_counter() - start
    step = directory / "model.step"
    part.label = proposal.plan.name
    start = perf_counter()
    try:
        exported = export_step(part, step) and step.stat().st_size > 0
    except _MEMORY_ERRORS:
        raise
    except (*_KERNEL_ERRORS, OSError) as error:
        stage_seconds["export"] = perf_counter() - start
        return finish({"failure": "export", "detail": type(error).__name__})
    stage_seconds["export"] = perf_counter() - start
    if not exported:
        return finish({"failure": "export", "detail": "no_step"})
    return finish({"bounding_box_mm": dimensions}, step=step, part=part)


def build(reply: Reply, directory: Path, *, retain_part: bool = False) -> Candidate:
    return _build(reply, directory, retain_part=retain_part)


@dataclass(frozen=True)
class _Run:
    id: str
    artifacts: Path | None

    @classmethod
    def create(cls, artifacts: Path | None):
        if artifacts is not None:
            artifacts = artifacts.absolute()
            artifacts.mkdir(mode=0o700, parents=True)
        return cls(uuid4().hex, artifacts)

    @contextmanager
    def workspace(self, case: Case):
        def make_case_dir(run_dir: Path):
            task_dir = run_dir / case.task
            task_dir.mkdir(mode=0o700, exist_ok=True)
            case_dir = task_dir / case.directory.name
            case_dir.mkdir(mode=0o700)
            return case_dir

        if self.artifacts is None:
            with TemporaryDirectory(prefix="open3d-benchcad-") as temp:
                yield make_case_dir(Path(temp))
        else:
            yield make_case_dir(self.artifacts)


def _save_reply(directory: Path, key: str, label: str, reply: Reply, images: list[dict]) -> None:
    metadata = {
        "call_id": reply.call_id, "label": label, **reply.request,
        "image_data_url_sha256": [_text_sha256(image["image_url"]["url"]) for image in images],
    }
    _write_json(directory / "request.json", metadata)
    _write_json(directory / "reply.json", {
        "call_id": reply.call_id, "finish_reason": reply.finish_reason, "http_status": reply.http_status,
        "failure": reply.failure, "failure_detail": reply.failure_detail, "seconds": reply.seconds,
        "provider": reply.provider, "model": reply.reported_model, "usage": reply.usage, "cost_usd": reply.cost_usd,
    })
    content = reply.raw_content if reply.raw_content is not None else reply.content
    with (directory / "raw.txt").open("x", encoding="utf-8", errors="backslashreplace") as stream:
        stream.write(content.replace(key, "[redacted]") if key and key in content else content)


def _unit_interval(value: object) -> TypeGuard[int | float]:
    return _is_number(value) and 0 <= value <= 1


def _grade(bench: BenchCAD, case: Case, candidate: Candidate, *, shape_only: bool) -> dict:
    if candidate.step is None:
        return {"score": None if candidate.measurements.get("failure") == "provider" else 0.0}
    try:
        metrics = (bench.score(case, candidate.step, shape_only=True) if shape_only
                   else bench.score(case, candidate.step))
    except subprocess.TimeoutExpired:
        return {"score": None, "scorer_failure": "timeout"}
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
        return {"score": None, "scorer_failure": "unavailable"}
    if not isinstance(metrics, dict):
        return {"score": None, "scorer_failure": "invalid_result"}
    if metrics.get("error"):
        return {"score": None, "scorer_failure": "verifier_reported_error"}
    if metrics.get("scorer_failure"):
        return {"score": None, "scorer_failure": metrics["scorer_failure"]}
    score, topology = metrics.get("score"), metrics.get("topology")
    if not _unit_interval(score):
        return {"score": None, "scorer_failure": "invalid_result"}
    if not metrics.get("submission_failure") and metrics.get("coverage", 1.0) == 1.0 and _unit_interval(topology):
        overlap = metrics.get("iou_term")
        if not _unit_interval(overlap):
            overlap = (score - 0.2 * topology) / 0.8
        if -1e-12 <= overlap <= 1 + 1e-12:
            metrics = {**metrics, "corrected_overlap": max(0.0, min(1.0, overlap))}
    return metrics


def _finish_case(case, bench, run, root, settings, variants, calls, builds, stages, *, shape_only=False):
    def relative(path):
        return path.relative_to(root).as_posix() if path is not None else None

    trace = [{"label": label, "call_id": reply.call_id, "finish_reason": reply.finish_reason,
              "failure": reply.failure, "model_seconds": reply.seconds} for label, reply in calls.items()]
    frozen = []
    for name, result, replies, latency, details in variants:
        frozen.append({
            "trial": name, "selected_build": relative(result.directory), "selected_step": relative(result.step),
            "selected_call_id": result.call_id, "call_ids": [reply.call_id for reply in replies],
            "details": details, "stage_seconds": {**stages, "selected_build": result.stage_seconds},
            "latency_seconds": round(latency, 3),
        })
    # No scoring call or reference lookup is allowed above this freeze boundary.
    _write_json(root / "freeze.json", {
        "run_id": run.id, "task": case.task, "case": case.directory.name, "settings": settings, "calls": trace,
        "builds": [{"build": relative(result.directory), "step": relative(result.step), "call_id": result.call_id,
                    "failure": result.measurements.get("failure"), "stage_seconds": result.stage_seconds}
                   for result in builds],
        "renders": sorted(path.name for path in root.glob("*.render.json")), "trials": frozen,
    })
    artifact_case = f"{case.task}/{case.directory.name}" if run.artifacts is not None else None
    rows = []
    scored = {}
    for (_, candidate, replies, _, _), lineage in zip(variants, frozen, strict=True):
        reused = candidate.step is not None and candidate.step in scored
        start = perf_counter()
        if reused:
            metrics = scored[candidate.step]
        else:
            metrics = _grade(bench, case, candidate, shape_only=shape_only)
            if candidate.step is not None:
                scored[candidate.step] = metrics
        score_seconds = perf_counter() - start if candidate.step is not None and not reused else 0.0
        costs = [reply.cost_usd for reply in replies]
        row = {"task": case.task, "case": case.directory.name, "run_id": run.id, **settings, **lineage,
               "artifact_case": artifact_case, "valid_step": candidate.step is not None and not metrics.get("submission_failure"),
               **candidate.measurements, **metrics, "scorer_reused": reused, "calls": len(replies),
               "model_seconds": round(sum(reply.seconds for reply in replies), 3),
               "usage": [reply.usage for reply in replies], "finish_reasons": [reply.finish_reason for reply in replies],
               "providers": [reply.provider for reply in replies],
               "cost_usd": None if None in costs else sum(costs),
               "stage_seconds": {**lineage["stage_seconds"], "scorer": score_seconds}}
        rows.append(row)
    return rows


def run_case(case: Case, bench: BenchCAD, client: httpx.Client, key: str, model: str, one_shot: bool, *,
             artifacts: Path | _Run | None = None, experiment: bool = False,
             max_tokens: int = DEFAULT_MAX_TOKENS, provider: str | None = None, effort: str | None = None) -> list[dict]:
    run = artifacts if isinstance(artifacts, _Run) else _Run.create(artifacts)
    with run.workspace(case) as root:
        start = perf_counter()
        staged = root / "input"
        staged.mkdir(mode=0o700)
        paths = bench.stage(case, staged)
        images = [image_part(path) for path in paths]
        if run.artifacts is not None:
            _write_json(root / "inputs.json", {"images": [
                {"name": path.name, "sha256": _file_sha256(path)} for path in paths
            ]})
            (root / "calls").mkdir(mode=0o700)
        stages = {"stage_input": perf_counter() - start}
        calls, builds = {}, []
        cap = 1 if one_shot else _MAX_EXPERIMENT_CALLS if experiment else 3
        settings = {"model": model, "max_tokens": max_tokens, "provider": provider, "effort": effort,
                    "mode": "experiment" if experiment else "one-shot" if one_shot else "legacy",
                    "max_calls_per_case": cap}

        def call(label, evidence, instruction, *, schema=SCHEMA, system=SYSTEM, name="cad_proposal"):
            if label in calls or len(calls) >= cap:
                raise RuntimeError("Duplicate call label or per-case model call limit exceeded")
            directory = root / "calls" / label if run.artifacts is not None else None
            if directory is not None:
                directory.mkdir(mode=0o700)
            reply = ask(client, key, model, evidence, instruction, max_tokens=max_tokens, provider=provider,
                        effort=effort, schema=schema, system=system, name=name)
            reply.call_id = f"{run.id}/{case.task}/{case.directory.name}/{label}"
            calls[label] = reply
            if directory is not None:
                _save_reply(directory, key, label, reply, evidence)
            return reply

        def build_candidate(reply, directory, *, retain_part=False):
            result = build(reply, directory, retain_part=retain_part)
            builds.append(result)
            return result

        start = perf_counter()
        first = call("one-shot", images, case.instruction)
        candidate = build_candidate(first, root / "one-shot",
                                    retain_part=experiment or (not one_shot and case.task == "T3"))
        first_seconds = perf_counter() - start
        variants = [("one-shot", candidate, [first], first_seconds, {})]
        if experiment:
            from benchmarks.workflows import extra_trials

            # Workflow gets an input-only case descriptor and the tool closures, never the scorer or reference path.
            workflow_case = Case(root, case.task, case.instruction)
            variants.extend(extra_trials(workflow_case, root, images, first, candidate, first_seconds,
                                         call, build_candidate, render_views))
        elif not one_shot:
            review = f"{case.instruction}\n{REVIEW}\nFirst response:\n{first.content or '(no complete response)'}"
            start = perf_counter()
            second = call("second-look", images, review)
            revised = build_candidate(second, root / "second-look")
            variants.append(("second-look", revised, [first, second], first_seconds + perf_counter() - start, {}))
            start = perf_counter()
            feedback = f"{review}\nKernel feedback on the first response:\n{json.dumps(candidate.measurements)}"
            evidence, details = images, {}
            if candidate.part is not None:
                draft = root / "draft.png"
                render_start = perf_counter()
                render_views(candidate.part, draft)
                details = {"render_seconds": perf_counter() - render_start, "render": draft.name,
                           "camera_directions": NOMINAL_DIRECTIONS}
                evidence = [*images, image_part(draft)]
                feedback += "\nThe last image is a render of your draft in nominal camera directions."
            repaired = call("cad-feedback", evidence, feedback)
            revised = build_candidate(repaired, root / "cad-feedback")
            variants.append(("cad-feedback", revised, [first, repaired], first_seconds + perf_counter() - start, details))
        return _finish_case(case, bench, run, root, settings, variants, calls, builds, stages)


def _run_hand_plan(case: Case, bench: BenchCAD, run: _Run, plan: Path, *, shape_only: bool) -> list[dict]:
    with run.workspace(case) as root:
        start = perf_counter()
        content = plan.read_text(encoding="utf-8")
        if run.artifacts is not None:
            with (root / "hand-plan.txt").open("x", encoding="utf-8") as stream:
                stream.write(content)
        stages = {"read_hand_plan": perf_counter() - start}
        candidate = _build(Reply(content, {}, 0.0), root / "hand-plan", hand_plan=True)
        variants = [("hand-plan", candidate, [], perf_counter() - start, {"source_sha256": _text_sha256(content)})]
        settings = {"model": None, "max_tokens": None, "provider": None, "effort": None,
                    "mode": "hand-plan", "max_calls_per_case": 0}
        return _finish_case(case, bench, run, root, settings, variants, {}, [candidate], stages, shape_only=shape_only)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--benchcad", required=True, type=lambda s: Path(s).resolve(), help="BenchCAD v2.1 Git checkout")
    parser.add_argument("--scorer-python", required=True, type=lambda s: Path(s).absolute(),
                        help="Python from the separate BenchCAD scoring environment")
    parser.add_argument("--model", default=DEFAULT_MODEL, help="OpenRouter model ID (default: %(default)s)")
    parser.add_argument("--max-tokens", default=DEFAULT_MAX_TOKENS, type=int, help="Completion budget including reasoning")
    parser.add_argument("--provider", help="Allow only this OpenRouter provider slug, with fallback disabled")
    parser.add_argument("--effort", choices=("none", "minimal", "low", "medium", "high", "xhigh", "max"),
                        help="Set an explicit reasoning effort instead of using the model default")
    parser.add_argument("--artifacts", type=Path, help="Create a new private local run directory; scores stay on stdout")
    parser.add_argument("--t3-shape-only", action="store_true", help="Offline T3 diagnostic over 24 proper rotations")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--one-shot", action="store_true", help="Run only the one-shot baseline")
    modes.add_argument("--experiment", action="store_true", help="Run controlled arms using the shared one-shot draft")
    modes.add_argument("--verify-reference", action="store_true", help="Score dev references without calling a model")
    modes.add_argument("--hand-plan", type=Path, help="Build and score a single local JSON plan/proposal without calling a model")
    parser.add_argument("cases", nargs="+", type=Path, help="Explicit T1/T3 case directories")
    args = parser.parse_args()
    if args.max_tokens <= 0:
        parser.error("--max-tokens must be positive")
    if args.hand_plan is not None and len(args.cases) != 1:
        parser.error("--hand-plan requires exactly one case")
    if args.verify_reference and args.artifacts is not None:
        parser.error("--artifacts saves generated candidates, not reference verification")
    if args.t3_shape_only and not (args.verify_reference or args.hand_plan is not None):
        parser.error("--t3-shape-only requires --hand-plan or --verify-reference")
    key = os.getenv("OPENROUTER_API_KEY", "").strip()
    if not key and not (args.verify_reference or args.hand_plan is not None):
        parser.error("set OPENROUTER_API_KEY for live trials (or use --verify-reference or --hand-plan)")
    try:
        cases = [Case.load(directory) for directory in args.cases]
        if len({(case.task, case.directory.name) for case in cases}) != len(cases):
            parser.error("case names must be unique within each task in a run")
        if args.t3_shape_only and any(case.task != "T3" for case in cases):
            parser.error("--t3-shape-only requires T3 cases")
        rev = subprocess.check_output(["git", "rev-parse", "HEAD", "refs/tags/v2.1^{commit}"],
                                      cwd=args.benchcad, text=True, stderr=subprocess.DEVNULL).splitlines()
        if rev[0] != rev[1]:
            parser.error("BenchCAD checkout must be at tag v2.1")
        bench = BenchCAD(args.benchcad, args.scorer_python)

        def emit(rows):
            for row in rows:
                print(json.dumps({"benchcad_commit": rev[0], **row}, allow_nan=False), flush=True)

        if args.verify_reference:
            for case in cases:
                with TemporaryDirectory(prefix="open3d-benchcad-") as temp:
                    if not all(path.is_file() and not path.is_symlink() for path in bench.stage(case, Path(temp))):
                        raise ValueError(f"{case.directory}: missing staged input")
                reference = Candidate(case.directory / "gt/gt.step", {})
                metrics = _grade(bench, case, reference, shape_only=args.t3_shape_only)
                if metrics.get("scorer_failure") or metrics.get("submission_failure"):
                    raise ValueError(f"{case.directory}: unable to verify reference score")
                oracle = json.loads((case.directory / "expected.json").read_text())
                if abs(metrics["score"] - oracle["oracle"]["score"]) > oracle["tolerance"]:
                    raise ValueError(f"{case.directory}: reference score disagrees with expected.json")
                emit([{"task": case.task, "case": case.directory.name, "trial": "reference", **metrics}])
        else:
            run = _Run.create(args.artifacts)
            if args.hand_plan is not None:
                emit(_run_hand_plan(cases[0], bench, run, args.hand_plan, shape_only=args.t3_shape_only))
            else:
                with httpx.Client(timeout=60) as client:
                    for case in cases:
                        emit(run_case(case, bench, client, key, args.model, args.one_shot, artifacts=run,
                                      experiment=args.experiment, max_tokens=args.max_tokens, provider=args.provider,
                                      effort=args.effort))
    except subprocess.SubprocessError as error:
        sys.exit(f"Benchmark failed: external command {type(error).__name__}")
    except (ValueError, RuntimeError, OSError) as error:
        sys.exit(f"Benchmark failed: {error}")


if __name__ == "__main__":
    main()
