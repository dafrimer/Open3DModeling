import json
import logging
import os
from collections.abc import Callable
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
from .openrouter import DEFAULT_MODEL, OpenRouter
from .plans import Plan, export_plan
from .sandbox import SandboxGoal, SandboxScene

LOG = logging.getLogger(__name__)
Prompt = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=600)]


class PromptRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    prompt: Prompt
    revision: UUID4 | None = None
    model: str | None = None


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
        design = DESIGNS[kind]
        return self._publish(
            kind, design.name, design.summary, [p.describe(parameters[p.key]) for p in design.parameters],
            lambda staging: export_design(staging, kind, design.name, parameters),
        )

    def build_plan(self, plan: Plan) -> dict:
        return self._publish(
            "custom", plan.name, "A single printable CAD solid. Revise it by describing the change, then verify the fit on a physical test piece.",
            [], lambda staging: export_plan(staging, plan), plan=plan,
        )

    def _publish(
        self, kind: str, name: str, summary: str, parameters: list[dict], export: Callable[[Path], dict], *, plan: Plan | None = None,
    ) -> dict:
        if not self.build_lock.acquire(blocking=False):
            raise HTTPException(429, "Another model is generating. Try again when it finishes.", headers={"Retry-After": "1"})
        try:
            if sum(p.is_dir() for p in self.directory.iterdir() if not p.name.startswith(".")) >= self.limit:
                raise HTTPException(507, "Model storage is full. Ask the administrator to archive old revisions.")
            revision = str(uuid4())
            with TemporaryDirectory(prefix=".build-", dir=self.directory) as path:
                # Rename a child so TemporaryDirectory still owns its cleanup root.
                staging = Path(path) / "revision"
                staging.mkdir()
                try:
                    geometry = export(staging)
                except ValueError as e:
                    raise HTTPException(422, str(e)) from e
                model = {
                    "revision": revision, "kind": kind, "name": name, "summary": summary,
                    "parameters": parameters,
                    "files": {ext: f"/api/design/{revision}/files/{ext}" for ext in FILE_TYPES},
                    **geometry,
                }
                if plan is not None:
                    model["plan"] = plan.model_dump()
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


def create_app(data_dir: Path, static_dir: Path, revision_limit: int = 1024, *, planner: OpenRouter | None = None) -> FastAPI:
    revisions = Revisions(data_dir, revision_limit)
    mcp = FastMCP("Open3DModeling")
    starter_prompts = {design.prompt.casefold() for design in DESIGNS.values()}

    def examples() -> list[dict[str, str]]:
        return [{"id": key, "name": design.name, "prompt": design.prompt} for key, design in DESIGNS.items()]

    async def create_model(request: PromptRequest) -> dict:
        if planner is None and request.model is not None:
            raise HTTPException(503, "No prompt model is connected. You can still use a built-in recipe.")
        parent = await run_in_threadpool(revisions.get, request.revision) if request.revision else None
        starter = request.model is None and parent is None and request.prompt.casefold() in starter_prompts
        if planner and not starter:
            proposal = await planner.propose(request.prompt, parent, model=request.model)
            if proposal.plan is not None:
                return await run_in_threadpool(revisions.build_plan, proposal.plan)
            recipe = proposal.recipe
            if recipe is None:
                raise HTTPException(422, proposal.clarification + " Add the missing details to your prompt and resubmit.")
            kind, changes = recipe.kind, {change.key: change.value for change in recipe.changes}
        else:
            previous_kind = parent["kind"] if parent and parent["kind"] in DESIGNS else None
            try:
                kind, changes = parse_prompt(request.prompt, previous_kind)
            except ValueError as e:
                raise HTTPException(422, str(e)) from e
        return await run_in_threadpool(revisions.build, kind, changes, parent)

    def edit_model(revision: UUID4, request: EditRequest) -> dict:
        parent = revisions.get(revision)
        if parent["kind"] == "custom":
            raise HTTPException(422, "Custom plans do not have dimension sliders. Revise the design with a prompt or submit an updated CAD plan.")
        return revisions.build(parent["kind"], request.parameters, parent)

    @mcp.tool
    def list_examples() -> list[dict[str, str]]:
        """List the supported part families and natural-language example prompts."""
        return examples()

    @mcp.tool
    async def generate_model(prompt: Prompt, revision: UUID4 | None = None) -> dict:
        """Generate printable CAD from a prompt; optionally refine an existing revision. Without a configured prompt model, use a listed recipe or build_cad_plan."""
        try:
            return await create_model(PromptRequest(prompt=prompt, revision=revision))
        except HTTPException as e:
            raise ToolError(e.detail) from e

    @mcp.tool
    async def build_cad_plan(plan: Plan) -> dict:
        """Build a custom printable CAD solid directly from Boolean primitives in mm, without calling a hosted model. Include a fit fixture only when relevant. Returns a revision and GLB, STEP, STL, and 3MF URLs."""
        try:
            return await run_in_threadpool(revisions.build_plan, plan)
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

    @api.get("/api/prompt-engine")
    def prompt_engine() -> dict[str, str]:
        return {"provider": "openrouter", "model": planner.model} if planner else {"provider": "recipes"}

    @api.get("/api/models")
    def models(provider: str | None = None) -> dict:
        if planner is None:
            return {"backend": "recipes", "models": [], "defaults": {}}
        entries = []
        for model in planner.models:
            publisher = model.split("/", 1)[0]
            if provider in (None, "openrouter", publisher):
                entries.append({"id": model, "provider": publisher})
        return {
            "backend": "openrouter", "models": entries,
            "defaults": {"design": planner.model, "sandbox": planner.sandbox_model},
        }

    api.add_api_route("/api/examples", examples, methods=["GET"])
    api.add_api_route("/api/design", create_model, methods=["POST"], status_code=201)
    api.add_api_route("/api/plan", revisions.build_plan, methods=["POST"], status_code=201)
    api.add_api_route("/api/design/{revision}", revisions.get, methods=["GET"])
    api.add_api_route("/api/design/{revision}", edit_model, methods=["PATCH"])

    @api.post("/api/design/{revision}/sandbox")
    async def plan_sandbox(revision: UUID4, request: SandboxGoal) -> SandboxScene:
        if planner is None:
            raise HTTPException(503, "No prompt model is connected. You can still add test objects manually.")
        design = await run_in_threadpool(revisions.get, revision)
        return await planner.sandbox(request.goal, design, model=request.model)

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


def configured_planner() -> OpenRouter | None:
    key = os.getenv("OPENROUTER_API_KEY", "").strip()
    if not key:
        return None
    shared = os.getenv("OPEN3D_PROMPT_MODEL", "").strip() or DEFAULT_MODEL
    design = os.getenv("OPEN3D_DESIGN_MODEL", "").strip() or shared
    sandbox = os.getenv("OPEN3D_SANDBOX_MODEL", "").strip() or shared
    allowed = tuple(model for entry in os.getenv("OPEN3D_ALLOWED_MODELS", "").split(",") if (model := entry.strip()))
    return OpenRouter(key, design, sandbox_model=sandbox, allowed_models=allowed)


app = create_app(
    Path(os.getenv("OPEN3D_DATA", "data")),
    Path(os.getenv("OPEN3D_STATIC", "web/dist")),
    int(os.getenv("OPEN3D_MAX_REVISIONS", "1024")),
    planner=configured_planner(),
)
