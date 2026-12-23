import json
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock
from typing import Annotated
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from pydantic import UUID4, BaseModel, ConfigDict, Field, FiniteFloat, StringConstraints
from starlette.concurrency import run_in_threadpool

from .designs import DESIGNS, parameters_for, parse_prompt
from .geometry import FILE_TYPES, export_design

LOG = logging.getLogger(__name__)
Prompt = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=600)]


class PromptRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    prompt: Prompt
    revision: UUID4 | None = None


class EditRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    parameters: Annotated[dict[str, FiniteFloat], Field(min_length=1, max_length=8)]


class Revisions:
    def __init__(self, directory: Path, limit: int):
        self.directory = directory
        self.limit = limit
        self.build_lock = Lock()

    def get(self, revision: UUID4) -> dict:
        try:
            return json.loads((self.directory / str(revision) / "revision.json").read_bytes())
        except FileNotFoundError as e:
            raise HTTPException(404, "Model revision not found.") from e

    def build(self, kind: str, changes: dict[str, float], parent: dict | None = None) -> dict:
        prior = {p["key"]: p["value"] for p in parent["parameters"]} if parent and parent["kind"] == kind else None
        try:
            parameters = parameters_for(kind, changes, prior)
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        if parameters == prior:
            return parent
        if not self.build_lock.acquire(blocking=False):
            raise HTTPException(429, "Another model is generating. Try again when it finishes.", headers={"Retry-After": "1"})
        try:
            if sum(p.is_dir() for p in self.directory.iterdir() if not p.name.startswith(".")) >= self.limit:
                raise HTTPException(507, "Model storage is full. Ask the administrator to archive old revisions.")
            design = DESIGNS[kind]
            revision = str(uuid4())
            with TemporaryDirectory(prefix=".build-", dir=self.directory) as path:
                # Rename a child so TemporaryDirectory still owns its cleanup root.
                staging = Path(path) / "revision"
                staging.mkdir()
                try:
                    geometry = export_design(staging, kind, design.name, parameters)
                except ValueError as e:
                    raise HTTPException(422, str(e)) from e
                model = {
                    "revision": revision, "kind": kind, "name": design.name, "summary": design.summary,
                    "parameters": [p.describe(parameters[p.key]) for p in design.parameters],
                    "files": {ext: f"/api/design/{revision}/files/{ext}" for ext in FILE_TYPES},
                    **geometry,
                }
                (staging / "revision.json").write_text(json.dumps(model, allow_nan=False), encoding="utf-8")
                staging.rename(self.directory / revision)
            return model
        except OSError as e:
            LOG.exception("Unable to write model files")
            raise HTTPException(507, "Unable to save the model to artifact storage.") from e
        except RuntimeError as e:
            LOG.exception("CAD export failed")
            raise HTTPException(500, "The CAD engine could not export this model.") from e
        finally:
            self.build_lock.release()


def create_app(data_dir: Path, static_dir: Path, revision_limit: int = 1024) -> FastAPI:
    revisions = Revisions(data_dir, revision_limit)
    mcp = FastMCP("Open3DModeling")

    def examples() -> list[dict[str, str]]:
        return [{"id": key, "name": design.name, "prompt": design.prompt} for key, design in DESIGNS.items()]

    def create_model(request: PromptRequest) -> dict:
        parent = revisions.get(request.revision) if request.revision else None
        try:
            kind, changes = parse_prompt(request.prompt, parent["kind"] if parent else None)
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        return revisions.build(kind, changes, parent)

    def edit_model(revision: UUID4, request: EditRequest) -> dict:
        parent = revisions.get(revision)
        return revisions.build(parent["kind"], request.parameters, parent)

    @mcp.tool
    def list_examples() -> list[dict[str, str]]:
        """List the supported part families and natural-language example prompts."""
        return examples()

    @mcp.tool
    async def generate_model(prompt: Prompt, revision: UUID4 | None = None) -> dict:
        """Generate printable CAD from a supported prompt; optionally refine an existing revision."""
        try:
            return await run_in_threadpool(create_model, PromptRequest(prompt=prompt, revision=revision))
        except HTTPException as e:
            raise ToolError(e.detail) from e

    @mcp.tool
    async def update_parameters(revision: UUID4, parameters: Annotated[dict[str, FiniteFloat], Field(min_length=1, max_length=8)]) -> dict:
        """Update named dimensions (mm) on an existing revision. Returns a new revision and export URLs."""
        try:
            return await run_in_threadpool(edit_model, revision, EditRequest(parameters=parameters))
        except HTTPException as e:
            raise ToolError(e.detail) from e

    mcp_app = mcp.http_app(path="/mcp", stateless_http=True, json_response=True)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        data_dir.mkdir(parents=True, exist_ok=True)
        async with mcp_app.lifespan(app):
            yield

    api = FastAPI(title="Open3DModeling", lifespan=lifespan)

    @api.get("/healthz", include_in_schema=False)
    def health() -> dict[str, str]:
        return {"status": "ok"}

    api.add_api_route("/api/examples", examples, methods=["GET"])
    api.add_api_route("/api/design", create_model, methods=["POST"], status_code=201)
    api.add_api_route("/api/design/{revision}", revisions.get, methods=["GET"])
    api.add_api_route("/api/design/{revision}", edit_model, methods=["PATCH"])

    @api.get("/api/design/{revision}/files/{extension}", response_class=FileResponse)
    def artifact(revision: UUID4, extension: str) -> Response:
        media_type = FILE_TYPES.get(extension)
        resource = data_dir / str(revision) / f"model.{extension}"
        if media_type is None or not resource.is_file():
            raise HTTPException(404, "Artifact not found.")
        filename = None if extension == "glb" else f"{revisions.get(revision)['kind']}.{extension}"
        return FileResponse(resource, filename=filename, media_type=media_type, headers={"Cache-Control": "private, immutable, max-age=86400"})

    api.router.routes.extend(mcp_app.routes)
    api.mount("/", StaticFiles(directory=static_dir, html=True, check_dir=False), name="studio")
    return api


app = create_app(
    Path(os.getenv("OPEN3D_DATA", "data")),
    Path(os.getenv("OPEN3D_STATIC", "web/dist")),
    int(os.getenv("OPEN3D_MAX_REVISIONS", "1024")),
)
