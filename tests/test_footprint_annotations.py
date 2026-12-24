from __future__ import annotations

import json

from PIL import Image
import pytest

from benchmarks.footprint_annotations import _CROSS, _SQUARE, prepare, review


def _json(path):
    return json.loads(path.read_text())


def _fixture(tmp_path):
    runs = tmp_path / "source"
    for name, valid in (("private-case-label", True), ("no-export", False)):
        case = runs / name
        case.mkdir(parents=True)
        (case / "freeze.json").write_text(json.dumps({"baseline": {"valid_step": valid}}))
        (case / "grade.json").write_text("do not read scores")
        if valid:
            for side in ("public", "draft"):
                Image.new("RGB", (200, 200), "white").save(case / f"{side}-view-2.png")
    (runs / "CANARY.txt").write_text("Synthetic fixture canary.\n")
    packet = tmp_path / "packet"
    prepare(runs, packet)
    return packet, _json(packet / "packet.json")


def _submissions(tmp_path, packet):
    def shape(points):
        return [[x / 239, y / 239] for x, y in points]

    entries = {}
    for name, data in packet["pairs"].items():
        verdict = data["expected_control"]
        if not verdict:
            entries[name] = {"query": None, "abstention": "No corresponding visible opening."}
            continue
        draft = _CROSS if verdict == "contradicted" else [(x // 2 + 28, y // 2 + 61) for x, y in _SQUARE]
        entries[name] = {"query": {"feature": "recess", "evidence": "Visible outline.",
                                   "target_outline": shape(_SQUARE), "draft_outline": shape(draft)}}
    files = [tmp_path / f"annotator-{n}.json" for n in (1, 2)]
    for n, file in enumerate(files, 1):
        file.write_text(json.dumps({"packet": packet["packet"], "annotator": str(n), "entries": entries}))
    return files


def test_packet_is_score_blind_and_two_annotator_replay_keeps_abstention(tmp_path):
    packet, meta = _fixture(tmp_path)
    html = (packet / "trace.html").read_text()
    assert "private-case-label" not in html and "no-export" not in html
    assert html.count("data:image/png;base64,") == 6
    assert "Synthetic fixture canary." in html
    assert (packet / "CANARY.txt").read_bytes() == b"Synthetic fixture canary.\n"
    first, second = _submissions(tmp_path, meta)
    reviewed = tmp_path / "reviewed"
    review(packet, first, second, reviewed)
    assert _json(reviewed / "report.json")["summary"] == {
        "eligible_pairs": 1, "agreed_pairs": 0, "both_traced": 0, "both_edge_supported": 0,
        "controls_pass": True, "verdict_counts": {"abstained": 2}, "reproducible_contradictions": 0,
    }
    assert len(_json(reviewed / "agreement-freeze.json")["rows"]) == 3


def test_review_rejects_tampered_packet_images(tmp_path):
    packet, meta = _fixture(tmp_path)
    first, second = _submissions(tmp_path, meta)
    name = next(iter(meta["pairs"]))
    (packet / name / "target.png").write_bytes(b"wrong file")
    output = tmp_path / "reviewed"
    with pytest.raises(ValueError, match="packet image changed"):
        review(packet, first, second, output)
    assert not (output / "agreement-freeze.json").exists()
