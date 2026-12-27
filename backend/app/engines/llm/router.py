"""Model router interface and provider-neutral request/response types.

No provider SDK lives in this package. The host application registers a router
implementation; if none is registered, orchestration returns an explicit
``unavailable`` outcome instead of pretending an LLM answered.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

from pydantic import BaseModel, Field


@dataclass(frozen=True, slots=True)
class ModelProfile:
    id: str
    provider: str
    model: str
    capabilities: tuple[str, ...] = ()
    latency: Literal["low", "medium", "high"] = "medium"
    cost: Literal["low", "medium", "high"] = "medium"
    max_context: int = 32_000
    enabled: bool = True


class ModelRequest(BaseModel):
    role: str
    system: str
    prompt: str
    # Prior turns, oldest first: ``{"role": "user" | "assistant", "content": ...}``.
    # Used by the terminal chat for multi-turn conversations; every other role
    # leaves it empty and sends a single prompt as before.
    history: list[dict[str, str]] = Field(default_factory=list)
    tools: list[dict[str, Any]] = Field(default_factory=list)
    # Data URIs (`data:image/png;base64,...`). Only vision-capable providers are
    # asked when this is non-empty; the text-only ones are skipped, not failed.
    images: list[str] = Field(default_factory=list)
    temperature: float = 0.0
    max_tokens: int = 1200
    # Ask the provider for a bare JSON object (OpenAI-compatible
    # ``response_format``). Models that narrate their plan otherwise return prose
    # around the JSON, and a decision that cannot be parsed is a decision lost.
    json_mode: bool = False
    # Providers to skip for this call. A retry that must not land on the same
    # model uses this instead of hoping the rotation moves on: measured, one
    # provider answered the decision prompt with an all-null JSON skeleton.
    exclude_providers: tuple[str, ...] = ()
    # Skip providers measured slower than this (EWMA), as long as one faster
    # provider remains. The nine-specialist panel waits on its slowest member;
    # measured, a 20 s decision call turned a 25 s panel into a 49 s one.
    max_latency_ms: float | None = None
    # Pin a call to one provider and/or one model. Used by the terminal AI chat
    # where the trader explicitly picks a model from the configured providers.
    # Both are optional: ``None`` keeps the router's automatic selection and
    # failover across every configured provider.
    provider: str | None = None
    model: str | None = None


class ModelResponse(BaseModel):
    text: str
    model: str = "unresolved"
    provider: str = "unresolved"
    usage: dict[str, Any] = Field(default_factory=dict)
    tool_calls: list[dict[str, Any]] = Field(default_factory=list)


class ModelUnavailableError(RuntimeError):
    pass


class ModelRouter(Protocol):
    """Assign models by capability and call them. Implemented by the host."""

    def select(self, role: str, *, require: tuple[str, ...] = ()) -> ModelProfile | None: ...

    async def complete(self, request: ModelRequest) -> ModelResponse: ...


class UnavailableRouter:
    """The default router: there is no provider configured."""

    def select(self, role: str, *, require: tuple[str, ...] = ()) -> ModelProfile | None:
        return None

    async def complete(self, request: ModelRequest) -> ModelResponse:
        raise ModelUnavailableError("No LLM provider is configured for this deployment.")


@dataclass
class StaticRouter:
    """Deterministic router for tests and single-provider deployments.

    ``handler`` receives the request and returns text; it must not invent market
    facts, but it may format the deterministic evidence it was given.
    """

    handler: Any
    profiles: dict[str, ModelProfile] = field(default_factory=dict)

    def select(self, role: str, *, require: tuple[str, ...] = ()) -> ModelProfile | None:
        profile = self.profiles.get(role)
        if profile and profile.enabled and all(item in profile.capabilities for item in require):
            return profile
        return profile if profile and profile.enabled else None

    async def complete(self, request: ModelRequest) -> ModelResponse:
        text = self.handler(request)
        if hasattr(text, "__await__"):
            text = await text
        return ModelResponse(text=str(text), model="static-router", provider="local")


unavailable_router = UnavailableRouter()
