"""Compare two proposed visible contours in the exact nominal view #2 tiles."""

from __future__ import annotations

from itertools import combinations
from math import ceil
from pathlib import Path
from typing import Annotated

import numpy as np
from PIL import Image, ImageDraw
from pydantic import BaseModel, ConfigDict, Field
from scipy.ndimage import map_coordinates


_Unit = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]
# Native JSON arrays decode as Python lists; accept those as coordinate pairs too.
_Point = Annotated[tuple[_Unit, _Unit], Field(strict=False)]
_Outline = Annotated[list[_Point], Field(min_length=3, max_length=64)]


class FootprintQuery(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)

    feature: str = Field(min_length=1, max_length=64, description="One proposed corresponding open feature.")
    evidence: str = Field(min_length=1, max_length=240, description="Short citation of the visible public evidence.")
    target_outline: _Outline | None = Field(
        default=None,
        description="One simple polygon in the full top-right public view #2 tile, x right and y down in [0, 1]. "
        "List the boundary in order without repeating the first point. Null if absent, obscured, or uncertain.",
    )
    draft_outline: _Outline | None = Field(
        default=None,
        description="One simple polygon in the full top-right nominal draft view #2 tile, x right and y down in [0, 1]. "
        "List the boundary in order without repeating the first point. Null if absent, obscured, or uncertain.",
    )


_GATES = {
    "max_edge_view_long_edge_px": 320,
    "min_outline_span_px": 24,
    "min_outline_area_px2": 128,
    "max_sample_step_px": 1,
    "edge_search_radius_px": 3,
    "edge_profile_half_width_px": 1,
    "min_normal_contrast_luma": 12,
    "min_supported_fraction": 0.88,
    "max_unsupported_arc_fraction": 0.08,
    "max_unsupported_arc_px": 12,
    "mask_size_px": 200,
    "contradicted_max_iou": 0.78,
    "consistent_min_iou": 0.90,
}
_SIDES = ("target", "draft")
_SCOPE = (
    "Conditional on the proposed correspondence in nominal view #2. Compares edge-supported visible outline shapes "
    "after separately centering and isotropically scaling each trace, without rotating or reflecting it. "
    "Does not verify size, position, camera correspondence, opening identity, or depth."
)
_GEOMETRY_EPSILON = 1e-10  # Only for screening segment intersections in normalized coordinates.


def _cross(a, b, c):
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _area(points):
    following = np.roll(points, -1, axis=0)
    return abs(np.sum(points[:, 0] * following[:, 1] - following[:, 0] * points[:, 1])) / 2


def _intersects(a, b, c, d):
    for p, q, r, s in zip(a, b, c, d):
        if max(p, q) < min(r, s) - _GEOMETRY_EPSILON or max(r, s) < min(p, q) - _GEOMETRY_EPSILON:
            return False

    def same_side(p, q, r, s):
        x, y = _cross(p, q, r), _cross(p, q, s)
        return min(x, y) > _GEOMETRY_EPSILON or max(x, y) < -_GEOMETRY_EPSILON

    return not (same_side(a, b, c, d) or same_side(c, d, a, b))


def _simple(points):
    if len(set(points)) != len(points):
        return False
    count = len(points)
    for i, b in enumerate(points):
        a, c = points[i - 1], points[(i + 1) % count]
        # Adjacent collinear edges may share an endpoint but must not backtrack.
        if abs(_cross(a, b, c)) <= _GEOMETRY_EPSILON and sum((x - y) * (z - y) for x, y, z in zip(a, b, c)) > 0:
            return False
    return not any(
        _intersects(points[i], points[i + 1], points[j], points[(j + 1) % count])
        for i, j in combinations(range(count), 2)
        if j - i not in (1, count - 1)
    )


def _pixel_points(points, size):
    # Normalized coordinates span the first to last pixel centers of the whole tile.
    return points * (np.asarray(size) - 1)


def _view_size(size, long_edge):
    return tuple(max(1, round(n * long_edge / max(size))) for n in size)


def _longest_gap(supported):
    if not np.any(supported):
        return len(supported)
    indices = np.flatnonzero(supported)
    return int(max(np.diff(indices, append=indices[0] + len(supported)))) - 1


def _edge_support(source, outline, long_edge):
    size = _view_size(source.size, long_edge)
    points = _pixel_points(outline, size)
    span = np.ptp(points, axis=0)
    area = _area(points)
    radius = _GATES["edge_search_radius_px"]
    half_width = _GATES["edge_profile_half_width_px"]
    margin = radius + half_width
    result = {"view_size_px": list(size), "outline_span_px": span.tolist(), "outline_area_px2": float(area)}
    if min(span) < _GATES["min_outline_span_px"] or area < _GATES["min_outline_area_px2"]:
        return {**result, "edge_supported": False, "issue": "The outline is too small to resolve."}
    if np.any(points < margin) or np.any(points > np.asarray(size) - 1 - margin):
        return {**result, "edge_supported": False, "issue": "The outline is too close to the crop boundary."}

    # Work on grayscale from the original tile, without overlay marks or upsampling.
    gray = source if source.mode == "L" else source.convert("L")
    if gray.size != size:
        gray = gray.resize(size, Image.Resampling.LANCZOS)
    pixels = np.asarray(gray, dtype=np.float32)
    edges = np.roll(points, -1, axis=0) - points
    lengths = np.linalg.norm(edges, axis=1)
    ends = np.cumsum(lengths)
    sample_count = ceil(ends[-1] / _GATES["max_sample_step_px"])
    step = ends[-1] / sample_count
    distances = (np.arange(sample_count) + 0.5) * step
    edge_at = np.searchsorted(ends, distances, side="right")
    tangent = edges[edge_at] / lengths[edge_at, None]
    centers = points[edge_at] + (distances - (ends - lengths)[edge_at])[:, None] * tangent
    normals = np.column_stack((-tangent[:, 1], tangent[:, 0]))
    offsets = np.arange(-margin, margin + 1)[:, None, None] * normals + centers
    profile = map_coordinates(pixels, [offsets[:, :, 1], offsets[:, :, 0]], order=1, prefilter=False)
    # A finite grayscale difference in the normal direction, not merely a nearby
    # corner or an edge parallel to that normal. Either contrast polarity is valid.
    delta = half_width * 2
    contrast = np.max(np.abs(profile[delta:] - profile[:-delta]), axis=0)
    supported = contrast >= _GATES["min_normal_contrast_luma"]
    covered = float(np.mean(supported))
    gap_samples = _longest_gap(supported)
    gap_fraction, gap_px = gap_samples / sample_count, float(gap_samples * step)
    passes = (
        covered >= _GATES["min_supported_fraction"]
        and gap_fraction <= _GATES["max_unsupported_arc_fraction"]
        and gap_px <= _GATES["max_unsupported_arc_px"]
    )
    return {
        **result, "edge_supported": passes, "sample_count": sample_count,
        "supported_fraction": covered, "longest_unsupported_arc_fraction": gap_fraction,
        "longest_unsupported_arc_px": gap_px,
        "issue": None if passes else "Image contrast does not support enough of the whole outline.",
    }


def _shape_mask(points):
    lower, upper = points.min(axis=0), points.max(axis=0)
    size = _GATES["mask_size_px"]
    # Same scalar on both axes. Register the bounding-box center and longest span
    # separately per tile; never search over angles, reflections, or axial scaling.
    scale = (size - 3) / max(upper - lower)
    centered = (points - (lower + upper) / 2) * scale + (size - 1) / 2
    raster = Image.new("1", (size, size))
    ImageDraw.Draw(raster).polygon(list(map(tuple, np.rint(centered).astype(int))), fill=1)
    return np.asarray(raster)


def _shape_iou(images, outlines):
    a, b = (_shape_mask(_pixel_points(outline, image.size)) for image, outline in zip(images, outlines))
    return int(np.count_nonzero(a & b)) / int(np.count_nonzero(a | b))


def _annotate(images, outlines, result, overlay):
    sizes = [_view_size(image.size, min(360, max(image.size))) for image in images]
    gap, top, footer = 12, 48, 24
    panels = [max(w, 196) for w, _ in sizes]
    canvas = Image.new("RGB", (sum(panels) + 3 * gap, max(h for _, h in sizes) + top + footer), "#17202a")
    draw = ImageDraw.Draw(canvas)
    draw.text((gap, 8), "View #2 | Proposed visible outlines | " + result["verdict"].replace("_", " "), fill="white")
    x = gap
    for side, label, color, image, outline, size, panel in zip(
        _SIDES, ("Public target", "Nominal draft"), ("#64f7ff", "#ff8ae0"), images, outlines, sizes, panels,
    ):
        support = result["support"][side]
        status = "edge supported" if support["edge_supported"] else "not edge supported"
        draw.text((x, 28), f"{label}: {status}", fill=color)
        thumbnail = image if image.size == size else image.resize(size, Image.Resampling.LANCZOS)
        canvas.paste(thumbnail, (x, top))
        trace = list(map(tuple, _pixel_points(outline, size) + (x, top)))
        draw.line([*trace, trace[0]], fill="black", width=4)
        draw.line([*trace, trace[0]], fill=color, width=2)
        x += panel + gap
    draw.text((gap, canvas.height - 17), "Original tile positions shown. No depth inference.", fill="white")
    with overlay.open("xb") as stream:
        canvas.save(stream, format="PNG")


def check_footprint(query: FootprintQuery, target_view: Path, draft_view: Path, overlay: Path) -> dict:
    """Check two already-cropped view #2 tiles; never use a STEP or view metadata."""
    result = {
        "query": query.model_dump(mode="json"), "view": 2, "scope": _SCOPE,
        "verdict": "not_observable", "reason": None, "thresholds": dict(_GATES),
        "support": dict.fromkeys(_SIDES), "shape_iou": None, "overlay": None,
    }
    proposed = (query.target_outline, query.draft_outline)
    for side, outline in zip(_SIDES, proposed):
        if outline is None:
            result["reason"] = f"No usable {side} outline was proposed."
            return result
        if not _simple(outline):
            result["reason"] = f"The proposed {side} outline is not a simple polygon."
            return result

    outlines = tuple(np.asarray(outline, dtype=float) for outline in proposed)
    with Image.open(target_view) as target, Image.open(draft_view) as draft:
        images = (target, draft)
        long_edge = min(_GATES["max_edge_view_long_edge_px"], *(max(image.size) for image in images))
        for side, image, outline in zip(_SIDES, images, outlines):
            result["support"][side] = _edge_support(image, outline, long_edge)
        unsupported = [side for side in _SIDES if not result["support"][side]["edge_supported"]]
        if unsupported:
            result["reason"] = " ".join(f"{side.capitalize()}: {result['support'][side]['issue']}" for side in unsupported)
        else:
            iou = _shape_iou(images, outlines)
            result["shape_iou"] = iou
            if iou <= _GATES["contradicted_max_iou"]:
                result.update(verdict="contradicted", reason="The edge-supported outline shapes differ after centering and scaling.")
            elif iou >= _GATES["consistent_min_iou"]:
                result.update(verdict="consistent", reason="The edge-supported outline shapes agree after centering and scaling.")
            else:
                result["reason"] = "The outline overlap falls between the contradiction and consistency thresholds."

        # Do not draw clipped/under-resolved traces or two wholly unsupported proposals.
        if len(unsupported) < len(_SIDES) and all("sample_count" in support for support in result["support"].values()):
            _annotate(images, outlines, result, overlay)
            result["overlay"] = overlay.name
    return result
