"""Bounded solid-model instructions. Plans contain geometry data, never code."""

from pathlib import Path
from typing import Annotated, Literal

from build123d import Align, Cylinder, Pos, Shape
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .fit import FitScene
from .geometry import block, export_part

Coordinate = Annotated[float, Field(ge=-300, le=300)]
Extent = Annotated[float, Field(ge=.2, le=300)]
Point = Annotated[list[Coordinate], Field(min_length=3, max_length=3)]
Size = Annotated[list[Extent], Field(min_length=3, max_length=3)]
Name = Annotated[str, Field(min_length=1, max_length=64, pattern=r"^[^\x00-\x1f\x7f]+$")]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)


class Operation(StrictModel):
    mode: Literal["add", "cut"]
    shape: Literal["box", "cylinder_x", "cylinder_y", "cylinder_z"]
    origin: Point = Field(description="Lower corner of the bounding box, [x, y, z] in mm, each from -300 to 300. Z is up.")
    size: Size = Field(description="Bounding box [width X, depth Y, height Z] in mm, each from 0.2 to 300. The two sizes perpendicular to a cylinder's axis must equal its diameter.")

    @model_validator(mode="after")
    def validate_primitive(self):
        if any(start + length > 300 for start, length in zip(self.origin, self.size, strict=True)):
            raise ValueError("Every primitive must stay inside the ±300 mm modeling bounds.")
        if self.shape != "box":
            axis = "xyz".index(self.shape[-1])
            if self.size[(axis + 1) % 3] != self.size[(axis + 2) % 3]:
                raise ValueError("A cylinder needs equal diameters on both axes perpendicular to its length.")
        return self


Operations = Annotated[list[Operation], Field(min_length=1, max_length=12, description="Ordered Boolean operations; start with add. At most 12 operations per solid.")]


class Fixture(StrictModel):
    name: Name
    operations: Operations
    approach: Point = Field(description="Offset from which the printable part approaches its final CAD pose. Use exactly one nonzero axis in mm, magnitude 1 to 120; leave the fixture fixed.")

    @model_validator(mode="after")
    def check_approach(self):
        if sum(value != 0 for value in self.approach) != 1 or not 1 <= max(map(abs, self.approach)) <= 120:
            raise ValueError("A fit fixture needs one approach axis and 1 to 120 mm of travel.")
        return self


class Plan(StrictModel):
    name: Name
    operations: Operations
    fixture: Fixture | None = Field(description="Optional non-printable object the part fits against. Use null if no meaningful fixture was requested or can be modeled.")

    @model_validator(mode="after")
    def distinct_names(self):
        if self.fixture and self.fixture.name == self.name:
            raise ValueError("The printable part and fixture need distinct names.")
        return self


def primitive(op: Operation) -> Shape:
    x, y, z = op.origin
    if op.shape == "box":
        return block(x, y, z, *op.size)
    width, depth, height = op.size
    if op.shape == "cylinder_x":
        return Pos(x, y + depth / 2, z + height / 2) * Cylinder(
            depth / 2, width, rotation=(0, 90, 0), align=(Align.CENTER, Align.CENTER, Align.MIN),
        )
    if op.shape == "cylinder_y":
        return Pos(x + width / 2, y, z + height / 2) * Cylinder(
            width / 2, depth, rotation=(-90, 0, 0), align=(Align.CENTER, Align.CENTER, Align.MIN),
        )
    return Pos(x + width / 2, y + depth / 2, z) * Cylinder(
        width / 2, height, align=(Align.CENTER, Align.CENTER, Align.MIN),
    )


def solid(operations: Operations) -> Shape:
    if operations[0].mode != "add":
        raise ValueError("The first operation must add material.")
    part = primitive(operations[0])
    for op in operations[1:]:
        operand = primitive(op)
        part = part.fuse(operand) if op.mode == "add" else part.cut(operand)
        if not part.solids():
            raise ValueError("A cut removed the entire solid.")
    solids = part.solids()
    if len(solids) != 1 or not solids[0].is_valid or solids[0].volume <= 0:
        raise ValueError("The plan must form one connected, valid solid.")
    return solids[0]


def fit_scene(part: Shape, fixture: Shape, name: str, setup: Fixture) -> FitScene:
    x, y, z = setup.approach

    def overlaps(fraction: float) -> bool:
        remaining = 1 - fraction
        moved = Pos(x * remaining, y * remaining, z * remaining) * part
        return any(solid.volume > 1e-5 for shape in moved.intersect(fixture) for solid in shape.solids())

    if overlaps(0):
        raise ValueError("The fit fixture overlaps the part at the start of its approach.")
    limit = 1.0
    for step in range(1, 25):
        end = step / 24
        if overlaps(end):
            start = (step - 1) / 24
            for _ in range(8):
                middle = (start + end) / 2
                if overlaps(middle):
                    end = middle
                else:
                    start = middle
            limit = start
            break
    return {
        "title": f"Fit against {setup.name}",
        "instructions": "Move the part toward the fixed reference. This samples the rigid CAD solids along one axis; thin interference between samples, flex, and strength are not modeled.",
        "part": name,
        "approach": [x, z, -y],
        "limit": limit,
        "result": "Rigid interference stops the part before it seats." if limit < 1 else "Part reaches the intended position with no interference found at the sampled positions.",
    }


def export_plan(directory: Path, plan: Plan) -> dict:
    part = solid(plan.operations)
    if plan.fixture is None:
        return export_part(directory, "custom", plan.name, part, [])
    reference = solid(plan.fixture.operations)
    scene = fit_scene(part, reference, plan.name, plan.fixture)
    return export_part(directory, "custom", plan.name, part, [(plan.fixture.name, reference)], scene)
