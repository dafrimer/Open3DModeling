"""Parametric solids in mm; fit references exist only in the preview assembly."""

from pathlib import Path

from build123d import (
    Align, Box, Color, Compound, Cylinder, Mesher, Pos, Shape,
    export_gltf, export_step, export_stl,
)

from .fit import FitScene, bracket_fit, cable_fit, drywall_fit


ReferenceParts = list[tuple[str, Shape]]
BuiltInGeometry = tuple[Shape, ReferenceParts, FitScene]
REFERENCE_COLORS = (Color(.69, .72, .77, .44), Color(.76, .68, .54, .44))


def block(x: float, y: float, z: float, length: float, width: float, height: float) -> Shape:
    return Pos(x, y, z) * Box(length, width, height, align=(Align.MIN,) * 3)


def bore(x: float, y: float, z: float, radius: float, length: float) -> Shape:
    return Pos(x, y, z) * Cylinder(radius, length, align=(Align.CENTER, Align.CENTER, Align.MIN))


def drywall(p: dict[str, float], _name: str) -> BuiltInGeometry:
    board, width, grip, tab, wall, clearance = (p[k] for k in ("board", "width", "grip", "landing", "wall", "clearance"))
    y = -width / 2
    jaw_z = wall + board + clearance
    jaw = block(-grip, y, jaw_z, grip + wall, width, wall)
    spine = block(0, y, 0, wall, width, jaw_z + wall)
    backing = block(-grip, y, 0, grip + wall + tab, width, wall)
    part = (jaw + spine + backing) - bore(wall + tab / 2, 0, -1, 1.6, wall + 2)
    existing = block(-grip - 10, y - 2, wall, grip + 10, width + 4, board)
    patch = block(wall + clearance, y - 2, wall, tab + 6, width + 4, board)
    moving = "Existing drywall"
    return part, [(moving, existing), ("Drywall patch", patch)], drywall_fit(moving, grip + wall, clearance)


def cable(p: dict[str, float], _name: str) -> BuiltInGeometry:
    diameter, width, wall, clearance = (p[k] for k in ("diameter", "width", "wall", "clearance"))
    radius = diameter / 2
    inner = radius + clearance
    outer = inner + wall
    tab = block(-outer - 9, -3.5, 0, 9 + wall, 7, width)
    ring = bore(0, 0, 0, outer, width)
    half_opening = diameter * .31
    slot = block(0, -half_opening, -1, outer + 1, 2 * half_opening, width + 2)
    part = (ring + tab) - bore(0, 0, -1, inner, width + 2) - slot
    part -= bore(-outer - 4.5, 0, -1, 1.6, width + 2)
    moving = "Nominal cable"
    reference = bore(0, 0, -5, radius, width + 10)
    return part, [(moving, reference)], cable_fit(moving, radius, outer, half_opening)


def bracket(p: dict[str, float], name: str) -> BuiltInGeometry:
    width, height, depth, wall, hole = (p[k] for k in ("width", "height", "depth", "wall", "hole"))
    part = block(0, 0, 0, width, depth, wall) + block(0, 0, 0, width, wall, height)
    hole_radius = hole / 2
    hole_y = depth * .65
    centers_x = (width / 4, width * .75)
    for x in centers_x:
        part -= bore(x, hole_y, -1, hole_radius, wall + 2)
        part -= Pos(x, -1, height * .65) * Cylinder(
            hole_radius, wall + 2, align=(Align.CENTER, Align.CENTER, Align.MIN), rotation=(-90, 0, 0),
        )

    pin_clearance = .2  # Nominal radial clearance at both base holes.
    pin_height = wall + hole_radius  # Tips protrude visibly when seated.
    fixture = block(-wall, -wall, -wall, width + 2 * wall, depth + 2 * wall, wall)
    for x in centers_x:
        fixture += bore(x, hole_y, -wall, hole_radius - pin_clearance, pin_height + wall)
    return part, [("Mounting fixture", fixture)], bracket_fit(name, pin_height + wall, pin_clearance)


BUILDERS = {"drywall-clip": drywall, "cable-clip": cable, "mounting-bracket": bracket}
FILE_TYPES = {"glb": "model/gltf-binary", "step": "model/step", "stl": "model/stl", "3mf": "model/3mf"}


def export_design(directory: Path, kind: str, name: str, parameters: dict[str, float]) -> dict:
    part, references, scene = BUILDERS[kind](parameters, name)
    return export_part(directory, kind, name, part, references, scene)


def export_part(
    directory: Path, kind: str, name: str, part: Shape, references: ReferenceParts, scene: FitScene | None = None,
) -> dict:
    solids = part.solids()
    if len(solids) != 1 or not solids[0].is_valid or solids[0].volume <= 0:
        raise ValueError("These dimensions don't form a single valid printable solid.")
    part = solids[0]
    part.label = name
    part.color = Color(.31, .33, .71)
    parts = [{"name": name, "reference": False}]
    assembly = [part]
    for index, (label, shape) in enumerate(references):
        shape.label = label
        shape.color = REFERENCE_COLORS[index % len(REFERENCE_COLORS)]
        assembly.append(shape)
        parts.append({"name": label, "reference": True})
    if scene is not None and not any(member["name"] == scene["part"] for member in parts):
        raise ValueError(f"The {kind} fit scene must name an exported part.")
    bounds = part.bounding_box().size
    if not export_gltf(Compound(label=name if not references else "Fit assembly", children=assembly), directory / "model.glb", binary=True, linear_deflection=.02):
        raise RuntimeError("GLB export failed")
    if not export_step(part, directory / "model.step"):
        raise RuntimeError("STEP export failed")
    if not export_stl(part, directory / "model.stl", tolerance=.02):
        raise RuntimeError("STL export failed")
    mesh = Mesher()
    mesh.add_shape(part, linear_deflection=.02)
    mesh.write(directory / "model.3mf")
    metadata: dict = {"dimensions": [round(n, 3) for n in bounds], "parts": parts}
    if scene is not None:
        metadata["scene"] = scene
    return metadata
