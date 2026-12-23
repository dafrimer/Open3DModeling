"""Data-only scenes for the browser's rigid-body sandbox."""

from typing import Annotated, Literal

from pydantic import Field, StringConstraints, model_validator

from .plans import StrictModel

Fraction = Annotated[float, Field(ge=0, le=1)]
Millimeters = Annotated[float, Field(ge=.2, le=300)]


class SandboxGoal(StrictModel):
    goal: Annotated[str, StringConstraints(max_length=240)] = ""
    model: str | None = None


class SandboxProp(StrictModel):
    shape: Literal["ball", "peg", "box"]
    position: Annotated[list[Fraction], Field(min_length=2, max_length=2, description=(
        "Center in normalized footprint coordinates [x, z]. X goes from CAD min-X to max-X; "
        "z goes from CAD max-Y (back) to min-Y (front). The app starts the prop above the part."
    ))]
    size: Annotated[list[Millimeters], Field(min_length=3, max_length=3, description=(
        "Width, depth, height in mm. Ball: all equal to diameter. Vertical peg: width and depth equal to diameter."
    ))]

    @model_validator(mode="after")
    def shape_sizes(self):
        width, depth, height = self.size
        if (self.shape != "box" and width != depth) or (self.shape == "ball" and width != height):
            raise ValueError("Round props need equal diameters on their round axes.")
        return self


class SandboxScene(StrictModel):
    title: Annotated[str, StringConstraints(min_length=1, max_length=80)]
    instructions: Annotated[str, StringConstraints(min_length=1, max_length=420)]
    props: Annotated[list[SandboxProp], Field(min_length=1, max_length=4)]


SCENE_INSTRUCTIONS = """Plan a short hands-on, rigid contact test of this specific CAD design. Return only scene data, never code.
Use one to four props: ball, upright peg, or box. The printable design is fixed on a level workbench.
Each prop starts above the footprint and falls under gravity. The user can grab, move and release it.
- Pick a practical interaction based on the CAD plan or recipe and any optional goal. Use plan cuts as hints, not proof
  of open holes. For a fit comparison, target the actual opening and choose sensible clearances in millimeters.
- Position uses fractional [x,z] across the footprint; z=0 corresponds to the maximum CAD Y and z=1 to the minimum CAD Y.
  Size is [width, depth, height] in mm. No dimension can exceed the design's longest dimension or 300 mm.
- Use a title of at most 80 characters and one or two short sentences of instructions (at most 420 characters).
  Tell the user what to try and observe. Only describe rigid contact: no result is known before simulation, no flex,
  force, or strength calculations, and no safety or printability claims. For other goals, explain the limitation and
  give the closest rigid contact test.
"""
