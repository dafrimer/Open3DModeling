"""OpenRouter completions for CAD plans and interactive test setups."""

import asyncio
import json
import logging
import re
from typing import Annotated, Literal, TypeVar

import httpx
from fastapi import HTTPException
from pydantic import Field, FiniteFloat, ValidationError, model_validator

from .designs import DESIGNS
from .plans import Plan, StrictModel
from .sandbox import SCENE_INSTRUCTIONS, SandboxScene

LOG = logging.getLogger(__name__)
URL = "https://openrouter.ai/api/v1/chat/completions"
DEFAULT_MODEL = "anthropic/claude-sonnet-5.6"
# The completion limit includes provider reasoning, not just the visible JSON.
COMPLETION_TOKENS = 2400
MODEL_ID = re.compile(r"[a-z0-9][a-z0-9._-]*/[a-zA-Z0-9][a-zA-Z0-9._-]*(?::[a-zA-Z0-9][a-zA-Z0-9._-]*)?")


class Change(StrictModel):
    key: str
    value: FiniteFloat


class Recipe(StrictModel):
    kind: Literal["drywall-clip", "cable-clip", "mounting-bracket"]
    changes: Annotated[list[Change], Field(max_length=8)]

    @model_validator(mode="after")
    def unique_keys(self):
        if len({change.key for change in self.changes}) != len(self.changes):
            raise ValueError("Recipe changes must not repeat a dimension.")
        return self


class Proposal(StrictModel):
    recipe: Recipe | None
    plan: Plan | None
    clarification: Annotated[str, Field(
        max_length=1200,
        description="One to three short sentences asking for a missing detail or explaining the modeling limit and what can be built instead. Empty when returning CAD.",
    )]

    @model_validator(mode="after")
    def one_outcome(self):
        if sum((bool(self.clarification), self.recipe is not None, self.plan is not None)) != 1:
            raise ValueError("Choose exactly one outcome: recipe, plan, or clarification.")
        return self


def portable_schema(value):
    # Provider grammars don't consistently implement numeric or length bounds.
    # Keep the shape strict, state text limits in prose, and enforce bounds locally.
    if isinstance(value, dict):
        schema = {key: portable_schema(item) for key, item in value.items() if key not in {
            "minimum", "maximum", "minItems", "maxItems", "minLength", "maxLength", "pattern",
        }}
        if "maxLength" in value:
            schema["description"] = f"{schema.get('description', '')} At most {value['maxLength']} characters.".strip()
        return schema
    if isinstance(value, list):
        return [portable_schema(item) for item in value]
    return value


SCHEMA = portable_schema(Proposal.model_json_schema())
SCENE_SCHEMA = portable_schema(SandboxScene.model_json_schema())
Output = TypeVar("Output", bound=StrictModel)
RECIPES = json.dumps({
    kind: {"name": design.name, "geometry": design.summary, "parameters": [
        p.describe(p.value) for p in design.parameters
    ]} for kind, design in DESIGNS.items()
})
INSTRUCTIONS = """You plan simple, non-safety-critical printable products for a CAD kernel. Never output code.
Choose exactly one outcome; fill the other two fields with null (recipe/plan) or an empty string (clarification).
- Use a built-in recipe when it matches the requested geometry, including for dimension-only edits to that recipe.
  Supply only changed dimensions in mm, within the documented range. Retain all other dimensions of the current recipe.
- Otherwise use a plan: one connected printable solid, with at most 12 ordered additions and cuts of boxes and
  axis-aligned cylinders. Start with an addition. Round sizes/positions to sensible millimeter precision.
  Each origin is the lower XYZ corner of the primitive's bounding box, including for cylinders. Z points up.
  Through-cuts must extend past both faces. Added material must connect to the solid. For follow-up edits to a plan,
  return the whole revised plan and preserve anything the user did not ask to change.
  If a meaningful reference object is requested (e.g. the board a clip fits onto), optionally include it as one fixture solid.
  Design it at its intended position and give a 1–120 mm offset from which the part approaches along one axis.
- If you cannot meet an essential dimension, feature, or safety constraint, or if you need a critical measurement,
  respond with a short clarification. Moving assemblies with independent joints cannot be exported as one connected solid.
  When motion is essential, explain that limit and ask which individual part to design first. Don't substitute a static model
  for a moving one or silently drop features.
Available recipes (all dimensions in mm):
""" + RECIPES


class OpenRouter:
    def __init__(
        self, key: str, model: str, *, sandbox_model: str | None = None, allowed_models: tuple[str, ...] = (),
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self.model = model
        self.sandbox_model = model if sandbox_model is None else sandbox_model
        self.models = tuple(dict.fromkeys((self.model, self.sandbox_model, *allowed_models)))
        if any(not MODEL_ID.fullmatch(item) or (key and key in item) for item in self.models):
            raise ValueError("Invalid OpenRouter model configuration. Set model IDs in publisher/model format.")
        self._key = key
        self._transport = transport
        self._lock = asyncio.Lock()

    def _select_model(self, requested: str | None, default: str) -> str:
        if requested is None:
            return default
        if requested not in self.models:
            raise HTTPException(422, "This model is not available in the studio. Choose a listed model.")
        return requested

    async def propose(self, prompt: str, parent: dict | None, *, model: str | None = None) -> Proposal:
        current = None if parent is None else {
            "kind": parent["kind"],
            "parameters_mm": {p["key"]: p["value"] for p in parent["parameters"]},
            "plan": parent.get("plan"),
        }
        return await self._complete(
            Proposal, SCHEMA, "cad_proposal", INSTRUCTIONS, {"request": prompt, "current_design": current},
            model=self._select_model(model, self.model), invalid="CAD plan",
        )

    async def sandbox(self, goal: str, design: dict, *, model: str | None = None) -> SandboxScene:
        setup = await self._complete(
            SandboxScene, SCENE_SCHEMA, "sandbox_scene", SCENE_INSTRUCTIONS,
            {"goal": goal, "design": {
                "name": design["name"],
                "kind": design["kind"],
                "summary": design["summary"],
                "dimensions_mm": design["dimensions"],
                "parameters_mm": {p["key"]: p["value"] for p in design["parameters"]},
                "plan": design.get("plan"),
                "guided_fit": design.get("scene"),
            }}, model=self._select_model(model, self.sandbox_model), invalid="test scene",
        )
        if any(max(prop.size) > max(design["dimensions"]) for prop in setup.props):
            raise HTTPException(502, "The model proposed a test object larger than the design. Ask for smaller test objects.")
        return setup

    async def _complete(
        self, output: type[Output], schema: dict, name: str, instructions: str, request: dict, *,
        model: str, invalid: str,
    ) -> Output:
        if self._lock.locked():
            raise HTTPException(429, "The prompt model is busy. Try again when it finishes.", headers={"Retry-After": "2"})
        async with self._lock:
            try:
                async with httpx.AsyncClient(timeout=30, transport=self._transport) as http:
                    response = await http.post(URL, headers={"Authorization": f"Bearer {self._key}"}, json={
                        "model": model,
                        "max_tokens": COMPLETION_TOKENS,
                        "provider": {"require_parameters": True},
                        "messages": [
                            {"role": "system", "content": instructions},
                            {"role": "user", "content": json.dumps(request)},
                        ],
                        "response_format": {"type": "json_schema", "json_schema": {
                            "name": name, "strict": True, "schema": schema,
                        }},
                    })
                    response.raise_for_status()
            except httpx.TimeoutException as error:
                raise HTTPException(504, "The prompt model timed out. Try a shorter request.") from error
            except httpx.HTTPStatusError as error:
                status = error.response.status_code
                LOG.warning("OpenRouter request failed with status %d", status)
                if status in {401, 402, 403, 404}:
                    raise HTTPException(503, "OpenRouter could not use the configured model. Ask the administrator to check the model, key, and credits.") from error
                if status == 429:
                    raise HTTPException(503, "OpenRouter is rate-limiting this deployment. Try again shortly.") from error
                raise HTTPException(502, "OpenRouter could not complete the request. Try again.") from error
            except httpx.RequestError as error:
                raise HTTPException(502, "The studio could not reach OpenRouter. Ask the administrator to check outbound connectivity.") from error
        invalid_message = f"The prompt model did not return a valid {invalid}. Try a simpler request."
        try:
            choice = response.json()["choices"][0]
            finish = choice["finish_reason"]
            content = choice["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError) as error:
            LOG.warning("OpenRouter %s (%s): missing completion envelope", name, model)
            raise HTTPException(502, invalid_message) from error
        if finish == "length":
            LOG.warning("OpenRouter %s (%s): completion token limit reached", name, model)
            raise HTTPException(502, f"The prompt model ran out of room for the {invalid}. Try a simpler request.")
        if finish != "stop" or not isinstance(content, str):
            LOG.warning("OpenRouter %s (%s): no finished text response", name, model)
            raise HTTPException(502, invalid_message)
        try:
            return output.model_validate_json(content)
        except ValidationError as error:
            # Never log submitted geometry, prompts, or provider text.
            codes = sorted({item["type"] for item in error.errors(include_input=False, include_context=False, include_url=False)})
            LOG.warning("OpenRouter %s (%s): failed validation (%s)", name, model, ", ".join(codes))
            raise HTTPException(502, invalid_message) from error
