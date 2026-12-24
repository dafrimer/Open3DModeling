from math import pi

import pytest
from pydantic import ValidationError

from benchmarks.checkpoint_profiles import ProfilePlan, compile_plan


def extrusion(start, segments, **overrides):
    return {"shape": "profile_extrusion", "mode": "add", "start": start, "segments": segments,
            "z": 0, "height": 5, **overrides}


def loop(*ends):
    return [{"to": end} for end in ends]


def plan(*operations):
    return ProfilePlan.model_validate({"name": "Profile", "operations": list(operations)})


def test_arc_extrusion_and_subtractive_profile_preserve_real_curvature():
    half_disc = extrusion([0, 0], [{"via": [5, 5], "to": [10, 0]}, {"to": [0, 0]}])
    through_cut = extrusion([4, 1], loop([6, 1], [6, 2], [4, 2], [4, 1]), mode="cut", z=-1, height=7)
    part = compile_plan(plan(half_disc, through_cut))
    assert part.volume == pytest.approx(5 * (25 * pi / 2 - 2))
    assert tuple(part.bounding_box().size) == pytest.approx((10, 5, 5))


@pytest.mark.parametrize("segments,reason", [
    (loop([10, 0], [10, 10]), "final profile endpoint"),
    ([{"via": [5, 0], "to": [10, 0]}, {"to": [0, 0]}], "nearly collinear"),
])
def test_bad_profile_contract_is_rejected(segments, reason):
    with pytest.raises(ValidationError, match=reason):
        plan(extrusion([0, 0], segments))


def test_self_crossing_profile_cannot_export_a_solid():
    figure_eight = extrusion([0, 0], loop([10, 10], [0, 10], [10, 0], [0, 0]))
    with pytest.raises(ValueError, match="Profile"):
        compile_plan(plan(figure_eight))


@pytest.mark.parametrize("mode,reason", [("cut", "did not change"), ("add", "one connected")])
def test_disjoint_boolean_cannot_silently_pass(mode, reason):
    first = extrusion([0, 0], loop([10, 0], [10, 10], [0, 10], [0, 0]))
    second = extrusion([20, 0], loop([30, 0], [30, 10], [20, 10], [20, 0]), mode=mode)
    with pytest.raises(ValueError, match=reason):
        compile_plan(plan(first, second))
