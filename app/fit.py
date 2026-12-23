"""Rigid geometric fit scenes, not material or load simulations."""

from math import sqrt
from typing import TypedDict


class FitScene(TypedDict):
    title: str
    instructions: str
    part: str
    approach: list[float]  # Offset from the authored pose in viewer axes (+Y is CAD +Z), in mm.
    limit: float
    result: str


def drywall_fit(part: str, travel: float, clearance: float) -> FitScene:
    return {
        "title": "Seat the existing drywall",
        "instructions": "Slide the existing board into the clip's jaw. The patch stays on the backing tab.",
        "part": part,
        "approach": [-travel, 0, 0],
        "limit": 1.0,
        "result": (
            f"The board edge seats against the clip spine with {clearance:g} mm of clearance above it. "
            f"The patch rests on the tab, {clearance:g} mm from the spine."
        ),
    }


def cable_fit(part: str, radius: float, outer: float, half_opening: float) -> FitScene:
    # The cable and clip axes are parallel. In cross-section each outer lip is at
    # (sqrt(outer² - half_opening²), ±half_opening). As the cable moves in from +X,
    # the outer lip corners touch first: both circle half-chords shrink with |y|.
    first_contact = sqrt(outer**2 - half_opening**2) + sqrt(radius**2 - half_opening**2)
    start = outer + 2 * radius  # Start one radius clear of the outer ring.
    return {
        "title": "Try the cable at the opening",
        "instructions": "Push the nominal cable straight in from the open side toward the center of the clip.",
        "part": part,
        "approach": [start, 0, 0],
        "limit": 1 - first_contact / start,
        "result": (
            f"The {radius * 2:g} mm cable touches both lips of the {half_opening * 2:g} mm opening, "
            f"{first_contact:.2f} mm short of the bore center. This rigid check does not model flex."
        ),
    }


def bracket_fit(part: str, travel: float, pin_clearance: float) -> FitScene:
    return {
        "title": "Seat the bracket on the fixture",
        "instructions": "Lower the bracket onto the fixture, aligning the two base holes with the locating pins.",
        "part": part,
        "approach": [0, travel, 0],
        "limit": 1.0,
        "result": (
            f"The base sits flush with {pin_clearance:g} mm of radial clearance around each pin. "
            "The upright holes are not checked."
        ),
    }
