"""Check one hypothesized axial void in a BenchCAD draft, not in the target."""

from __future__ import annotations

from itertools import pairwise
import json
from math import isfinite
from pathlib import Path
from typing import Annotated, Literal

from build123d import Solid, Vector
from nanocct.BRep import BRep_Tool
from nanocct.BRepClass3d import BRepClass3d_SolidClassifier
from nanocct.IntCurveSurface import IntCurveSurface_Tangent
from nanocct.IntCurvesFace import IntCurvesFace_ShapeIntersector
from nanocct.Standard import Standard_Failure, Standard_OutOfMemory
from nanocct.TopAbs import TopAbs_EDGE, TopAbs_FACE, TopAbs_IN, TopAbs_ON, TopAbs_OUT, TopAbs_VERTEX
from nanocct.gp import gp_Dir, gp_Lin, gp_Pnt
from PIL import Image, ImageDraw
from pydantic import Field, model_validator

from app.plans import Coordinate, Name, Point, StrictModel


class FeatureQuery(StrictModel):
    feature: Name = Field(description="Name of one hypothesized void in the draft.")
    views: Annotated[list[Annotated[int, Field(ge=1, le=4)]], Field(min_length=1, max_length=4)] = Field(
        description="Distinct nominal view numbers (1–4) cited as public evidence for the feature."
    )
    evidence: str = Field(min_length=1, max_length=240, description="Short citation of the visible public evidence.")
    point_mm: Point = Field(description="XYZ anchor on the proposed draft probe line, in millimeters.")
    axis: Literal["x", "y", "z"] = Field(description="Positive world axis of the probe.")
    clear_from_mm: Coordinate = Field(description="Start offset along the positive axis relative to point_mm.")
    clear_to_mm: Coordinate = Field(description="End offset along the positive axis relative to point_mm.")
    depth: Literal["visible", "unresolved"] = Field(description="Whether the proposed clear depth can be cited from public views.")

    @model_validator(mode="after")
    def validate_probe(self):
        if len(set(self.views)) != len(self.views):
            raise ValueError("Cited view numbers must be distinct.")
        if self.clear_from_mm >= self.clear_to_mm:
            raise ValueError("The start offset must be strictly less than the end offset.")
        return self


_AXES = {"x": (1, 0, 0), "y": (0, 1, 0), "z": (0, 0, 1)}
_BASE_TOLERANCE_MM = 1e-6
_TILE_SIZE = 320
# Leave room for the draft renderer's header and our marker key.
_MARKER_BOX = (8, 25, 311, 297)
_MARKERS = {"start": ("#ff68d2", 7), "end": ("#ffe45c", 5), "center": ("#ffffff", 3)}


def _measurement(tolerance):
    return {
        "tolerance_mm": tolerance,
        "boundary_hits": [],
        "occupied_intervals_mm": [],
        "uncertain_intervals_mm": [],
        "ambiguities": [],
    }


def _measure(solid, query, axis):
    shape = solid.wrapped
    tolerance = max(_BASE_TOLERANCE_MM, *(BRep_Tool.MaxTolerance_s(shape, kind)
                                         for kind in (TopAbs_FACE, TopAbs_EDGE, TopAbs_VERTEX)))
    result = _measurement(tolerance)
    lower, upper = query.clear_from_mm, query.clear_to_mm
    intersector = IntCurvesFace_ShapeIntersector()
    intersector.Load(shape, tolerance)
    intersector.Perform(gp_Lin(gp_Pnt(*query.point_mm), gp_Dir(*axis)), lower - tolerance, upper + tolerance)
    if not intersector.IsDone():
        result["ambiguities"] = ["intersection_not_computed"]
        return result

    hits = result["boundary_hits"]
    offsets = [(intersector.WParameter(i), i) for i in range(1, intersector.NbPnt() + 1)]
    if any(not isfinite(offset) for offset, _ in offsets):
        result["ambiguities"] = ["nonfinite_intersection_parameter"]
        return result
    offsets.sort()
    for offset, i in offsets:
        if not lower - tolerance <= offset <= upper + tolerance:
            continue
        tangent = intersector.Transition(i) == IntCurveSurface_Tangent
        face_edge = intersector.State(i) == TopAbs_ON
        if hits and offset - hits[-1]["to_mm"] <= tolerance:
            hit = hits[-1]
            hit["to_mm"] = offset
            hit["face_hit_count"] += 1
            hit["tangent"] |= tangent
            hit["on_face_edge"] |= face_edge
        else:
            hits.append({"from_mm": offset, "to_mm": offset, "face_hit_count": 1,
                         "tangent": tangent, "on_face_edge": face_edge})

    classifier = BRepClass3d_SolidClassifier(shape)
    x, y, z = query.point_mm
    dx, dy, dz = axis

    def classify(offset):
        classifier.Perform(gp_Pnt(x + offset * dx, y + offset * dy, z + offset * dz), tolerance)
        return classifier.State()

    ambiguities = set()
    end_states = classify(lower), classify(upper)
    if TopAbs_ON in end_states or any(
        hit["from_mm"] <= lower + tolerance or hit["to_mm"] >= upper - tolerance for hit in hits
    ):
        ambiguities.add("boundary_contact_at_endpoint")
    if any(state not in (TopAbs_IN, TopAbs_OUT, TopAbs_ON) for state in end_states):
        ambiguities.add("unclassified_endpoint")

    # Partition into open spans between contact clusters. A midpoint is also
    # required with no hits: the whole probe may be inside, outside, or on a face.
    cuts = [(lower, lower)]
    for hit in hits:
        cuts.append((min(upper, max(lower, hit["from_mm"])), min(upper, max(lower, hit["to_mm"]))))
    cuts.append((upper, upper))
    states = []
    for index, ((_, start), (end, _)) in enumerate(pairwise(cuts)):
        if end == start:
            states.append(None)
            continue
        if end - start <= 2 * tolerance:
            states.append(None)
            result["uncertain_intervals_mm"].append([start, end])
            ambiguities.add("span_below_numerical_resolution")
            continue
        state = classify((start + end) / 2)
        if state in (TopAbs_IN, TopAbs_OUT):
            # If an otherwise uncut endpoint disagrees with its span, the
            # intersections do not justify extrapolating the midpoint class.
            ends = ((index == 0, end_states[0]), (index == len(hits), end_states[1]))
            if any(is_probe_end and end_state in (TopAbs_IN, TopAbs_OUT) and end_state != state
                   for is_probe_end, end_state in ends):
                ambiguities.add("endpoint_classification_disagrees")
                state = None
        states.append(state)
        if state == TopAbs_IN:
            result["occupied_intervals_mm"].append([start, end])
        elif state != TopAbs_OUT:
            result["uncertain_intervals_mm"].append([start, end])
            ambiguities.add("span_on_boundary" if state == TopAbs_ON else "unclassified_span")

    for hit, (left, right) in zip(hits, pairwise(states)):
        if hit["tangent"] or (left in (TopAbs_IN, TopAbs_OUT) and left == right):
            ambiguities.add("grazing_or_noncrossing_contact")
    result["ambiguities"] = sorted(ambiguities)
    return result


def _inside_marker_box(point, box):
    x, y = point
    left, top, right, bottom = box
    return left <= x <= right and top <= y <= bottom


def _clip_span(start, end, box):
    """Clip to the cited tile; off-tile endpoints are not moved into view."""
    first, last = 0.0, 1.0
    dx, dy = end[0] - start[0], end[1] - start[1]
    left, top, right, bottom = box
    for coord, delta, lower, upper in ((start[0], dx, left, right), (start[1], dy, top, bottom)):
        if delta == 0:
            if not lower <= coord <= upper:
                return None
        else:
            a, b = sorted(((lower - coord) / delta, (upper - coord) / delta))
            first, last = max(first, a), min(last, b)
    if first <= last:
        return [(start[0] + t * dx, start[1] + t * dy) for t in (first, last)]
    return None


def _marker(draw, point, name, color, radius):
    x, y = point
    box = (x - radius, y - radius, x + radius, y + radius)
    if name == "start":
        draw.ellipse(box, fill=color, outline="black", width=2)
    elif name == "end":
        draw.rectangle(box, fill=color, outline="black", width=2)
    else:
        draw.polygon([(x - radius, y), (x, y - radius), (x + radius, y), (x, y + radius)],
                     fill=color, outline="black")


def _annotate(query, axis, draft_views, overlay):
    # Import lazily so the benchmark runner can import this module too.
    from benchmarks.benchcad import NOMINAL_DIRECTIONS

    frame = json.loads(draft_views.with_suffix(".render.json").read_text(encoding="utf-8"))
    if (frame["image"] != draft_views.name or frame["tile_size_px"] != _TILE_SIZE
            or tuple(tuple(view["direction"]) for view in frame["views"]) != NOMINAL_DIRECTIONS):
        raise ValueError("Expected the four-tile nominal render_views camera metadata.")
    center, scale = Vector(*frame["center_mm"]), frame["scale_px_per_mm"]
    with Image.open(draft_views) as source:
        if source.size != (2 * _TILE_SIZE, 2 * _TILE_SIZE):
            raise ValueError("Expected the four-tile nominal render_views draft image.")
        image = source.convert("RGB")
    draw = ImageDraw.Draw(image)
    origin = Vector(*query.point_mm) - center
    step = Vector(*axis)
    lower, upper = query.clear_from_mm, query.clear_to_mm
    offsets = {"start": lower, "end": upper, "center": (lower + upper) / 2}
    world_up = Vector(0, 0, 1)
    projections = []
    for view in query.views:
        eye = Vector(NOMINAL_DIRECTIONS[view - 1]).normalized()
        right = world_up.cross(eye).normalized()
        up = eye.cross(right)
        row, column = divmod(view - 1, 2)
        x0, y0 = column * _TILE_SIZE, row * _TILE_SIZE
        cx, cy = x0 + _TILE_SIZE / 2, y0 + _TILE_SIZE / 2
        left, top, right_edge, bottom = _MARKER_BOX
        box = (x0 + left, y0 + top, x0 + right_edge, y0 + bottom)
        pixels = {}
        for name, offset in offsets.items():
            point = origin + step * offset
            pixels[name] = [cx + point.dot(right) * scale, cy - point.dot(up) * scale]
        span = _clip_span(pixels["start"], pixels["end"], box)
        if span is not None:
            draw.line(span, fill="#16283d", width=5)
            draw.line(span, fill="#39ebff", width=2)
        clipped = []
        for name, (color, radius) in _MARKERS.items():
            if _inside_marker_box(pixels[name], box):
                _marker(draw, pixels[name], name, color, radius)
            else:
                clipped.append(name)
        draw.text((x0 + 8, y0 + 304), f"Nominal draft (+{query.axis.upper()})", fill="black")
        for name, xpos in (("start", 119), ("center", 169), ("end", 225)):
            color, radius = _MARKERS[name]
            _marker(draw, (x0 + xpos, y0 + 310), name, color, min(radius, 4))
            draw.text((x0 + xpos + 8, y0 + 304), name, fill="black")
        if clipped:
            draw.text((x0 + 262, y0 + 304), "clipped", fill="#993029")
        projections.append({"view": view, "image_px": pixels, "clipped_markers": clipped})
    with overlay.open("xb") as stream:
        image.save(stream, format="PNG")
    return projections, scale


def check_feature(solid: Solid, query: FeatureQuery, draft_views: Path, overlay: Path) -> dict:
    """Inspect draft material along the probe and annotate the cited nominal views."""
    axis = _AXES[query.axis]
    try:
        measurement = _measure(solid, query, axis)
    except Standard_OutOfMemory:
        raise
    except (RuntimeError, ValueError, Standard_Failure) as error:
        measurement = _measurement(None)
        measurement["ambiguities"] = [f"geometry_kernel_error:{type(error).__name__}"]

    if query.depth == "unresolved":
        measurement["ambiguities"].append("public_depth_unresolved")
        verdict, reason = "not_observable", "The citation does not resolve the hypothesized clear depth."
    elif measurement["occupied_intervals_mm"]:
        verdict, reason = "contradicted", "Draft material occupies part of the hypothesized clear span."
    elif measurement["ambiguities"]:
        verdict, reason = "not_observable", "The exact draft probe did not establish a clear span."
    else:
        verdict, reason = "consistent", "The draft probe found no material in the hypothesized clear span."

    projections, scale = _annotate(query, axis, draft_views, overlay)
    return {
        "query": query.model_dump(mode="json"),
        "scope": "Conditional on the supplied public citation; this checks only the draft, not the target or visibility.",
        "verdict": verdict,
        "reason": reason,
        "ambiguous": bool(measurement["ambiguities"]),
        "interval_coordinates": "Axial offsets from point_mm in mm; interval endpoints are not membership claims.",
        "numerical_note": "OCCT tolerance and hit coalescing scale, not a certified bound on axial error.",
        **measurement,
        "overlay": overlay.name,
        "projection": {"frame": "nominal_draft", "scale_px_per_mm": scale, "views": projections},
    }
