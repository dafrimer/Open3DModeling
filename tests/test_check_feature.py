from math import sqrt

from build123d import Axis, Plane, Solid
from PIL import Image, ImageChops
from pydantic import ValidationError
import pytest

from benchmarks.benchcad import render_views
from benchmarks.check_feature import FeatureQuery, check_feature


def query_data(**overrides):
    return {
        "feature": "Axial opening",
        "views": [2, 4],
        "evidence": "The cited rims suggest an axial opening.",
        "point_mm": [10, 10, 5],
        "axis": "z",
        "clear_from_mm": -7,
        "clear_to_mm": 7,
        "depth": "visible",
        **overrides,
    }


def probe(tmp_path, draft, **overrides):
    image = tmp_path / "draft.png"
    overlay = tmp_path / "overlay.png"
    render_views(draft, image)
    return check_feature(draft, FeatureQuery.model_validate(query_data(**overrides)), image, overlay), image, overlay


def block_with_bore(bottom):
    block = Solid.make_box(20, 20, 10)
    tool = Solid.make_cylinder(3, 11 - bottom, Plane(origin=(10, 10, bottom)))
    return block.cut(tool).solids()[0]


def test_through_bore_has_clear_span_and_only_cited_nominal_tiles_are_annotated(tmp_path):
    result, original, overlay = probe(tmp_path, block_with_bore(-1))
    assert result["verdict"] == "consistent"
    assert result["occupied_intervals_mm"] == []
    assert not result["ambiguous"]
    assert result["projection"]["frame"] == "nominal_draft"
    assert result["projection"]["scale_px_per_mm"] == pytest.approx(136 / 15)
    top_view, bottom_view = result["projection"]["views"]
    assert [top_view["view"], bottom_view["view"]] == [2, 4]
    projected_half_span = 7 * sqrt(2 / 3) * (136 / 15)
    assert top_view["image_px"]["start"] == pytest.approx((480, 160 + projected_half_span))
    assert top_view["image_px"]["center"] == pytest.approx((480, 160))
    assert top_view["image_px"]["end"] == pytest.approx((480, 160 - projected_half_span))
    with Image.open(original) as base, Image.open(overlay) as annotated:
        assert base.size == annotated.size
        changed = ImageChops.difference(base, annotated)
        assert changed.crop((0, 0, 320, 640)).getbbox() is None
        for view in (top_view, bottom_view):
            for x, y in view["image_px"].values():
                assert changed.crop((int(x) - 2, int(y) - 2, int(x) + 3, int(y) + 3)).getbbox() is not None


@pytest.mark.parametrize("depth, verdict", [("visible", "contradicted"), ("unresolved", "not_observable")])
def test_blind_bore_cap_occupies_span_but_does_not_resolve_public_depth(tmp_path, depth, verdict):
    result, _, _ = probe(tmp_path, block_with_bore(4), depth=depth)
    assert result["verdict"] == verdict
    assert len(result["occupied_intervals_mm"]) == 1
    assert result["occupied_intervals_mm"][0] == pytest.approx((-5, -1))
    assert result["tolerance_mm"] > 0
    assert ("public_depth_unresolved" in result["ambiguities"]) == (depth == "unresolved")


def test_probe_wholly_inside_material_has_no_face_hits_but_is_contradicted(tmp_path):
    result, _, _ = probe(tmp_path, Solid.make_box(20, 20, 10), clear_from_mm=-1, clear_to_mm=2)
    assert result["verdict"] == "contradicted"
    assert result["boundary_hits"] == []
    assert result["occupied_intervals_mm"] == [[-1, 2]]


def test_face_hits_at_same_edge_do_not_create_spurious_intervals(tmp_path):
    box = Solid.make_box(10, 10, 10).rotate(Axis.Z, -45)
    result, _, _ = probe(tmp_path, box, point_mm=[0, 0, 5], axis="x", clear_from_mm=-2, clear_to_mm=20)
    assert result["verdict"] == "contradicted"
    assert len(result["occupied_intervals_mm"]) == 1
    assert result["occupied_intervals_mm"][0] == pytest.approx((0, sqrt(200)), abs=1e-6)


def test_single_tangent_contact_is_not_reported_as_clear_or_occupied(tmp_path):
    result, _, _ = probe(tmp_path, Solid.make_cylinder(3, 10), point_mm=[0, 3, 5], axis="x")
    assert result["verdict"] == "not_observable"
    assert result["occupied_intervals_mm"] == []
    assert "grazing_or_noncrossing_contact" in result["ambiguities"]


def test_whole_probe_on_boundary_is_not_reported_as_clear_or_occupied(tmp_path):
    result, _, _ = probe(tmp_path, Solid.make_box(20, 20, 10), point_mm=[0, 10, 5],
                         clear_from_mm=-2, clear_to_mm=2)
    assert result["verdict"] == "not_observable"
    assert result["occupied_intervals_mm"] == []
    assert result["uncertain_intervals_mm"] == [[-2, 2]]


def test_closed_probe_touching_face_only_at_endpoint_is_ambiguous(tmp_path):
    result, _, _ = probe(tmp_path, Solid.make_box(20, 20, 10), point_mm=[10, 10, 0],
                         clear_from_mm=-3, clear_to_mm=0)
    assert result["verdict"] == "not_observable"
    assert result["occupied_intervals_mm"] == []
    assert "boundary_contact_at_endpoint" in result["ambiguities"]


def test_probe_shorter_than_numerical_resolution_is_ambiguous(tmp_path):
    result, _, _ = probe(tmp_path, Solid.make_box(20, 20, 10), clear_from_mm=0, clear_to_mm=1e-8)
    assert result["verdict"] == "not_observable"
    assert result["occupied_intervals_mm"] == []
    assert result["uncertain_intervals_mm"] == [[0, 1e-8]]


def test_far_probe_marks_its_projected_locations_as_clipped_and_overlay_is_exclusive(tmp_path):
    box = Solid.make_box(20, 20, 10)
    query = FeatureQuery.model_validate(query_data(point_mm=[300, 0, 5], views=[2]))
    image, overlay = tmp_path / "draft.png", tmp_path / "overlay.png"
    render_views(box, image)
    result = check_feature(box, query, image, overlay)
    assert result["verdict"] == "consistent"
    projection = result["projection"]["views"][0]
    assert set(projection["clipped_markers"]) == {"start", "center", "end"}
    assert all(x < 320 for x, _ in projection["image_px"].values())
    saved = overlay.read_bytes()
    with pytest.raises(FileExistsError):
        check_feature(box, query, image, overlay)
    assert overlay.read_bytes() == saved


@pytest.mark.parametrize("bad_fields", [
    {"feature": " "}, {"views": []}, {"views": [2, 2]}, {"views": [0]}, {"views": [True]},
    {"views": ["2"]}, {"evidence": "x" * 241}, {"axis": "-z"}, {"depth": "assumed"},
    {"point_mm": [10, 10]}, {"point_mm": [301, 10, 5]}, {"point_mm": [10, True, 5]},
    {"clear_from_mm": "-7"}, {"clear_from_mm": 7}, {"clear_from_mm": 8},
    {"clear_to_mm": 301}, {"clear_to_mm": float("inf")}, {"clear_to_mm": float("nan")},
    {"unknown": True},
])
def test_feature_query_rejects_out_of_contract_inputs(bad_fields):
    with pytest.raises(ValidationError):
        FeatureQuery.model_validate(query_data(**bad_fields))
