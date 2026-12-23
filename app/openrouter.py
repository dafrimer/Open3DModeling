"""One OpenRouter completion selects a recipe or returns a validated CAD plan."""

import asyncio
import json
import logging
from typing import Annotated, Literal

import httpx
from fastapi import HTTPException
from pydantic import Field, FiniteFloat, model_validator

from .designs import DESIGNS
from .plans import Plan, StrictModel

LOG = logging.getLogger(__name__)
URL = "https://openrouter.ai/api/v1/chat/completions"
DEFAULT_MODEL = "anthropic/claude-sonnet-5.6"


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
    clarification: Annotated[str, Field(max_length=280)]

    @model_validator(mode="after")
    def one_outcome(self):
        if sum((bool(self.clarification), self.recipe is not None, self.plan is not None)) != 1:
            raise ValueError("Choose exactly one outcome: recipe, plan, or clarification.")
        return self


def portable_schema(value):
    # Provider grammars don't consistently implement numeric or length bounds.
    # Keep the shape strict there and enforce all constraints in Pydantic locally.
    if isinstance(value, dict):
        return {key: portable_schema(item) for key, item in value.items() if key not in {
            "minimum", "maximum", "minItems", "maxItems", "minLength", "maxLength", "pattern",
        }}
    if isinstance(value, list):
        return [portable_schema(item) for item in value]
    return value


SCHEMA = portable_schema(Proposal.model_json_schema())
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
  ask one short question or explain the limitation in clarification. Don't substitute a different object or silently drop features.
Available recipes (all dimensions in mm):
""" + RECIPES


class OpenRouter:
    def __init__(self, key: str, model: str, *, transport: httpx.AsyncBaseTransport | None = None):
        self.model = model
        self._key = key
        self._transport = transport
        self._lock = asyncio.Lock()

    async def propose(self, prompt: str, parent: dict | None) -> Proposal:
        if self._lock.locked():
            raise HTTPException(429, "The prompt model is busy. Try again when it finishes.", headers={"Retry-After": "2"})
        current = None if parent is None else {
            "kind": parent["kind"],
            "parameters_mm": {p["key"]: p["value"] for p in parent["parameters"]},
            "plan": parent.get("plan"),
        }
        async with self._lock:
            try:
                async with httpx.AsyncClient(timeout=30, transport=self._transport) as http:
                    response = await http.post(URL, headers={"Authorization": f"Bearer {self._key}"}, json={
                        "model": self.model,
                        "max_tokens": 2400,
                        "provider": {"require_parameters": True},
                        "messages": [
                            {"role": "system", "content": INSTRUCTIONS},
                            {"role": "user", "content": json.dumps({"request": prompt, "current_design": current})},
                        ],
                        "response_format": {"type": "json_schema", "json_schema": {
                            "name": "cad_proposal", "strict": True, "schema": SCHEMA,
                        }},
                    })
                    response.raise_for_status()
            except httpx.TimeoutException as error:
                raise HTTPException(504, "The prompt model timed out. Try a shorter prompt or use a starter part.") from error
            except httpx.HTTPStatusError as error:
                status = error.response.status_code
                LOG.warning("OpenRouter request failed with status %d", status)
                if status in {401, 402, 403, 404}:
                    raise HTTPException(503, "OpenRouter could not use the configured model. Ask the administrator to check the model, key, and credits.") from error
                if status == 429:
                    raise HTTPException(503, "OpenRouter is rate-limiting this deployment. Try again shortly.") from error
                raise HTTPException(502, "OpenRouter could not generate a design. Try again or use a starter part.") from error
            except httpx.RequestError as error:
                raise HTTPException(502, "The studio could not reach OpenRouter. Ask the administrator to check outbound connectivity.") from error
        try:
            choice = response.json()["choices"][0]
            if choice["finish_reason"] != "stop" or not isinstance(choice["message"]["content"], str):
                raise ValueError("The provider returned no complete plan.")
            return Proposal.model_validate_json(choice["message"]["content"])
        except (ValueError, KeyError, IndexError, TypeError) as error:
            raise HTTPException(502, "The prompt model did not return a valid CAD plan. Try describing a simpler part.") from error
