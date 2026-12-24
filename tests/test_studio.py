import io
import json
import struct
from collections import Counter
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient
from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport
from httpx import ASGITransport, AsyncClient, MockTransport, ReadTimeout, Response

from app.openrouter import DEFAULT_MODEL, OpenRouter
from app.server import configured_planner, create_app


@pytest.fixture
def api(tmp_path):
    with TestClient(create_app(tmp_path / "models", tmp_path)) as client:
        yield client


def make(api, prompt, **fields):
    result = api.post("/api/design", json={"prompt": prompt, **fields})
    assert result.status_code == 201, result.text
    return result.json()


def dimensions(model):
    return {p["key"]: p["value"] for p in model["parameters"]}


def glb_nodes(raw):
    header, version, length, json_length, kind = struct.unpack_from("<4sIII4s", raw)
    assert (header, version, length, kind) == (b"glTF", 2, len(raw), b"JSON")
    return json.loads(raw[20:20 + json_length])["nodes"]


def closed_mesh_extents(raw):
    count, = struct.unpack_from("<I", raw, offset=80)
    assert count > 0 and len(raw) == 84 + 50 * count
    edges = Counter()
    vertices = set()
    for *normal, x, y, z, ax, ay, az, bx, by, bz, attr in struct.iter_unpack("<12fH", raw[84:]):
        a, b, c = (x, y, z), (ax, ay, az), (bx, by, bz)
        vertices.update([a, b, c])
        for start, end in [(a, b), (b, c), (c, a)]:
            edges[tuple(sorted((start, end)))] += 1
    assert set(edges.values()) == {2}, "STL must be closed and have no non-manifold edges"
    return [max(values) - min(values) for values in zip(*vertices, strict=True)]


@pytest.mark.parametrize("prompt,kind,param,value,refs", [
    ("build a drywall patch clip", "drywall-clip", "board", 12.7, 2),
    ("make a cable clip for an 8 mm cable", "cable-clip", "diameter", 8, 1),
    ("make a 40 mm wide right-angle mounting bracket", "mounting-bracket", "width", 40, 1),
])
def test_prompt_to_manifold_print_exports(api, prompt, kind, param, value, refs):
    model = make(api, prompt)
    assert model["kind"] == kind and dimensions(model)[param] == value
    assert sum(p["reference"] for p in model["parts"]) == refs
    files = {ext: api.get(url) for ext, url in model["files"].items()}
    assert set(files) == {"glb", "step", "3mf", "stl"}
    assert all(f.status_code == 200 for f in files.values())
    names = {node.get("name") for node in glb_nodes(files["glb"].content)}
    assert {part["name"] for part in model["parts"]} <= names
    scene = model["scene"]
    assert scene["part"] in names and any(scene["approach"])
    if kind == "cable-clip":
        assert scene["approach"] == pytest.approx([14.8, 0, 0])
        assert (1 - scene["limit"]) * scene["approach"][0] == pytest.approx(9.47, abs=.05)
    else:
        assert scene["limit"] == 1
    assert files["step"].content.startswith(b"ISO-10303-21;")
    assert f'filename="{kind}.stl"' in files["stl"].headers["content-disposition"]
    assert closed_mesh_extents(files["stl"].content) == pytest.approx(model["dimensions"], abs=.04)
    with ZipFile(io.BytesIO(files["3mf"].content)) as package:
        printable = package.read("3D/3dmodel.model")
    assert b'unit="millimeter"' in printable and printable.count(b"<mesh>") == 1


def test_revisions_are_immutable_and_accept_follow_ups(api):
    original = make(api, "make a drywall patch clip for 5/8 inch drywall")
    assert dimensions(original)["board"] == 15.875
    assert make(api, "set clip width to 22 mm", revision=original["revision"]) == original
    wider = make(api, "set clip width to 28 mm", revision=original["revision"])
    assert wider["dimensions"][1] == 28 and dimensions(wider)["board"] == 15.875
    result = api.patch(f'/api/design/{wider["revision"]}', json={"parameters": {"clearance": 1}})
    assert result.status_code == 200, result.text
    updated = result.json()
    assert updated["dimensions"][2] > wider["dimensions"][2]
    assert updated["revision"] != wider["revision"] != original["revision"]
    assert api.get(f'/api/design/{original["revision"]}').json() == original
    assert api.get(original["files"]["step"]).content != api.get(updated["files"]["step"]).content


def test_rejects_bad_requests_without_publishing_a_revision(api):
    assert api.get("/api/prompt-engine").json() == {"provider": "recipes"}
    offline = {"backend": "recipes", "models": [], "defaults": {}}
    assert api.get("/api/models").json() == offline
    assert api.get("/api/models?provider=openrouter").json() == offline
    response = api.post("/api/design", json={"prompt": "Build a drywall patch clip", "model": DEFAULT_MODEL})
    assert response.status_code == 503 and "built-in recipe" in response.json()["detail"]
    for prompt in ["build a mailbox", "build a drywall patch clip, 100 mm wide", "make a cable clip with 1/0 inch cable", "build a cable clip for a 9 mm object"]:
        result = api.post("/api/design", json={"prompt": prompt})
        assert result.status_code == 422, result.text
    model = make(api, "build a drywall patch clip")
    result = api.patch(f'/api/design/{model["revision"]}', json={"parameters": {"angle": 30}})
    assert result.status_code == 422 and "Unknown parameter" in result.json()["detail"]
    assert api.get(model["files"]["glb"].replace("/glb", "/revision.json")).status_code == 404


def test_mcp_uses_same_revision_store(tmp_path):
    import asyncio

    app = create_app(tmp_path / "models", tmp_path)

    async def workflow():
        transport = StreamableHttpTransport(
            "http://testserver/mcp",
            httpx_client_factory=lambda **kw: AsyncClient(transport=ASGITransport(app=app), **kw),
        )
        async with app.router.lifespan_context(app), Client(transport) as client:
            examples = await client.call_tool("list_examples")
            assert {example["id"] for example in examples.structured_content["result"]} == {"drywall-clip", "cable-clip", "mounting-bracket"}
            model = (await client.call_tool("generate_model", {"prompt": "build a drywall patch clip"})).structured_content
            revised = (await client.call_tool("update_parameters", {"revision": model["revision"], "parameters": {"width": 30}})).structured_content
            built = (await client.call_tool("build_cad_plan", {"plan": pen_holder()})).structured_content
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as http:
                assert (await http.get(revised["files"]["glb"])).status_code == 200
                assert (await http.get(built["files"]["step"])).content.startswith(b"ISO-10303-21;")
                assert (await http.get(f'/api/design/{built["revision"]}')).json()["name"] == "Three-pen holder"
            assert revised["dimensions"][1] == 30

    asyncio.run(workflow())


def box(origin, size, mode="add"):
    return {"mode": mode, "shape": "box", "origin": origin, "size": size}


def pen_holder(height=30):
    return {
        "name": "Three-pen holder", "fixture": None,
        "operations": [box([0, 0, 0], [72, 26, height]), *[
            {"mode": "cut", "shape": "cylinder_z", "origin": [x, 7, 3], "size": [12, 12, height]}
            for x in (7, 30, 53)
        ]],
    }


def test_custom_plan_fit_uses_printable_solid_and_fixed_reference(api):
    plan = {
        "name": "Test block", "operations": [box([0, 0, 0], [20, 10, 4])],
        "fixture": {"name": "Counter", "operations": [box([-8, -8, 0], [36, 36, 3])], "approach": [0, 0, 10]},
    }
    response = api.post("/api/plan", json=plan)
    assert response.status_code == 201, response.text
    model = response.json()
    assert model["scene"]["part"] == plan["name"]
    assert model["scene"]["approach"] == [0, 10, 0]
    assert model["scene"]["limit"] == pytest.approx(.7, abs=.001)
    assert {"Test block", "Counter"} <= {p.get("name") for p in glb_nodes(api.get(model["files"]["glb"]).content)}
    assert closed_mesh_extents(api.get(model["files"]["stl"]).content) == pytest.approx([20, 10, 4])


def test_invalid_custom_plan_does_not_publish(api, tmp_path):
    plan = pen_holder()
    for operations in [
        [box([0, 0, 0], [1, 1, 1], "cut")],
        [box([0, 0, 0], [4, 4, 4]), box([-1, -1, -1], [6, 6, 6], "cut")],
        [box([0, 0, 0], [1, 1, 1]), box([5, 5, 5], [1, 1, 1])],
        [box([0, 0, 0], [301, 1, 1])],
        [box([290, 0, 0], [30, 1, 1])],
        [box([0, 0, 0], [1, 1, 1]) | {"script": "arbitrary text"}],
    ]:
        response = api.post("/api/plan", json=plan | {"operations": operations})
        assert response.status_code == 422, response.text
    assert not list((tmp_path / "models").iterdir())


def model_output(*, recipe=None, plan=None, clarification=""):
    return Response(200, json={"choices": [{
        "finish_reason": "stop", "message": {"content": json.dumps({
            "recipe": recipe, "plan": plan, "clarification": clarification,
        })},
    }]})


def test_openrouter_model_configuration(monkeypatch, tmp_path):
    monkeypatch.setenv("OPENROUTER_API_KEY", "  test-key  ")
    for name in ("OPEN3D_PROMPT_MODEL", "OPEN3D_DESIGN_MODEL", "OPEN3D_SANDBOX_MODEL", "OPEN3D_ALLOWED_MODELS"):
        monkeypatch.delenv(name, raising=False)
    planner = configured_planner()
    assert planner.model == planner.sandbox_model == DEFAULT_MODEL

    monkeypatch.setenv("OPEN3D_PROMPT_MODEL", " openai/legacy ")
    monkeypatch.setenv("OPEN3D_DESIGN_MODEL", "anthropic/designer")
    monkeypatch.setenv("OPEN3D_ALLOWED_MODELS", " google/alternate:free, anthropic/designer, , openai/legacy ")
    planner = configured_planner()
    with TestClient(create_app(tmp_path / "models", tmp_path, planner=planner)) as api:
        model_list = [
            {"id": "anthropic/designer", "provider": "anthropic"},
            {"id": "openai/legacy", "provider": "openai"},
            {"id": "google/alternate:free", "provider": "google"},
        ]
        catalog = {"backend": "openrouter", "models": model_list,
                   "defaults": {"design": "anthropic/designer", "sandbox": "openai/legacy"}}
        assert api.get("/api/models").json() == catalog
        assert api.get("/api/models?provider=openrouter").json() == catalog
        assert api.get("/api/models?provider=anthropic").json() == {**catalog, "models": model_list[:1]}
        assert api.get("/api/models?provider=unknown").json() == {**catalog, "models": []}

    monkeypatch.setenv("OPEN3D_SANDBOX_MODEL", "openai/fit")
    assert configured_planner().sandbox_model == "openai/fit"
    monkeypatch.setenv("OPEN3D_ALLOWED_MODELS", "google/test-key")
    with pytest.raises(ValueError, match="Invalid OpenRouter model configuration") as error:
        configured_planner()
    assert "test-key" not in str(error.value)
    monkeypatch.setenv("OPEN3D_ALLOWED_MODELS", "missing-publisher")
    with pytest.raises(ValueError, match="Invalid OpenRouter model configuration"):
        configured_planner()
    monkeypatch.delenv("OPENROUTER_API_KEY")
    assert configured_planner() is None


def test_openrouter_builds_novel_parts_and_revises_them(tmp_path):
    requests = []

    def reply(request):
        assert request.url.host == "openrouter.ai"
        assert request.headers["authorization"] == "Bearer test-key"
        body = json.loads(request.content)
        assert body["model"] == DEFAULT_MODEL
        assert body["response_format"]["json_schema"]["strict"] and body["provider"]["require_parameters"]
        assert not {"tools", "tool_choice"} & body.keys()
        user = json.loads(body["messages"][-1]["content"])
        requests.append(user)
        if user["request"] == "use five-eighths-inch wallboard":
            return model_output(recipe={"kind": "drywall-clip", "changes": [{"key": "board", "value": 15.875}]})
        if user["current_design"]:
            return model_output(plan=pen_holder(35))
        return model_output(plan=pen_holder())

    planner = OpenRouter("test-key", DEFAULT_MODEL, transport=MockTransport(reply))
    with TestClient(create_app(tmp_path / "models", tmp_path, planner=planner)) as api:
        assert api.get("/api/prompt-engine").json() == {"provider": "openrouter", "model": DEFAULT_MODEL}
        local = make(api, "Build a drywall patch clip")
        assert local["kind"] == "drywall-clip" and not requests
        recipe = make(api, "use five-eighths-inch wallboard", revision=local["revision"])
        assert dimensions(recipe)["board"] == 15.875 and recipe["revision"] != local["revision"]
        model = make(api, "Make me a holder for three pens")
        assert model["kind"] == "custom"
        assert closed_mesh_extents(api.get(model["files"]["stl"]).content) == pytest.approx([72, 26, 30])
        updated = make(api, "Make it five millimeters taller", revision=model["revision"])
        assert updated["dimensions"] == [72, 26, 35]
        assert requests[-1]["current_design"]["plan"] == pen_holder()
        assert api.get(f'/api/design/{model["revision"]}').json() == model
        assert api.patch(f'/api/design/{model["revision"]}', json={"parameters": {"width": 30}}).status_code == 422


def test_unsupported_moving_assembly_returns_the_model_explanation(tmp_path):
    prompt = "a small robotic arm that fits on a desk with 6 DOF"
    clarification = (
        "A working six-axis arm needs several separate links and rotary joints. The studio currently exports one "
        "connected solid at a time, so a single export would freeze all six axes rather than model their motion. "
        "I can start with one printable component: would you like the desk base, a link, or the end-effector mount?"
    )
    assert len(clarification) > 280  # The former limit rejected this otherwise valid response.

    def reply(request):
        user = json.loads(json.loads(request.content)["messages"][-1]["content"])
        assert user == {"request": prompt, "current_design": None}
        return model_output(clarification=clarification)

    planner = OpenRouter("test-key", DEFAULT_MODEL, transport=MockTransport(reply))
    with TestClient(create_app(tmp_path / "models", tmp_path, planner=planner)) as api:
        response = api.post("/api/design", json={"prompt": prompt})
        assert response.status_code == 422
        assert response.json()["detail"] == clarification
        assert not list((tmp_path / "models").iterdir())


def test_sandbox_without_provider_stays_manual(api):
    part = api.post("/api/plan", json=pen_holder()).json()
    for payload in ({}, {"model": DEFAULT_MODEL}):
        response = api.post(f'/api/design/{part["revision"]}/sandbox', json=payload)
        assert response.status_code == 503 and "manually" in response.json()["detail"]


def test_model_selection_respects_the_allowlist_for_both_roles(tmp_path):
    calls = []
    sandbox_default = "google/fit"
    override = "openai/alternative"
    scene = {"title": "Fit", "instructions": "Try the peg.", "props": [
        {"shape": "peg", "position": [.5, .5], "size": [2, 2, 4]},
    ]}

    def reply(request):
        body = json.loads(request.content)
        stage = body["response_format"]["json_schema"]["name"]
        calls.append((stage, body["model"]))
        if stage == "cad_proposal":
            return model_output(clarification="What size should it be?")
        return Response(200, json={"choices": [{"finish_reason": "stop", "message": {"content": json.dumps(scene)}}]})

    planner = OpenRouter("test-key", DEFAULT_MODEL, sandbox_model=sandbox_default,
                         allowed_models=(override,), transport=MockTransport(reply))
    with TestClient(create_app(tmp_path / "models", tmp_path, planner=planner)) as api:
        starter = "Build a drywall patch clip"
        part = make(api, starter)
        sandbox = f'/api/design/{part["revision"]}/sandbox'
        for path, payload in (("/api/design", {"prompt": starter}), (sandbox, {})):
            blocked = api.post(path, json={**payload, "model": "openai/unauthorized"})
            assert blocked.status_code == 422 and "Choose a listed model" in blocked.json()["detail"]
            assert "openai/unauthorized" not in blocked.text
        assert not calls

        design = api.post("/api/design", json={"prompt": "Make me a holder for three pens"})
        assert design.status_code == 422 and "What size" in design.json()["detail"]
        design = api.post("/api/design", json={"prompt": starter, "model": override})
        assert design.status_code == 422 and "What size" in design.json()["detail"]
        for payload in ({}, {"model": override}):
            response = api.post(sandbox, json=payload)
            assert response.status_code == 200 and response.json() == scene
        assert calls == [("cad_proposal", DEFAULT_MODEL), ("cad_proposal", override),
                         ("sandbox_scene", sandbox_default), ("sandbox_scene", override)]


@pytest.mark.parametrize("variant", ["valid", "invalid_position", "invalid_shape", "too_large", "unexpected_code", "truncated"])
def test_openrouter_sandbox_uses_saved_geometry_without_publishing_a_revision(tmp_path, variant):
    prop = {"shape": "peg", "position": [.18, .5], "size": [11, 11, 40]}
    if variant == "invalid_position":
        prop["position"] = [-.1, .5]
    if variant == "invalid_shape":
        prop["shape"] = "spring"
    if variant == "too_large":
        prop["size"] = [11, 11, 90]
    if variant == "unexpected_code":
        prop["script"] = "console.log('untrusted')"
    expected = {"title": "Pen fit", "instructions": "Try an 11 mm peg in the first hole.", "props": [prop]}
    requests = []

    def reply(request):
        payload = json.loads(request.content)
        assert payload["response_format"]["json_schema"]["name"] == "sandbox_scene"
        assert "tools" not in payload
        requests.append(json.loads(payload["messages"][-1]["content"]))
        finish = "length" if variant == "truncated" else "stop"
        content = '{"title":"partial response"' if variant == "truncated" else json.dumps(expected)
        return Response(200, json={"choices": [{"finish_reason": finish, "message": {"content": content}}]})

    planner = OpenRouter("test-key", DEFAULT_MODEL, transport=MockTransport(reply))
    with TestClient(create_app(tmp_path / "models", tmp_path, planner=planner)) as api:
        part = api.post("/api/plan", json=pen_holder()).json()
        assert not requests
        url = f'/api/design/{part["revision"]}'
        response = api.post(f"{url}/sandbox", json={"goal": "Check whether a pen fits"})
        assert requests[0]["goal"] == "Check whether a pen fits"
        assert requests[0]["design"]["plan"] == pen_holder()
        if variant == "valid":
            assert response.status_code == 200 and response.json() == expected
        elif variant == "truncated":
            assert response.status_code == 502 and "ran out of room for the test scene" in response.json()["detail"]
            assert "partial response" not in response.text
        else:
            assert response.status_code == 502 and "console.log" not in response.text
        assert api.get(url).json() == part
        assert [p.name for p in (tmp_path / "models").iterdir()] == [part["revision"]]


def provider_timeout(request):
    raise ReadTimeout("private detail", request=request)


@pytest.mark.parametrize("reply,status,detail", [
    (lambda _: model_output(clarification="What pen diameter should the holder fit?"), 422, "What pen diameter"),
    (lambda _: model_output(plan=pen_holder() | {"name": ""}), 502, "valid CAD plan"),
    (lambda _: model_output(clarification="a" * 1201), 502, "valid CAD plan"),
    (lambda _: Response(401, text="upstream response body"), 503, "check the model, key, and credits"),
    (provider_timeout, 504, "timed out"),
])
def test_model_errors_are_actionable_and_do_not_create_revisions(tmp_path, reply, status, detail):
    planner = OpenRouter("test-key", DEFAULT_MODEL, transport=MockTransport(reply))
    with TestClient(create_app(tmp_path / "models", tmp_path, planner=planner)) as api:
        response = api.post("/api/design", json={"prompt": "Make me a holder for three pens"})
        assert response.status_code == status and detail in response.json()["detail"]
        assert "private detail" not in response.text and "upstream response body" not in response.text
        assert not list((tmp_path / "models").iterdir())
