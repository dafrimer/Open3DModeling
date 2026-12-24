"""Bounded profile plans for BenchCAD checkpoints, with no executable geometry input."""

from __future__ import annotations

from math import dist, isfinite, ulp
from typing import TYPE_CHECKING, Annotated, Any, Literal, Self

from build123d import Edge, Face, Solid, Wire
from nanocct.BRepBuilderAPI import BRepBuilderAPI_MakeFace
from pydantic import Field, model_validator

from app.plans import Coordinate, Name, Operation, StrictModel, primitive

if TYPE_CHECKING:
    from build123d.topology.shape_core import Shape

_POINT_TOLERANCE_MM = 1e-6
_MAX_SEGMENTS = 32

Point2D = Annotated[list[Coordinate], Field(min_length=2, max_length=2)]
Height = Annotated[float, Field(gt=0, le=300, allow_inf_nan=False)]


class Segment(StrictModel):
    to: Point2D = Field(description="Next [x, y] endpoint in mm. The final endpoint must equal start.")
    via: Point2D | None = Field(
        default=None,
        description="Optional intermediate [x, y] point on a circular arc from the previous endpoint to this one. Omit or use null for a straight line.",
    )


class Extrusion(StrictModel):
    mode: Literal["add", "cut"]
    shape: Literal["profile_extrusion"]
    start: Point2D = Field(description="First [x, y] vertex of a single closed XY loop, in mm.")
    z: Coordinate = Field(description="Z coordinate of the XY sketch in mm.")
    height: Height = Field(description="Extrusion distance in mm along +Z. Keep z + height at or below 300 mm.")
    segments: Annotated[list[Segment], Field(
        min_length=2, max_length=_MAX_SEGMENTS,
        description=f"2 to {_MAX_SEGMENTS} ordered lines or circular arcs closing one non-self-intersecting boundary. XY coordinates and the entire loop must stay within ±300 mm.",
    )]

    @model_validator(mode="after")
    def validate_profile(self) -> Self:
        if self.z + self.height > 300:
            raise ValueError("Extrusion must stay within the ±300 mm modeling bounds.")
        if self.segments[-1].to != self.start:
            raise ValueError("The final profile endpoint must equal start to close the loop.")

        seen = [self.start]
        previous = self.start
        for index, segment in enumerate(self.segments, 1):
            end, via = segment.to, segment.via
            if index < len(self.segments):
                if any(dist(end, vertex) <= _POINT_TOLERANCE_MM for vertex in seen):
                    raise ValueError(f"Profile segment {index} repeats an endpoint.")
                seen.append(end)
            if via is not None:
                first_leg, second_leg = dist(previous, via), dist(via, end)
                if min(first_leg, second_leg) <= _POINT_TOLERANCE_MM:
                    raise ValueError(f"Arc segment {index} needs three distinct points.")
                dx, dy = end[0] - previous[0], end[1] - previous[1]
                vx, vy = via[0] - previous[0], via[1] - previous[1]
                altitude = abs(dx * vy - dy * vx) / max(dist(previous, end), first_leg, second_leg)
                if altitude <= _POINT_TOLERANCE_MM:
                    raise ValueError(f"Arc segment {index} points are collinear or nearly collinear.")
            previous = end
        return self


ProfileOperation = Operation | Extrusion


class ProfilePlan(StrictModel):
    name: Name
    operations: Annotated[list[ProfileOperation], Field(
        min_length=1, max_length=12,
        description="1 to 12 ordered Boolean operations. Start with add, change material with every operation, and end with one connected solid.",
    )]


def proposal_schema() -> dict[str, Any]:
    """Return the structured-output schema for a bare ProfilePlan JSON object."""
    return ProfilePlan.model_json_schema()


def _operand(op: ProfileOperation) -> Shape:
    if isinstance(op, Operation):
        return primitive(op)

    previous = (op.start[0], op.start[1], op.z)
    edges: list[Edge] = []
    has_arc = False
    for segment in op.segments:
        end = (segment.to[0], segment.to[1], op.z)
        if segment.via is None:
            edges.append(Edge.make_line(previous, end))
        else:
            has_arc = True
            via = (segment.via[0], segment.via[1], op.z)
            edges.append(Edge.make_three_point_arc(previous, via, end))
        previous = end

    wire = Wire(edges)
    if wire.is_empty or not wire.is_closed or not wire.is_valid:
        raise ValueError("Profile segments must form a closed, valid wire.")
    if has_arc:
        # Arc extrema need not coincide with any of their three input points.
        bounds = wire.bounding_box()
        if (min(bounds.min.X, bounds.min.Y) < -300 - _POINT_TOLERANCE_MM
                or max(bounds.max.X, bounds.max.Y) > 300 + _POINT_TOLERANCE_MM):
            raise ValueError("Profile arc extends outside the ±300 mm modeling bounds.")

    # Build the face without automatic wire repair. The face validity check tests
    # the exact boundary for self-intersections, including between nonadjacent edges.
    builder = BRepBuilderAPI_MakeFace(wire.wrapped, True)
    if not builder.IsDone():
        raise ValueError("Profile wire cannot bound a planar face.")
    face = Face(builder.Face())
    if not face.is_valid or not face.area > 0:
        raise ValueError("Profile must bound a valid face with nonzero area and no self-intersections.")
    return Solid.extrude(face, (0, 0, op.height))


def compile_plan(plan: ProfilePlan) -> Solid:
    """Build a validated plan and return its single connected, valid solid."""
    operations = iter(plan.operations)
    first = next(operations)
    if first.mode != "add":
        raise ValueError("The first operation must add material.")

    part = _operand(first)
    solids = part.solids()
    volume = sum(solid.volume for solid in solids)
    for index, op in enumerate(operations, 2):
        operand = _operand(op)
        adding = op.mode == "add"
        part = part.fuse(operand) if adding else part.cut(operand)
        solids = part.solids()
        next_volume = sum(solid.volume for solid in solids)
        if not isfinite(next_volume) or next_volume <= 0:
            raise ValueError(f"Operation {index} did not leave positive solid volume.")
        change = next_volume - volume if adding else volume - next_volume
        if change <= max(1e-9, 64 * ulp(max(volume, next_volume))):
            raise ValueError(f"Operation {index} ({op.mode}) did not change the solid's volume as required.")
        volume = next_volume

    if len(solids) != 1 or not solids[0].is_valid or not isfinite(volume) or volume <= 0:
        raise ValueError("The plan must form one connected, valid solid.")
    return solids[0]
