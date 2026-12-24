import pytest
from PIL import Image, ImageDraw
from pydantic import ValidationError

from benchmarks.check_footprint import FootprintQuery, check_footprint


_SQUARE = [(0, 0), (108, 0), (108, 108), (0, 108)]
_CROSS = [(36, 0), (72, 0), (72, 36), (108, 36), (108, 72), (72, 72),
          (72, 108), (36, 108), (36, 72), (0, 72), (0, 36), (36, 36)]
_L = [(0, 0), (108, 0), (108, 30), (41, 30), (41, 90), (0, 90)]


def _tile(path, outline, *, size=(220, 220), scale: float = 1, offset=(45, 41), visible=True, erase=None):
    image = Image.new("L", size, 235)
    trace = [(x * scale + offset[0], y * scale + offset[1]) for x, y in outline]
    if visible:
        draw = ImageDraw.Draw(image)
        draw.polygon(trace, fill=55)
        if erase is not None:
            draw.rectangle(erase, fill=235)
    image.save(path)
    return [(x / (size[0] - 1), y / (size[1] - 1)) for x, y in trace]


def _check(tmp_path, target, draft):
    query = FootprintQuery(feature="recess", evidence="Outline in the top-right public view.",
                           target_outline=target, draft_outline=draft)
    return check_footprint(query, tmp_path / "target.png", tmp_path / "draft.png", tmp_path / "overlay.png")


def test_visible_cross_contradicts_a_visible_square(tmp_path):
    target = _tile(tmp_path / "target.png", _CROSS)
    draft = _tile(tmp_path / "draft.png", _SQUARE)
    result = _check(tmp_path, target, draft)
    assert result["verdict"] == "contradicted"
    assert all(side["edge_supported"] for side in result["support"].values())
    assert result["shape_iou"] == pytest.approx(5 / 9, abs=0.02)
    assert (tmp_path / result["overlay"]).is_file()


def test_translated_uniform_copy_matches_in_independently_sized_tiles(tmp_path):
    target = _tile(tmp_path / "target.png", _L, size=(360, 240), offset=(120, 90))
    draft = _tile(tmp_path / "draft.png", _L, size=(240, 300), scale=0.75, offset=(37, 114))
    result = _check(tmp_path, target, draft)
    assert result["verdict"] == "consistent"
    assert result["shape_iou"] > 0.98


@pytest.mark.parametrize("changed", [
    [(108 - x, y) for x, y in _L],
    [(108 - y, x) for x, y in _L],
    [(1.5 * x, y) for x, y in _L],
], ids=["reflection", "rotation", "anisotropic stretch"])
def test_other_shape_transforms_are_not_aligned_away(tmp_path, changed):
    target = _tile(tmp_path / "target.png", _L)
    draft = _tile(tmp_path / "draft.png", changed)
    assert _check(tmp_path, target, draft)["verdict"] == "contradicted"


def test_missing_trace_cannot_establish_a_difference(tmp_path):
    _tile(tmp_path / "target.png", _SQUARE, visible=False)
    draft = _tile(tmp_path / "draft.png", _SQUARE)
    result = _check(tmp_path, None, draft)
    assert result["verdict"] == "not_observable"
    assert result["shape_iou"] is None
    assert not (tmp_path / "overlay.png").exists()


def test_hallucinated_trace_cannot_establish_a_difference(tmp_path):
    target = _tile(tmp_path / "target.png", _CROSS, visible=False)
    draft = _tile(tmp_path / "draft.png", _SQUARE)
    result = _check(tmp_path, target, draft)
    assert result["verdict"] == "not_observable"
    assert result["shape_iou"] is None
    assert result["support"]["draft"]["edge_supported"]
    assert result["support"]["target"]["supported_fraction"] == 0


def test_contiguous_hidden_span_cannot_be_filled_by_other_visible_edges(tmp_path):
    target = _tile(tmp_path / "target.png", _SQUARE, erase=(88, 35, 110, 50))
    draft = _tile(tmp_path / "draft.png", _SQUARE)
    result = _check(tmp_path, target, draft)
    assert result["support"]["target"]["supported_fraction"] > result["thresholds"]["min_supported_fraction"]
    assert result["verdict"] == "not_observable"
    assert result["shape_iou"] is None


def test_intermediate_overlap_abstains_despite_visible_edges(tmp_path):
    chamfered = [(0, 0), (48, 0), (108, 60), (108, 108), (0, 108)]
    target = _tile(tmp_path / "target.png", chamfered)
    draft = _tile(tmp_path / "draft.png", _SQUARE)
    result = _check(tmp_path, target, draft)
    assert result["verdict"] == "not_observable"
    assert result["thresholds"]["contradicted_max_iou"] < result["shape_iou"] < result["thresholds"]["consistent_min_iou"]


@pytest.mark.parametrize("invalid", [
    [(0, 0), (108, 108), (0, 84), (108, 0)],  # Interior crossing, despite nonzero signed area.
    [(0, 0), (108, 0), (72, 0), (108, 108), (0, 108)],  # Retraced adjacent edge.
    [*_SQUARE, _SQUARE[0]],  # Explicit closure instead of implicit closure.
])
def test_invalid_polygon_is_not_compared_or_drawn(tmp_path, invalid):
    target = _tile(tmp_path / "target.png", invalid)
    draft = _tile(tmp_path / "draft.png", _SQUARE)
    result = _check(tmp_path, target, draft)
    assert result["verdict"] == "not_observable"
    assert result["shape_iou"] is None
    assert not (tmp_path / "overlay.png").exists()


@pytest.mark.parametrize("invalid", [
    [[0, 0], [1, 1]],  # Too few vertices.
    [[0, 0], [1, 0], [0, 1]] * 22,  # Too many vertices.
    [[0, 0], [1.01, 0], [0, 1]],  # Outside the exact tile.
    [[0, 0], [1, 0], [0, float("nan")]],
    [[0, 0], [1, 0], [0, "1"]],
])
def test_outline_schema_bounds_untrusted_input(invalid):
    with pytest.raises(ValidationError):
        FootprintQuery(feature="recess", evidence="Public view #2", target_outline=invalid)
