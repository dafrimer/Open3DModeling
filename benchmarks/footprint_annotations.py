"""Prepare private, score-blind view-2 tracing packets and compare two independent traces."""
from __future__ import annotations

import argparse
from base64 import b64encode
from collections import Counter
from hashlib import file_digest, sha256
import json
from pathlib import Path
import shutil

import numpy as np
from PIL import Image, ImageDraw
from pydantic import BaseModel, ConfigDict, Field

from benchmarks.check_footprint import FootprintQuery, check_footprint


class Entry(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: FootprintQuery | None
    abstention: str | None = Field(default=None, max_length=240)


class Submission(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    packet: str
    annotator: str = Field(min_length=1, max_length=64)
    entries: dict[str, Entry]


_CONTROLS = {"consistent": "consistent", "contradicted": "contradicted"}
_CROSS = [(95, 45), (145, 45), (145, 95), (195, 95), (195, 145), (145, 145),
          (145, 195), (95, 195), (95, 145), (45, 145), (45, 95), (95, 95)]
_SQUARE = [(45, 45), (195, 45), (195, 195), (45, 195)]
_MIN_AGREEMENT = 0.65


def _sha(path: Path) -> str:
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def _save(path: Path, data: object) -> None:
    with path.open("x", encoding="utf-8") as stream:
        json.dump(data, stream, indent=2, allow_nan=False)
        stream.write("\n")


def _control(path: Path, outline: list[tuple[int, int]]) -> None:
    with Image.new("RGB", (240, 240), "#e6e7e8") as image:
        ImageDraw.Draw(image).polygon(outline, fill="#244352")
        image.save(path)


def prepare(runs: Path, output: Path) -> None:
    """Stage only the two image tiles. Never read scoring records or reference paths."""
    inputs = []
    for record in sorted(runs.glob("*/freeze.json")):
        freeze = json.loads(record.read_text(encoding="utf-8"))
        if not freeze["baseline"]["valid_step"]:
            continue
        sides = (record.parent / "public-view-2.png", record.parent / "draft-view-2.png")
        hashes = tuple(map(_sha, sides))
        key = sha256(f"footprint-annotation-v1:{hashes[0]}:{hashes[1]}".encode()).hexdigest()
        inputs.append((key, sides))
    if not inputs or len({row[0] for row in inputs}) != len(inputs):
        raise ValueError("Expected first-pass-valid drafts with distinct image pairs.")
    # The same bytes produce the same opaque labels, irrespective of case identifiers or scores.
    inputs.sort()
    order = [(key, paths, None) for key, paths in inputs]
    order += [(sha256(f"footprint-control-v1:{name}".encode()).hexdigest(), None, name) for name in _CONTROLS]
    output.mkdir(mode=0o700, parents=True)
    cards, manifest = [], {}
    for n, (key, paths, expected) in enumerate(sorted(order), 1):
        label = f"P{n:02d}"
        folder = output / label
        folder.mkdir(mode=0o700)
        files = [folder / name for name in ("target.png", "draft.png")]
        if paths is None:
            _control(files[0], _SQUARE)
            _control(files[1], _CROSS if expected == "contradicted" else [(x // 2 + 28, y // 2 + 61) for x, y in _SQUARE])
        else:
            for original, copy in zip(paths, files, strict=True):
                shutil.copyfile(original, copy)
        manifest[label] = {"image_sha256": list(map(_sha, files)), "expected_control": expected}
        cards.append({"id": label, "images": ["data:image/png;base64," + b64encode(file.read_bytes()).decode("ascii") for file in files]})
    packet_id = sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest()
    _save(output / "packet.json", {"packet": packet_id, "pairs": manifest})
    payload = {"packet": packet_id, "cards": cards}
    canary = runs / "CANARY.txt"
    if canary.is_file():
        shutil.copyfile(canary, output / canary.name)
        payload["canary"] = canary.read_text(encoding="utf-8")
    template = Path(__file__).with_name("footprint_annotations.html").read_text(encoding="utf-8")
    with (output / "trace.html").open("x", encoding="utf-8") as stream:
        encoded = json.dumps(payload, separators=(",", ":")).replace("<", "\\u003c")
        stream.write(template.replace("__ANNOTATION_PACKET__", encoded))


def _overlap(a: list[tuple[float, float]], b: list[tuple[float, float]]) -> float:
    masks = []
    for outline in (a, b):
        with Image.new("1", (320, 320)) as image:
            ImageDraw.Draw(image).polygon([(x * 319, y * 319) for x, y in outline], fill=1)
            masks.append(np.array(image, dtype=bool))
    return float(np.count_nonzero(masks[0] & masks[1]) / np.count_nonzero(masks[0] | masks[1]))


def review(packet: Path, first: Path, second: Path, output: Path) -> None:
    meta = json.loads((packet / "packet.json").read_text(encoding="utf-8"))
    if sha256(json.dumps(meta["pairs"], sort_keys=True).encode()).hexdigest() != meta["packet"]:
        raise ValueError("The packet manifest changed after preparation.")
    pair = [Submission.model_validate_json(path.read_bytes()) for path in (first, second)]
    if pair[0].annotator.casefold() == pair[1].annotator.casefold():
        raise ValueError("Use two distinct annotator labels and work independently.")
    if any(s.packet != meta["packet"] or s.entries.keys() != meta["pairs"].keys() for s in pair):
        raise ValueError("Both submissions must contain every card from this packet.")
    output.mkdir(mode=0o700, parents=True)
    staged = []
    agreement = []
    for label, info in meta["pairs"].items():
        images = [packet / label / filename for filename in ("target.png", "draft.png")]
        if list(map(_sha, images)) != info["image_sha256"]:
            raise ValueError(f"A packet image changed: {label}")
        entries = [s.entries[label] for s in pair]
        queries = [e.query for e in entries]
        measured = []
        a, b = queries
        if a is not None and b is not None and a.target_outline and b.target_outline and a.draft_outline and b.draft_outline:
            measured = [_overlap(a.target_outline, b.target_outline), _overlap(a.draft_outline, b.draft_outline)]
        agreed = bool(measured) and min(measured) >= _MIN_AGREEMENT
        row = {"card": label, "control": info["expected_control"], "submitted": [q is not None for q in queries],
               "abstentions": [e.abstention for e in entries], "target_draft_agreement_iou": measured, "agreed": agreed}
        agreement.append(row)
        staged.append((row, images, queries))
    _save(output / "agreement-freeze.json", {"threshold": _MIN_AGREEMENT, "rows": agreement})
    reports = []
    for row, images, queries in staged:
        label = row["card"]
        measurements = [None if query is None else check_footprint(query, images[0], images[1], output / f"{label}-{i}.png")
                        for i, query in enumerate(queries, 1)]
        verdicts = [m["verdict"] if m is not None else "abstained" for m in measurements]
        reports.append({**row, "verifier": measurements, "verdicts": verdicts,
                        "reproducible_contradiction": row["agreed"] and verdicts == ["contradicted"] * 2})
    controls = [r for r in reports if r["control"] is not None]
    cases = [r for r in reports if r["control"] is None]
    summary = {"eligible_pairs": len(cases), "agreed_pairs": sum(r["agreed"] for r in cases),
               "both_traced": sum(all(r["submitted"]) for r in cases),
               "both_edge_supported": sum(all(m and m["shape_iou"] is not None for m in r["verifier"]) for r in cases),
               "controls_pass": len(controls) == 2 and all(r["agreed"] and r["verdicts"] == [r["control"]] * 2 for r in controls),
               "verdict_counts": dict(Counter(v for r in cases for v in r["verdicts"])),
               "reproducible_contradictions": sum(r["reproducible_contradiction"] for r in cases)}
    _save(output / "report.json", {"summary": summary, "rows": reports})
    print(json.dumps(summary))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name, args in (("prepare", ("runs", "output")), ("review", ("packet", "first", "second", "output"))):
        sub = commands.add_parser(name)
        for arg in args:
            sub.add_argument(arg, type=Path)
    values = parser.parse_args()
    if values.command == "prepare":
        prepare(values.runs, values.output)
    else:
        review(values.packet, values.first, values.second, values.output)


if __name__ == "__main__":
    main()
