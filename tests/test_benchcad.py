import base64
import io
import json
from pathlib import Path

import httpx
import pytest
from PIL import Image

from benchmarks.benchcad import DEFAULT_MODEL, BenchCAD, Case, run_case


def box_plan(size, origin=(0, 0, 0)):
    return {"recipe": None, "clarification": "", "plan": {"name": "Solid", "fixture": None,
            "operations": [{"mode": "add", "shape": "box", "origin": origin, "size": size}]}}


@pytest.mark.parametrize("task,first,one_shot", [
    ("T3", box_plan((10, 8, 6)), False),
    ("T1", box_plan((10, 8, 6), origin=(301, 0, 0)), False),
    ("T3", box_plan((10, 8, 6)), True),
])
def test_paired_trials_send_kernel_evidence_only_to_the_feedback_branch(tmp_path, task, first, one_shot):
    source = tmp_path / "input.png"
    Image.new("RGB", (40, 40), "white").save(source)
    reference = tmp_path / "gt"
    reference.mkdir()
    (reference / "secret.step").write_text("REFERENCE_ONLY_SENTINEL")
    sent = []
    scored = []
    responses = iter((first, box_plan((11, 8, 6)), box_plan((12, 8, 6))))

    def reply(request):
        payload = json.loads(request.content)
        assert payload["model"] == "anthropic/claude-sonnet-5.5"
        assert "REFERENCE_ONLY_SENTINEL" not in request.content.decode()
        assert "secret.step" not in request.content.decode()
        sent.append(payload["messages"][-1]["content"])
        return httpx.Response(200, json={"choices": [{"finish_reason": "stop", "message": {
            "content": json.dumps(next(responses)),
        }}]})

    class Scorer(BenchCAD):
        def stage(self, case: Case, directory: Path) -> list[Path]:
            return [source]

        def score(self, case: Case, step: Path, *, shape_only: bool = False) -> dict:
            assert len(sent) == (1 if one_shot else 3), "all candidates must freeze before grading"
            assert step.read_bytes().startswith(b"ISO-10303-21;")
            scored.append(step.parent.name)
            return {"score": 0.6}

    with httpx.Client(transport=httpx.MockTransport(reply)) as client:
        rows = run_case(Case(tmp_path, task, "Model the image"), Scorer(tmp_path, Path("unused")),
                        client, "test-key", DEFAULT_MODEL, one_shot)

    assert len(sent) == (1 if one_shot else 3)
    if one_shot:
        assert scored == ["one-shot"]
        assert [row["trial"] for row in rows] == ["one-shot"]
        return

    assert [row["trial"] for row in rows] == ["one-shot", "second-look", "cad-feedback"]
    assert [row["calls"] for row in rows] == [1, 2, 2]
    assert "Kernel feedback" not in sent[1][0]["text"]
    assert sent[2][0]["text"].startswith(sent[1][0]["text"])
    assert rows[-1]["bounding_box_mm"] == [12, 8, 6]
    if task == "T3":
        assert scored == ["one-shot", "second-look", "cad-feedback"]
        assert '"bounding_box_mm": [10.0, 8.0, 6.0]' in sent[2][0]["text"]
        assert len(sent[2]) == len(sent[1]) + 1
        image = sent[2][-1]["image_url"]["url"].split(",", 1)[1]
        draft = Image.open(io.BytesIO(base64.b64decode(image)))
        assert draft.getpixel((160, 160)) != (255, 255, 255)
    else:
        assert scored == ["second-look", "cad-feedback"]
        assert rows[0]["score"] == 0.0 and not rows[0]["valid_step"]
        assert '"failure": "schema"' in sent[2][0]["text"]
        assert '"failure": "schema"' not in sent[1][0]["text"]
        assert len(sent[2]) == len(sent[1])


@pytest.fixture
def experiment_case(tmp_path):
    def run(task, responses):
        source = tmp_path / "input.png"
        Image.new("RGB", (40, 40), "white").save(source)
        reference = tmp_path / "gt"
        reference.mkdir()
        (reference / "secret.step").write_text("REFERENCE_ONLY_SENTINEL")
        artifacts = tmp_path / "run"
        bundle = artifacts / task / tmp_path.name
        requests = []
        snapshots = []

        def reply(request):
            index = len(requests)
            assert index < len(responses), "request budget exceeded"
            payload = json.loads(request.content)
            assert payload["model"] == DEFAULT_MODEL
            assert payload["max_tokens"] == 3200
            assert payload["provider"] == {"require_parameters": True, "only": ["test-route"], "allow_fallbacks": False}
            assert "REFERENCE_ONLY_SENTINEL" not in request.content.decode()
            assert "secret.step" not in request.content.decode()
            assert "test-key" not in request.content.decode()
            requests.append(payload["messages"][-1]["content"])
            finish, content = responses[index]
            return httpx.Response(200, json={"provider": "Test Backend", "usage": {"cost": (index + 1) / 100},
                "choices": [{"finish_reason": finish, "message": {"content": json.dumps(content)}}]})

        class Scorer(BenchCAD):
            def stage(self, case: Case, directory: Path) -> list[Path]:
                return [source]

            def score(self, case: Case, step: Path, *, shape_only: bool = False) -> dict:
                assert len(requests) == len(responses), "all requests must finish before scoring"
                manifest = (bundle / "freeze.json").read_bytes()
                frozen_steps = {bundle / entry["selected_step"] for entry in json.loads(manifest)["trials"]
                                if entry["selected_step"] is not None}
                assert all(path.is_file() for path in frozen_steps)
                assert step in frozen_steps
                assert step.read_bytes().startswith(b"ISO-10303-21;")
                snapshots.append(manifest)
                return {"score": 0.6}

        with httpx.Client(transport=httpx.MockTransport(reply)) as client:
            rows = run_case(Case(tmp_path, task, "Model the image"), Scorer(tmp_path, Path("unused")),
                            client, "test-key", DEFAULT_MODEL, False, experiment=True, artifacts=artifacts,
                            provider="test-route", max_tokens=3200)
        assert len(requests) == len(responses)
        assert snapshots
        frozen = (bundle / "freeze.json").read_bytes()
        assert all(snapshot == frozen for snapshot in snapshots)
        return {row["trial"]: row for row in rows}, requests, bundle
    return run


def decision(action, rationale="inspect_geometry"):
    return {"action": action, "tile_index": None, "rationale": rationale}


def test_t3_experiment_isolates_evidence_and_keeps_a_on_failed_routed_repair(experiment_case):
    draft = box_plan((10, 8, 6))
    revised = box_plan((12, 8, 6))
    invalid = box_plan((15, 8, 6), origin=(301, 0, 0))
    rows, requests, bundle = experiment_case("T3", [("stop", value) for value in (
        draft, revised, revised, revised, revised, revised,
        decision("render_draft"), revised, decision("measure_draft"), invalid,
    )])
    assert set(rows) == {"one-shot", "second-look", "measurements-only", "render-only", "cad-feedback",
                         "camera-check", "fixed-policy", "routed-policy"}
    plain, measure, render, both = requests[1:5]
    assert plain[1:] == measure[1:] == render[1:-1] == both[1:-1] == requests[0][1:]
    assert render[-1] == both[-1]
    assert render[-1] not in requests[0][1:]
    for content in (plain, render):
        assert "bounding-box extents" not in content[0]["text"]
    for content in (measure, both):
        assert "bounding-box extents" in content[0]["text"]
    assert rows["fixed-policy"]["bounding_box_mm"] == [12, 8, 6]
    assert rows["routed-policy"]["valid_step"]
    assert rows["routed-policy"]["bounding_box_mm"] == [10, 8, 6]
    assert rows["routed-policy"]["score"] == 0.6

    first_id, = rows["one-shot"]["call_ids"]
    for trial, row in rows.items():
        assert row["call_ids"][0] == first_id
        assert len(set(row["call_ids"])) == row["calls"] == {"one-shot": 1, "fixed-policy": 3,
                                                            "routed-policy": 3}.get(trial, 2)
    assert len({call_id for row in rows.values() for call_id in row["call_ids"]}) == 10
    assert rows["routed-policy"]["cost_usd"] == pytest.approx(0.20)
    assert (bundle / "one-shot" / "plan.json").is_file()
    assert (bundle / "one-shot" / "model.step").is_file()
    assert (bundle / "routed-policy-repair" / "status.json").is_file()
    assert not (bundle / "routed-policy-repair" / "model.step").exists()
    frozen = {entry["trial"]: entry for entry in json.loads((bundle / "freeze.json").read_bytes())["trials"]}
    assert frozen["routed-policy"]["selected_step"] == frozen["one-shot"]["selected_step"] == "one-shot/model.step"
    assert frozen["routed-policy"]["selected_call_id"] == first_id
    assert frozen["routed-policy"]["call_ids"] == rows["routed-policy"]["call_ids"]
    call = bundle / "calls" / "one-shot"
    recorded = json.loads((call / "reply.json").read_text())
    assert recorded["provider"] == "Test Backend"
    assert recorded["finish_reason"] == "stop"
    assert recorded["call_id"] == first_id
    assert json.loads((call / "raw.txt").read_text())["plan"]["name"] == "Solid"
    initial_request = json.loads((call / "request.json").read_text())
    review_request = json.loads((bundle / "calls" / "second-look" / "request.json").read_text())
    assert initial_request["provider"] == "test-route"
    assert initial_request["max_tokens"] == 3200
    assert initial_request["request_sha256"] != review_request["request_sha256"]


@pytest.mark.parametrize("finish,failure", [("length", "termination"), ("stop", "schema")])
def test_failed_t1_separates_plain_retry_from_diagnostic_evidence(experiment_case, finish, failure):
    revised = box_plan((12, 8, 6))
    rows, requests, bundle = experiment_case("T1", [
        (finish, box_plan((10, 8, 6), origin=(301, 0, 0))),
        ("stop", revised), ("stop", revised),
        ("stop", decision("repair_schema", "recover_output")), ("stop", revised),
        ("stop", decision("repair_schema", "recover_output")), ("stop", revised),
    ])
    first = rows["one-shot"]
    assert not first["valid_step"] and first["failure"] == failure
    assert first["finish_reasons"] == [finish]
    plain, diagnostic = requests[1:3]
    assert plain[1:] == diagnostic[1:] == requests[0][1:]
    assert failure not in plain[0]["text"]
    assert '"stage"' in diagnostic[0]["text"]
    assert '"code"' in diagnostic[0]["text"] and f'"{failure}"' in diagnostic[0]["text"]
    if finish == "length":
        assert "length" in diagnostic[0]["text"]
    assert "bounding-box extents" not in diagnostic[0]["text"]
    assert rows["failure-diagnostic"]["valid_step"]
    saved = json.loads((bundle / "calls" / "one-shot" / "reply.json").read_text())
    assert saved["finish_reason"] == finish


def test_report_deduplicates_actual_calls_and_preserves_unknown_cost(tmp_path, capsys):
    from benchmarks.report import main

    path = tmp_path / "results.jsonl"
    rows = []
    for case, routed, cost in (("a", 0.75, 0.03), ("b", 0.5, None)):
        for trial, score, extras in (("one-shot", 0.25, []), ("fixed-policy", 0.5, [("fixed", 0.02)]),
                                      ("routed-policy", routed, [("routed", cost)])):
            calls = [("first", 0.01), *extras]
            rows.append({"task": "T1", "case": case, "trial": trial, "score": score, "valid_step": True,
                         "calls": len(calls), "call_ids": [f"{case}-{call}" for call, _ in calls],
                         "usage": [{"cost": value} if value is not None else {} for _, value in calls]})
    path.write_text("\n".join(map(json.dumps, rows)) + "\n")
    main([str(path)])
    report = json.loads(capsys.readouterr().out)
    spend = report["actual_spend"]
    assert spend["known_usd"] == pytest.approx(0.09)
    assert spend["known_calls"] == 5 and spend["unknown_calls"] == 1
    assert spend["total_usd"] is None
    paired = report["tasks"]["T1"]["fixed_vs_routed"]
    assert paired["paired_cases"] == 2
    assert paired["mean_delta"] == pytest.approx(0.125)
    assert (paired["wins"], paired["ties"], paired["losses"]) == (1, 1, 0)
    assert paired["bootstrap_95_ci"] == pytest.approx([0.0, 0.25])


def test_non_part_task_is_excluded(tmp_path: Path):
    (tmp_path / "case.json").write_text(json.dumps({"env": "t2_realparts2assembly"}))
    with pytest.raises(ValueError, match="only T1 and T3"):
        Case.load(tmp_path)
