import io
import json
import struct
from collections import Counter
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient
from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport
from httpx import ASGITransport, AsyncClient

from app.server import create_app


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
    ("make a 40 mm wide right-angle mounting bracket", "mounting-bracket", "width", 40, 0),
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
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as http:
                assert (await http.get(revised["files"]["glb"])).status_code == 200
            assert revised["dimensions"][1] == 30

    asyncio.run(workflow())
