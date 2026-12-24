from __future__ import annotations

import json
from pathlib import Path

from PIL import Image
import pytest

from benchmarks import footprint_repair as trial
from benchmarks.benchcad import BenchCAD


_PLAN = {"name": "Block", "operations": [{"shape": "box", "mode": "add", "origin": [0, 0, 0], "size": [12, 8, 5]}]}
_QUERY = {"feature": "Opening", "evidence": "Visible in the exact view", "target_outline": None, "draft_outline": None}


def _case(root: Path) -> Path:
    case = root / "input-only" / "case001"
    (case / "input").mkdir(parents=True)
    Image.new("RGB", (140, 140), "white").save(case / "input/views.png")
    return case


def test_missing_baseline_counts_without_opening_a_repair_branch(tmp_path, monkeypatch):
    case = _case(tmp_path)
    calls = []

    def fail(directory, *_, **_options):
        calls.append(directory.name)
        return None, {"failure": "transport", "seconds": 1, "credits": 0.5}

    monkeypatch.setattr(trial, "_call", fail)
    output = tmp_path / "run"
    trial.run_pair(case, output)
    row = json.loads((output / "freeze.json").read_text())
    assert calls == ["baseline"]
    assert not row["baseline"]["valid_step"]
    assert row["probe"]["verdict"] == "not_observable"
    assert all(not row[a]["valid_step"] and row[a]["failure"] == "baseline_invalid" for a in ("plain", "feature"))


@pytest.mark.parametrize("verdict", ["not_observable", "contradicted"])
def test_repair_pair_shares_hypothesis_and_only_sends_actionable_measurement(tmp_path, monkeypatch, verdict):
    case = _case(tmp_path)
    calls = {}
    measurement = {"verdict": verdict, "shape_iou": 0.45 if verdict == "contradicted" else None}

    def model(directory, schema, system, prompt, images, *, model, effort):
        directory.mkdir()
        calls[directory.name] = (schema, system, prompt, tuple(images), model, effort)
        data = _QUERY if directory.name == "probe" else _PLAN
        (directory / "output.json").write_text(json.dumps(data))
        return data, {"seconds": 1, "credits": 0.5}

    def measure(query, public, draft, overlay):
        assert query.feature == "Opening"
        with Image.open(public) as public_tile, Image.open(draft) as draft_tile:
            assert public_tile.size == (64, 64)
            assert draft_tile.size == (320, 320)
        Image.new("RGB", (16, 16), "white").save(overlay)
        return measurement

    monkeypatch.setattr(trial, "_call", model)
    monkeypatch.setattr(trial, "check_footprint", measure)
    output = tmp_path / "run"
    trial.run_pair(case, output, model="claude-sonnet-5.5", effort="high")
    row = json.loads((output / "freeze.json").read_text())
    assert (row["model"], row["effort"]) == ("github-copilot/claude-sonnet-5.5", "high")
    assert set(calls) == {"baseline", "probe", "plain", "feature"}
    assert all(v[4:] == ("claude-sonnet-5.5", "high") for v in calls.values())
    a, b = calls["plain"], calls["feature"]
    assert a[:2] == b[:2] and '"feature":"Opening"' in a[2]
    if verdict == "contradicted":
        assert row["feature"]["geometry_evidence"]
        assert b[2].startswith(a[2]) and '"shape_iou":0.45' in b[2]
        assert b[3] == (*a[3], "feature-overlay.png")
    else:
        assert not row["feature"]["geometry_evidence"]
        assert a == b
    assert all(row[arm]["valid_step"] for arm in ("baseline", "plain", "feature"))

    # A corrupted frozen candidate must be rejected before any scorer process runs.
    (case / "case.json").write_text('{"env":"t3_part2step"}')
    (output / "feature/candidate.step").write_text("not the frozen candidate")
    bench = BenchCAD(tmp_path, tmp_path / "never-run")
    with pytest.raises(ValueError, match="Frozen feature STEP changed"):
        trial.grade_pair(bench, case, output)
