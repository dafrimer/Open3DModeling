"""Replay the retained BenchCAD dev checkpoint decisions before joining any scores."""

from __future__ import annotations

import argparse
from hashlib import file_digest, sha256
from itertools import permutations
import json
from math import isfinite
from pathlib import Path
from typing import cast

from build123d import Solid, Vector, import_step
from nanocct.Standard import Standard_Failure, Standard_OutOfMemory
import numpy as np
from numpy.typing import NDArray
from PIL import Image, ImageDraw
from scipy.ndimage import label

from benchmarks.benchcad import NOMINAL_DIRECTIONS


_FIRST = "one-shot"
# T1's direct feedback arm was called drawing-check in the retained experiment.
_CASES = (("T1", "case1", "drawing-check"), ("T3", "case1", "cad-feedback"), ("T3", "case2", "cad-feedback"))
_EXTENTS_MM = (40.5, 39.0)
_MIN_EXTENT_GAIN_MM = 0.5
_EXTENT_NOISE_MM = 0.05
_MIN_MEAN_IOU_GAIN = 0.03
_MAX_VIEW_IOU_LOSS = 0.02
_BACKGROUND_DISTANCE = 30
_MIN_FOREGROUND_FRACTION = 0.01
_NORMALIZED_TILE = 320
_NORMALIZED_SPAN = 256
_RENDER_TILE = 384
_RENDER_RADIUS = 168
_TESSELLATION_DIAGONAL_FRACTION = 0.001
_QUADRANTS = ("upper_left", "upper_right", "lower_left", "lower_right")
_KERNEL_ERRORS = (OSError, ValueError, RuntimeError, Standard_Failure)


def _methodology() -> dict:
    return {
        "default": "Keep one-shot unless both frozen builds are valid single-solid STEPs and the public evidence clears the guard.",
        "T1": {
            "source": "Two independently visible overall dimensions transcribed from the public T1 case1 drawing.",
            "overall_dimensions_mm": _EXTENTS_MM,
            "extent_assignment": "Independently for each build, minimize the sum of absolute dimension errors over ordered pairs of distinct frozen bounding-box axes; break ties in XYZ order.",
            "minimum_total_error_improvement_mm": _MIN_EXTENT_GAIN_MM,
            "maximum_per_dimension_regression_mm": _EXTENT_NOISE_MM,
        },
        "T3": {
            "source": "Public input/views.png, split on the grid midlines in reading order.",
            "quadrant_order": _QUADRANTS,
            "nominal_directions": NOMINAL_DIRECTIONS,
            "projection": "Orthographic projected triangle union, world +Z up, one render scale across all four views of each candidate; no camera fitting.",
            "render_tile_px": _RENDER_TILE,
            "render_radius_px": _RENDER_RADIUS,
            "tessellation_tolerance_fraction_of_bbox_diagonal": _TESSELLATION_DIAGONAL_FRACTION,
            "foreground": "Composite on white, estimate background from each tile's border median RGB, then keep the largest 8-connected foreground component; isolated labels are not silhouette evidence.",
            "foreground_min_rgb_channel_distance": _BACKGROUND_DISTANCE,
            "foreground_min_tile_fraction": _MIN_FOREGROUND_FRACTION,
            "alignment": "Center each bounding box in its tile; use one isotropic scale per sheet so its largest foreground span across all four tiles is the same. No per-view resizing fit, rotation, reflection, or view permutation.",
            "normalized_tile_px": _NORMALIZED_TILE,
            "normalized_max_span_px": _NORMALIZED_SPAN,
            "metric": "Binary intersection over union in each matched quadrant; arithmetic mean across all four quadrants.",
            "minimum_mean_iou_improvement": _MIN_MEAN_IOU_GAIN,
            "maximum_per_view_iou_regression": _MAX_VIEW_IOU_LOSS,
        },
    }


def _input_path(root: Path, relative: Path) -> Path:
    # The caller supplies only fixed paths. Even an in-root symlink could alias a reference file.
    path = root
    for component in relative.parts:
        path /= component
        if path.is_symlink():
            raise ValueError("Symlink in checkpoint input path")
    if not path.is_file():
        raise FileNotFoundError(path)
    return path


def _json_input(root: Path, relative: Path) -> tuple[dict, str]:
    data = _input_path(root, relative).read_bytes()
    value = json.loads(data)
    if not isinstance(value, dict):
        raise ValueError("Expected a JSON object")
    return value, sha256(data).hexdigest()


def _frozen_entry(entries: object, key: str, label: str) -> dict:
    if isinstance(entries, list):
        matches = [entry for entry in entries if isinstance(entry, dict) and entry.get(key) == label]
        if len(matches) == 1:
            return matches[0]
    return {}


def _candidate(root: Path, case_dir: Path, freeze: dict, trial: str) -> tuple[dict, Solid | None]:
    build_dir = case_dir / trial
    state = {"trial": trial, "build": build_dir.as_posix(), "step": None, "valid_step": False,
             "call_id": None, "reason": "not_in_freeze"}
    build = _frozen_entry(freeze.get("builds"), "build", trial)
    variant = _frozen_entry(freeze.get("trials"), "trial", trial)
    if not build or not variant:
        return state, None
    call_id = build.get("call_id")
    expected = f"{trial}/model.step"
    state["reason"] = "freeze_build_mismatch"
    if (not isinstance(call_id, str) or not call_id or variant.get("selected_call_id") != call_id
            or variant.get("selected_build") != trial or build.get("step") != variant.get("selected_step")):
        return state, None
    state["call_id"] = call_id
    if build.get("step") is None:
        state["reason"] = "no_frozen_step"
        state["build_failure"] = build.get("failure")
        return state, None
    if build.get("step") != expected or build.get("failure") is not None:
        return state, None

    status_path = build_dir / "status.json"
    state["reason"] = "missing_or_invalid_status"
    try:
        status, status_digest = _json_input(root, status_path)
    except (OSError, ValueError):
        return state, None
    if status.get("call_id") != call_id or status.get("finish_reason") != "stop" or status.get("step") != "model.step":
        state["reason"] = "status_build_mismatch"
        return state, None
    state.update(status=status_path.as_posix(), status_sha256=status_digest)

    step = build_dir / "model.step"
    state["reason"] = "missing_or_invalid_step"
    try:
        path = _input_path(root, step)
        with path.open("rb") as stream:
            if stream.read(len(b"ISO-10303-21;")) != b"ISO-10303-21;":
                return state, None
            stream.seek(0)
            digest = file_digest(stream, "sha256").hexdigest()
        solids = import_step(path).solids()
        if len(solids) != 1 or not solids[0].is_valid:
            return state, None
        shape = solids[0]
        volume = shape.volume
        if not isfinite(volume) or volume <= 0:
            return state, None
    except Standard_OutOfMemory:
        raise
    except _KERNEL_ERRORS:
        return state, None

    measurements = status.get("measurements")
    if isinstance(measurements, dict):
        bbox = measurements.get("bounding_box_mm")
        if (isinstance(bbox, list) and len(bbox) == 3
                and all(type(n) in (float, int) and 0 < n < float("inf") for n in bbox)):
            state["bounding_box_mm"] = bbox
    state.update(step=step.as_posix(), step_sha256=digest, valid_step=True, reason="valid_frozen_step")
    return state, shape


def _extent_fit(state: dict) -> dict | None:
    bbox = state.get("bounding_box_mm")
    if bbox is None:
        return None

    def errors(axes):
        return [abs(bbox[axis] - target) for axis, target in zip(axes, _EXTENTS_MM, strict=True)]

    axes = min(permutations(range(3), 2), key=lambda pair: round(sum(errors(pair)), 9))
    deviations = errors(axes)
    return {"dimensions": [{"drawing_mm": target, "axis": "XYZ"[axis], "extent_mm": bbox[axis],
                             "absolute_error_mm": deviation}
                            for target, axis, deviation in zip(_EXTENTS_MM, axes, deviations, strict=True)],
            "total_absolute_error_mm": sum(deviations)}


def _t1_evidence(first: dict, repair: dict) -> tuple[dict, str]:
    a, b = _extent_fit(first), _extent_fit(repair)
    first["extent_fit"], repair["extent_fit"] = a, b
    if a is None or b is None:
        return {}, "missing_frozen_extents"
    gains = [round(x["absolute_error_mm"] - y["absolute_error_mm"], 9)
             for x, y in zip(a["dimensions"], b["dimensions"], strict=True)]
    total_gain = round(sum(gains), 9)
    evidence = {"per_dimension_error_reduction_mm": gains, "total_error_reduction_mm": total_gain}
    if min(gains) < -_EXTENT_NOISE_MM:
        return evidence, "extent_regression"
    if total_gain < _MIN_EXTENT_GAIN_MM:
        return evidence, "insufficient_extent_improvement"
    return evidence, "extent_guard_passed"


def _source_tiles(image: Image.Image) -> list[Image.Image]:
    if image.mode != "RGB" or "transparency" in image.info:
        rgba = image.convert("RGBA")
        image = Image.alpha_composite(Image.new("RGBA", rgba.size, "white"), rgba).convert("RGB")
    arr = np.asarray(image)
    height, width = arr.shape[:2]
    tiles = []
    for rows in (slice(0, height // 2), slice(height // 2, height)):
        for cols in (slice(0, width // 2), slice(width // 2, width)):
            tile = arr[rows, cols]
            if min(tile.shape[:2]) < 2:
                raise ValueError("No four-view grid")
            border = np.concatenate((tile[0], tile[-1], tile[1:-1, 0], tile[1:-1, -1]))
            background = np.rint(np.median(border, axis=0)).astype(np.int16)
            foreground = np.abs(tile.astype(np.int16) - background).max(axis=-1) >= _BACKGROUND_DISTANCE
            components, count = cast(tuple[NDArray[np.int32], int], label(foreground, structure=np.ones((3, 3), dtype=bool)))
            if not count:
                raise ValueError("Empty public view")
            sizes = np.bincount(components.ravel())
            sizes[0] = 0
            largest = sizes.argmax()
            if sizes[largest] < foreground.size * _MIN_FOREGROUND_FRACTION:
                raise ValueError("Public view has no reliable foreground")
            tiles.append(Image.fromarray((components == largest).astype(np.uint8) * 255))
    return tiles


def _render_tiles(shape: Solid) -> list[Image.Image]:
    # Match benchcad.render_views's orthographic basis, but draw the opaque union, not shading or labels.
    bbox = shape.bounding_box()
    center = bbox.center()
    vertices, triangles = shape.tessellate(bbox.size.length * _TESSELLATION_DIAGONAL_FRACTION)
    if not triangles:
        raise ValueError("Empty render mesh")
    offsets = [vertex - center for vertex in vertices]
    radius = max(vertex.length for vertex in offsets)
    if not isfinite(radius) or radius <= 0:
        raise ValueError("Invalid render radius")
    scale = _RENDER_RADIUS / radius
    middle = (_RENDER_TILE - 1) / 2
    tiles = []
    world_up = Vector(0, 0, 1)
    for direction in NOMINAL_DIRECTIONS:
        eye = Vector(direction).normalized()
        right = world_up.cross(eye).normalized()
        up = eye.cross(right)
        pixels = [(round(middle + v.dot(right) * scale), round(middle - v.dot(up) * scale)) for v in offsets]
        tile = Image.new("L", (_RENDER_TILE, _RENDER_TILE))
        draw = ImageDraw.Draw(tile)
        for face in triangles:
            draw.polygon([pixels[j] for j in face], fill=255)
        tiles.append(tile)
    return tiles


def _normalize_tiles(tiles: list[Image.Image]) -> list[Image.Image]:
    cropped = []
    for tile in tiles:
        bounds = tile.getbbox()
        if bounds is None:
            raise ValueError("Empty silhouette")
        cropped.append(tile.crop(bounds))
    scale = _NORMALIZED_SPAN / max(max(tile.size) for tile in cropped)
    normalized = []
    for tile in cropped:
        width, height = (max(1, round(n * scale)) for n in tile.size)
        fitted = tile.resize((width, height), Image.Resampling.LANCZOS).point(lambda n: 255 if n >= 128 else 0)
        if fitted.getbbox() is None:
            raise ValueError("Empty normalized silhouette")
        canvas = Image.new("L", (_NORMALIZED_TILE, _NORMALIZED_TILE))
        canvas.paste(fitted, ((_NORMALIZED_TILE - width) // 2, (_NORMALIZED_TILE - height) // 2))
        normalized.append(canvas)
    return normalized


def _save_sheet(tiles: list[Image.Image], output: Path, relative: Path) -> str:
    width = max(tile.width for tile in tiles)
    height = max(tile.height for tile in tiles)
    sheet = Image.new("L", (2 * width, 2 * height))
    for i, tile in enumerate(tiles):
        row, col = divmod(i, 2)
        sheet.paste(tile, (col * width, row * height))
    with (output / relative).open("xb") as stream:
        sheet.save(stream, format="PNG")
    return relative.as_posix()


def _silhouette_metrics(source: list[Image.Image], candidate: list[Image.Image]) -> dict:
    views = []
    for quadrant, expected, actual in zip(_QUADRANTS, source, candidate, strict=True):
        a, b = np.asarray(expected) != 0, np.asarray(actual) != 0
        overlap = int(np.count_nonzero(a & b))
        union = int(np.count_nonzero(a | b))
        views.append({"quadrant": quadrant, "intersection_px": overlap, "union_px": union, "iou": overlap / union})
    return {"views": views, "mean_iou": sum(view["iou"] for view in views) / len(views)}


def _t3_evidence(root: Path, output: Path, case: str, candidates: tuple[tuple[dict, Solid | None], ...]) -> tuple[dict, str]:
    destination = Path("T3") / case
    (output / destination).mkdir(mode=0o700, parents=True)
    source_path = Path("benchcad/examples/task3/cases") / case / "input/views.png"
    source = {"image": source_path.as_posix()}
    source_normalized = None
    try:
        with _input_path(root, source_path).open("rb") as stream:
            source["sha256"] = file_digest(stream, "sha256").hexdigest()
            stream.seek(0)
            with Image.open(stream) as image:
                tiles = _source_tiles(image)
        source_normalized = _normalize_tiles(tiles)
    except (OSError, ValueError, Image.DecompressionBombError):
        source["reason"] = "missing_or_invalid_public_views"
    else:
        source["foreground_mask"] = _save_sheet(tiles, output, destination / "source-mask.png")
        source["normalized_mask"] = _save_sheet(source_normalized, output, destination / "source-normalized.png")
    evidence = {"source": source}
    for state, shape in candidates:
        state["silhouette"] = None
        if shape is None:
            continue
        try:
            tiles = _render_tiles(shape)
            normalized = _normalize_tiles(tiles)
        except Standard_OutOfMemory:
            raise
        except _KERNEL_ERRORS:
            state["silhouette_reason"] = "invalid_render"
            continue
        trial = state["trial"]
        state["render"] = _save_sheet(tiles, output, destination / f"{trial}.png")
        state["normalized_mask"] = _save_sheet(normalized, output, destination / f"{trial}-normalized.png")
        if source_normalized is not None:
            state["silhouette"] = _silhouette_metrics(source_normalized, normalized)
        else:
            state["silhouette_reason"] = "no_public_views"

    a, b = (state["silhouette"] for state, _ in candidates)
    if a is None or b is None:
        return evidence, "missing_silhouette_evidence"
    gains = [round(y["iou"] - x["iou"], 12) for x, y in zip(a["views"], b["views"], strict=True)]
    mean_gain = round(b["mean_iou"] - a["mean_iou"], 12)
    evidence.update(per_view_iou_improvement=dict(zip(_QUADRANTS, gains, strict=True)), mean_iou_improvement=mean_gain)
    if min(gains) < -_MAX_VIEW_IOU_LOSS:
        return evidence, "silhouette_view_regression"
    if mean_gain < _MIN_MEAN_IOU_GAIN:
        return evidence, "insufficient_silhouette_improvement"
    return evidence, "silhouette_guard_passed"


def _case(root: Path, output: Path, task: str, case: str, repair_trial: str) -> dict:
    case_dir = Path(f"experiment-{task.lower()}") / task / case
    freeze_path = case_dir / "freeze.json"
    retained = {"path": freeze_path.as_posix()}
    try:
        freeze, digest = _json_input(root, freeze_path)
        if freeze.get("task") != task or freeze.get("case") != case:
            raise ValueError("Wrong case in freeze")
        retained["sha256"] = digest
    except (OSError, ValueError):
        retained["reason"] = "missing_or_invalid_freeze"
        freeze = {}
    candidates = tuple(_candidate(root, case_dir, freeze, trial) for trial in (_FIRST, repair_trial))
    (first, _), (repair, _) = candidates
    if task == "T1":
        evidence, reason = _t1_evidence(first, repair)
    else:
        evidence, reason = _t3_evidence(root, output, case, candidates)
    selected = first
    if not first["valid_step"] or not repair["valid_step"]:
        reason = "no_valid_first_step" if not first["valid_step"] else "no_valid_repair_step"
    elif reason in ("extent_guard_passed", "silhouette_guard_passed"):
        selected = repair
    return {"task": task, "case": case, "run_id": freeze.get("run_id"), "retained_freeze": retained,
            "first": first, "repair": repair, "selected": selected, "reason": reason, "evidence": evidence}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runroot", type=Path, metavar="RUNROOT")
    parser.add_argument("--output", type=Path, required=True, metavar="NEW_DIR")
    args = parser.parse_args()
    root = args.runroot.resolve()
    if not root.is_dir():
        parser.error("RUNROOT must be an existing directory")
    try:
        args.output.mkdir(mode=0o700, parents=True)
    except FileExistsError:
        parser.error("--output must be a new directory")
    result = {"schema_version": 1, "scores_read": False, "run_root": str(root), "methodology": _methodology(),
              "cases": [_case(root, args.output, task, case, repair) for task, case, repair in _CASES]}
    with (args.output / "freeze.json").open("x", encoding="utf-8") as stream:
        json.dump(result, stream, indent=2, allow_nan=False)
        stream.write("\n")


if __name__ == "__main__":
    main()
