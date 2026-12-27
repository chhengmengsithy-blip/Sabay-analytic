"""OpenAI-compatible LLM providers and the concrete model router.

Every provider below speaks the same Chat Completions dialect, so one client
covers them all. Credentials come from the environment or ``backend/.env`` and
are never returned by any API, log line or error message.

Router behaviour: providers are tried in ``LLM_PROVIDER_ORDER``; within a
provider, the reasoning model is used for the decision/critic roles and the fast
model for specialists. The first successful response wins, which makes the panel
resilient to a single free-tier provider rate-limiting.
"""

from __future__ import annotations

import asyncio
import json
import os
import pathlib
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import httpx

from app.engines.llm.router import (
    ModelProfile,
    ModelRequest,
    ModelResponse,
    ModelUnavailableError,
)

BASE_DIR = pathlib.Path(__file__).resolve().parents[3]
ENV_FILE = BASE_DIR / ".env"
DECISION_ROLES = {"decision_maker", "critic"}
MAX_ERROR_BODY = 400
DAILY_QUOTA_MARKERS = (
    "exceeded your current quota",
    "used up your daily",
    "daily allocation",
    "insufficient_quota",
)


def _daily_quota_exhausted(message: str) -> bool:
    """True when a 429 is a spent daily budget, not a per-minute burst."""
    text = (message or "").lower()
    return any(marker in text for marker in DAILY_QUOTA_MARKERS)


def _transient(status: int | None) -> bool:
    """A fault worth retrying on the same provider: no status, or the server's fault.

    429 is deliberately *not* here. A throttle is the account telling us to slow
    down; retrying the same key immediately buys another 429 and burns the budget
    that key rotation exists to protect. Throttles keep their own path.
    """
    return status is None or status in (408, 425, 500, 502, 503, 504)


def _truncated(message: str) -> bool:
    """The reply was cut off by the token budget rather than answered."""
    return "token budget exhausted" in message or "truncated" in message


def exc_name(provider: ProviderConfig, error: Exception) -> str:
    """Short, non-secret label for a failed model attempt."""
    status = getattr(error, "status", None)
    return f"{provider.id}:{status or 'error'}"


@dataclass(frozen=True, slots=True)
class ProviderConfig:
    id: str
    label: str
    base_url: str
    api_key: str
    reasoning_model: str
    fast_model: str
    # Extra keys for the same provider. Free tiers limit per key, so a second key
    # is a second per-minute and daily budget; the router rotates on a 429 before
    # it cools the whole provider down.
    extra_keys: tuple[str, ...] = ()
    # Account group per key, same order as ``api_keys``. Empty means "one key per
    # account", which is the optimistic assumption and is corrected by env.
    key_groups: tuple[str, ...] = ()
    auth_header: str = "Authorization"
    auth_prefix: str = "Bearer "
    extra_headers: tuple[tuple[str, str], ...] = ()
    # Chat models that accept image content parts. The chart analyzer only asks
    # providers marked here, so a text-only model is never sent an image.
    supports_vision: bool = False
    # The model used when the request carries an image. A provider's text model is
    # usually not multimodal (NVIDIA's reasoning model is a text MoE), so the
    # vision call needs its own model name rather than the role's.
    vision_model: str = ""
    # Extra request fields sent only with an image. Measured on NVIDIA's VL model:
    # with thinking on it narrates for 3.3k tokens and never reaches the JSON;
    # ``chat_template_kwargs.enable_thinking=false`` answers the same prompt in
    # 537 tokens of clean JSON. Text roles keep their normal payload.
    vision_extra_body: dict[str, Any] = field(default_factory=dict)
    # Tried in order after the role's model when that exact model answers 404 or
    # 503. Measured: gemini-3.1-flash-lite returned 503 "experiencing high demand"
    # while gemini-3-flash-preview on the same key answered in 1.7 s.
    fallback_models: tuple[str, ...] = ()
    #: Capability tier, 1 = small/fast, 2 = balanced, 3 = strongest available.
    #: The decision roles are ordered by this (then by latency) so the best model
    #: that actually answers is the one making the call, instead of whichever
    #: provider happened to be quickest on the last request.
    quality: int = 2

    @property
    def configured(self) -> bool:
        return bool(self.base_url and self.api_key)

    @property
    def api_keys(self) -> tuple[str, ...]:
        """Every key this provider can use, primary first, without duplicates."""
        ordered = [self.api_key, *self.extra_keys]
        unique: list[str] = []
        for key in ordered:
            if key and key not in unique:
                unique.append(key)
        return tuple(unique)

    def group_at(self, index: int) -> str:
        """Account this key bills against: keys in one group share a quota."""
        keys = self.api_keys
        if not keys:
            return "default"
        if len(self.key_groups) == len(keys):
            return self.key_groups[index % len(keys)]
        # No mapping given: assume each key is its own account.
        return f"key{index % len(keys)}"

    def key_at(self, index: int) -> str:
        keys = self.api_keys
        return keys[index % len(keys)] if keys else ""

    def model_for(self, role: str) -> str:
        return self.reasoning_model if role in DECISION_ROLES else self.fast_model

    def models_for(self, role: str) -> tuple[str, ...]:
        """The role's model first, then this provider's fallbacks, deduplicated."""
        primary = self.model_for(role)
        ordered = [primary, *self.fallback_models]
        unique: list[str] = []
        for model in ordered:
            if model and model not in unique:
                unique.append(model)
        return tuple(unique)

    def public(self) -> dict[str, Any]:
        """Safe descriptor: never includes the key."""
        return {
            "id": self.id,
            "label": self.label,
            "base_url": self.base_url,
            "configured": self.configured,
            "reasoning_model": self.reasoning_model,
            "fast_model": self.fast_model,
            "supports_vision": self.supports_vision,
            "vision_model": self.vision_model or None,
            "keys": len(self.api_keys),
        }

    def model_choices(self) -> tuple[str, ...]:
        """Every distinct model this provider can be pinned to, in a stable order."""
        ordered = [
            self.reasoning_model,
            self.fast_model,
            self.vision_model,
            *self.fallback_models,
        ]
        unique: list[str] = []
        for model in ordered:
            if model and model not in unique:
                unique.append(model)
        return tuple(unique)


class ProviderError(RuntimeError):
    def __init__(self, provider: str, model: str, status: int | None, message: str) -> None:
        super().__init__(f"{provider}/{model}: {message}")
        self.provider = provider
        self.model = model
        self.status = status
        self.message = message


def _read_dotenv(path: pathlib.Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, _, raw = stripped.partition("=")
        value = raw.strip().strip('"').strip("'")
        values[key.strip()] = value
    return values


def load_env() -> dict[str, str]:
    """Process environment wins over .env; both are read without side effects."""
    merged = _read_dotenv(ENV_FILE)
    merged.update({key: value for key, value in os.environ.items() if key.startswith("LLM_")})
    return merged


def _defaults(env: dict[str, str], provider: str, reasoning: str, fast: str) -> tuple[str, str]:
    upper = provider.upper()
    return (
        env.get(f"LLM_{upper}_MODEL", reasoning),
        env.get(f"LLM_{upper}_FAST_MODEL", fast),
    )


# Defaults for ``LLM_VISION_PROVIDERS``. Only providers measured to actually read
# an image belong here. Measured on the real screenshot: google reads candles,
# nvidia's VL model reads candles and the last price, cloudflare's llama-3.2-vision
# works but its free daily allocation is tiny, blaze accepts the image and answers
# an empty object. Verified live 2026-12-27: xkiro's qwen3.8 omni/max free models
# read an image and answer in ~1 s.
VISION_PROVIDERS = ("google", "nvidia", "cloudflare", "xkiro")


def extra_keys(env: dict[str, str], provider_id: str) -> tuple[str, ...]:
    """``LLM_<PROVIDER>_API_KEYS=key2,key3`` — more free-tier quota per provider."""
    raw = env.get(f"LLM_{provider_id.upper()}_API_KEYS", "")
    return tuple(key.strip() for key in raw.split(",") if key.strip())


def extra_key_groups(env: dict[str, str], provider_id: str) -> tuple[str, ...]:
    """``LLM_<PROVIDER>_KEY_GROUPS=a,a,b`` — which account each key belongs to.

    Some free tiers limit per account, not per key, so two keys from one account
    share one budget and rotating between them buys nothing. The router then parks
    the whole group. Order matches ``api_keys`` (primary key first).
    """
    raw = env.get(f"LLM_{provider_id.upper()}_KEY_GROUPS", "")
    return tuple(group.strip() or "default" for group in raw.split(",") if group.strip())


def _json_env(env: dict[str, str], name: str) -> dict[str, Any]:
    """A JSON object from the environment, ignored when it is absent or broken."""
    raw = env.get(name, "").strip()
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def providers_from_env(env: dict[str, str] | None = None) -> list[ProviderConfig]:
    env = env if env is not None else load_env()
    cloudflare_account = env.get("LLM_CLOUDFLARE_ACCOUNT_ID", "").strip()
    vision_ids = {
        part.strip().lower()
        for part in env.get("LLM_VISION_PROVIDERS", ",".join(VISION_PROVIDERS)).split(",")
        if part.strip()
    }

    definitions: list[dict[str, Any]] = [
        {
            "id": "nvidia",
            "label": "NVIDIA NIM",
            "quality": 3,
            "base_url": env.get("LLM_NVIDIA_BASE_URL", "https://integrate.api.nvidia.com/v1"),
            "api_key": env.get("LLM_NVIDIA_API_KEY", ""),
            # Verified live 2026-12-12: meta/llama-3.3-70b is 410 EOL and
            # minimax-m3.1-flash is DEGRADED. nemotron-3-ultra answers normally.
            "models": _defaults(
                env, "nvidia", "nvidia/nemotron-3-ultra-550b-a55b", "nvidia/nemotron-3-ultra-550b-a55b"
            ),
        },
        {
            "id": "cloudflare",
            "label": "Cloudflare Workers AI",
            "quality": 1,
            "base_url": env.get(
                "LLM_CLOUDFLARE_BASE_URL",
                f"https://api.cloudflare.com/client/v4/accounts/{cloudflare_account}/ai/v1",
            ),
            "api_key": env.get("LLM_CLOUDFLARE_API_KEY", ""),
            "models": _defaults(
                env, "cloudflare", "@cf/meta/llama-3.3-70b-instruct-fp8-fast", "@cf/meta/llama-3.2-3b-instruct"
            ),
        },
        {
            "id": "xkiro",
            "label": "xKiro",
            "quality": 3,
            "base_url": env.get("LLM_XKIRO_BASE_URL", "https://api.xkiro.com/v1"),
            "api_key": env.get("LLM_XKIRO_API_KEY", ""),
            "models": _defaults(env, "xkiro", "qwen/qwen3.8-max:free", "qwen/qwen3.7-flash:free"),
        },
        {
            "id": "blaze",
            "label": "BlazeAPI",
            "quality": 2,
            "base_url": env.get("LLM_BLAZE_BASE_URL", "https://api.blazeapi.org/paid/v1"),
            "api_key": env.get("LLM_BLAZE_API_KEY", ""),
            "models": _defaults(env, "blaze", "claude-haiku-4-5", "claude-haiku-4-5"),
        },
        {
            # Google AI Studio exposes an OpenAI-compatible surface at
            # /v1beta/openai. The model names are plain (gemini-3.1-flash-lite),
            # not the SDK's "models/..." form.
            "id": "google",
            "label": "Google AI Studio",
            "quality": 3,
            "base_url": env.get("LLM_GOOGLE_BASE_URL", "https://generativelanguage.googleapis.com/v1beta/openai"),
            "api_key": env.get("LLM_GOOGLE_API_KEY", ""),
            # gemini-3-flash-preview answers in ~1.7 s; gemini-3.1-flash-lite is
            # the fallback because it intermittently returns 503 "high demand".
            "models": _defaults(env, "google", "gemini-3-flash-preview", "gemini-3-flash-preview"),
        },
        {
            "id": "groq",
            "label": "Groq",
            "quality": 2,
            "base_url": env.get("LLM_GROQ_BASE_URL", "https://api.groq.com/openai/v1"),
            "api_key": env.get("LLM_GROQ_API_KEY", ""),
            # Verified live: the llama-3.3/3.1 ids are no longer served to this
            # account; qwen3.8-27b answers cleanly in ~0.2 s.
            "models": _defaults(env, "groq", "qwen/qwen3.8-27b", "qwen/qwen3.8-27b"),
        },
    ]

    providers = [
        ProviderConfig(
            id=definition["id"],
            label=definition["label"],
            base_url=definition["base_url"].rstrip("/"),
            api_key=definition["api_key"],
            extra_keys=extra_keys(env, definition["id"]),
            key_groups=extra_key_groups(env, definition["id"]),
            reasoning_model=definition["models"][0],
            fast_model=definition["models"][1],
            quality=int(definition.get("quality", 2)),
            supports_vision=definition["id"] in vision_ids,
            # An image needs a multimodal model, which is rarely the one the role
            # uses for text. Measured on NVIDIA NIM: the text model answers
            # "410 Gone" for image content, the VL model reads a chart in 6 s.
            vision_model=env.get(f"LLM_{definition['id'].upper()}_VISION_MODEL", "").strip(),
            vision_extra_body=_json_env(env, f"LLM_{definition['id'].upper()}_VISION_EXTRA_BODY"),
            # One overloaded model must not cost the whole provider: measured,
            # gemini-3.1-flash-lite 503s while gemini-flash-latest answers.
            fallback_models=tuple(
                model
                for model in str(env.get(f"LLM_{definition['id'].upper()}_FALLBACK_MODELS", "")).split(",")
                if model.strip()
            ),
        )
        for definition in definitions
    ]
    return [provider for provider in providers if provider.configured]


# Which provider answers which role, strongest model for the job rather than
# whichever happens to be fastest. Measured on the free tiers: groq answers in
# 0.2-1 s and returns strict JSON, google is the strongest reasoner of the six,
# cloudflare's llama-3.3-70b writes the longest coherent summaries, nvidia reads
# structure well but narrates, xkiro sits in between, blaze is queue-dependent.
DEFAULT_ROLE_PROVIDERS: dict[str, str] = {
    # The chart analyst reads a screenshot: Qwen 3.8 Max on xKiro is the strong
    # vision reader configured for it (vision model, not the fast text model).
    "chart_analyst": "xkiro",
    "technical_analyst": "groq",
    "ict_analyst": "nvidia",
    "structure_analyst": "google",
    "macro_analyst": "nvidia",
    "news_analyst": "google",
    "fundamental_analyst": "google",
    # cloudflare answers in ~0.9 s and is healthy; spreading the nine specialists
    # over four working providers avoids stacking every call on one free quota.
    "sentiment_analyst": "cloudflare",
    "risk_analyst": "groq",
    "critic": "nvidia",
    # The decision *is* the trade: give it the strongest model that answers.
    # Verified live: gemini-3-flash returns clean JSON in ~1.7 s.
    "decision_maker": "google",
    "specialist": "groq",
    # The terminal's AI chat: Groq's fast model answers a grounded trading
    # question in ~0.45 s, the fastest working model measured on the desk.
    "chat": "groq",
}


def role_providers(env: dict[str, str] | None = None) -> dict[str, str]:
    """Role -> provider id. ``LLM_ROLE_PROVIDERS=role=id,role=id`` overrides."""
    mapping = dict(DEFAULT_ROLE_PROVIDERS)
    raw = (env or load_env()).get("LLM_ROLE_PROVIDERS", "")
    for item in raw.split(","):
        if "=" not in item:
            continue
        role, provider = (part.strip() for part in item.split("=", 1))
        if role and provider:
            mapping[role] = provider
    return mapping


def provider_order(providers: list[ProviderConfig], env: dict[str, str] | None = None) -> list[ProviderConfig]:
    raw = (env or load_env()).get("LLM_PROVIDER_ORDER", "")
    if not raw:
        return providers
    wanted = [item.strip() for item in raw.split(",") if item.strip()]
    by_id = {provider.id: provider for provider in providers}
    ordered = [by_id[item] for item in wanted if item in by_id]
    ordered.extend(provider for provider in providers if provider not in ordered)
    return ordered


class OpenAICompatibleRouter:
    """Concrete ModelRouter with deterministic failover."""

    def __init__(
        self,
        providers: list[ProviderConfig],
        *,
        timeout: float = 60.0,
        transport: httpx.AsyncBaseTransport | None = None,
        max_tokens: int = 3000,
        per_provider_concurrency: int = 4,
        cooldown_seconds: float = 20.0,
        auth_cooldown_seconds: float = 600.0,
        response_filter: Callable[[str], bool] | None = None,
        retry_attempts: int = 3,
        retry_backoff: float = 0.5,
    ) -> None:
        self.providers = providers
        self.timeout = timeout
        self.max_tokens = max_tokens
        # A desk analysis asks every specialist at once. Free tiers answer that
        # with 429s, so each provider gets a small concurrency budget and a
        # cooldown after a throttle instead of being hammered by every call.
        self.per_provider_concurrency = max(1, per_provider_concurrency)
        # Per (role, provider) blocks: a provider that answered a role with an
        # empty-but-valid JSON skeleton is skipped for that role for a while.
        self._role_misses: dict[tuple[str, str], float] = {}
        # Per (provider, key index) rate-limit memory: 429s are per key, not per
        # provider, so one throttled key must not cool the whole provider down.
        self._key_cool: dict[tuple[str, int], float] = {}
        self._group_cool: dict[tuple[str, str], float] = {}
        self.key_cooldown_seconds = 90.0
        self.daily_cooldown_seconds = 3600.0
        # Preferred provider per role. A role with no assignment falls back to the
        # latency order, so the router still works with an empty mapping.
        self.role_providers: dict[str, str] = {}
        self.cooldown_seconds = cooldown_seconds
        # A rejected key (401/403) or a wrong model name (404) will not fix
        # itself in twenty seconds. Retrying it on every user turn costs the
        # caller a round trip each time, so it steps aside for minutes instead.
        self.auth_cooldown_seconds = max(cooldown_seconds, auth_cooldown_seconds)
        self._semaphores: dict[str, asyncio.Semaphore] = {
            provider.id: asyncio.Semaphore(self.per_provider_concurrency) for provider in providers
        }
        self._cool_until: dict[str, float] = {}
        self._failures: dict[str, int] = {}
        self._latency_ms: dict[str, float] = {}
        # Some models answer a prompt by describing how they plan to answer it
        # ("We need answer at most 90 words..."). That text is not a desk read,
        # so a caller can reject it and let the router fail over to the next
        # provider instead of showing the customer chain-of-thought.
        self.response_filter = response_filter
        # A transient fault is not a verdict. Two extra attempts with backoff turn
        # most timeouts and 502s into an answer; only then does the provider cool
        # down. The flag lets tests switch the wait off.
        self.retry_attempts = max(1, retry_attempts)
        self.retry_backoff = max(0.0, retry_backoff)
        self._last_error: dict[str, str] = {}
        self._rotation = 0
        self._client = httpx.AsyncClient(timeout=timeout, transport=transport)

    # ------------------------------------------------------------ steering
    def _ordered(self, providers: list[ProviderConfig]) -> list[ProviderConfig]:
        """Measured-fastest first; unmeasured providers rotate to spread load.

        Round-robin alone is wrong once one provider answers in 3 s and another
        in 29 s: half of the calls would sit on the slow one for no reason. Once
        a provider has answered, its EWMA latency decides the order; providers
        that have never answered keep the old round-robin behaviour so parallel
        roles still fan out before anything is measured.
        """
        if not providers:
            return providers
        measured = [p for p in providers if p.id in self._latency_ms]
        unmeasured = [p for p in providers if p.id not in self._latency_ms]
        measured.sort(key=lambda p: self._latency_ms[p.id])
        if unmeasured:
            # Unmeasured providers keep the operator's configured order: the
            # `.env` list is an explicit preference, and rotating it put the slow
            # provider first on a cold start. After they answer, latency decides.
            return measured + unmeasured
        return measured

    def cooling(self) -> dict[str, float]:
        now = time.monotonic()
        return {pid: round(until - now, 1) for pid, until in self._cool_until.items() if until > now}

    def latency_ms(self) -> dict[str, float]:
        """EWMA latency per provider, for ops and for ordering. No models, no keys."""
        return {pid: round(value, 1) for pid, value in self._latency_ms.items()}

    def _available(self, providers: list[ProviderConfig]) -> list[ProviderConfig]:
        """Providers not currently in a cooldown.

        When every candidate is cooling the caller fails fast: retrying a
        provider that just said 429 is how a free tier turns into a hard block.
        """
        now = time.monotonic()
        return [p for p in providers if self._cool_until.get(p.id, 0.0) <= now]

    # ------------------------------------------------------------- discovery
    def select(self, role: str, *, require: tuple[str, ...] = ()) -> ModelProfile | None:
        if not self.providers:
            return None
        return ModelProfile(
            id=role,
            provider="router",
            model=",".join(provider.id for provider in self.providers),
            capabilities=("chat", "json"),
            latency="medium",
            cost="low",
            max_context=32_000,
        )

    def _order_for_role(self, providers: list[ProviderConfig], role: str) -> list[ProviderConfig]:
        """Order candidates for one role.

        Specialists want speed: nine of them run per panel and the slowest sets the
        wall clock, so measured latency wins. The decision and critic roles are the
        opposite — their output *is* the trade — so they are ordered by capability
        tier first and only then by latency. An explicit ``role_providers`` entry
        still overrides both.
        """
        if role in DECISION_ROLES:
            ordered = sorted(
                providers,
                key=lambda p: (-p.quality, self._latency_ms.get(p.id, 5_000.0)),
            )
        else:
            ordered = self._ordered(providers)
        preferred = self.role_providers.get(role)
        if not preferred:
            return ordered
        first = [p for p in ordered if p.id == preferred]
        return first + [p for p in ordered if p.id != preferred]

    def record_role_miss(self, role: str, provider: str, seconds: float = 300.0) -> None:
        """Skip ``provider`` for ``role`` for ``seconds``.

        Measured: cloudflare answered the decision prompt with an all-null plan
        that parsed as JSON, so every deep read paid a wasted decision call.
        """
        self._role_misses[(role, provider)] = time.monotonic() + max(1.0, seconds)

    def describe(self) -> dict[str, Any]:
        return {
            "enabled": bool(self.providers),
            "order": [provider.id for provider in self.providers],
            "providers": [provider.public() for provider in self.providers],
            "cooling_down": self.cooling(),
            "latency_ms": self.latency_ms(),
            # Which provider keys are rate-limited right now, by 1-based position.
            # Never the key itself: only its position and how long it is parked.
            "keys_cooling": {
                provider: [index + 1 for index in range(len(keys))
                           if self._key_cool.get((provider, index), 0.0) > time.monotonic()]
                for provider, keys in ((p.id, p.api_keys) for p in self.providers)
                if len(keys) > 1
            },
            "last_error": dict(self._last_error),
        }

    # ------------------------------------------------------------- execution
    async def complete(self, request: ModelRequest) -> ModelResponse:
        errors: list[str] = []
        candidates = self.providers
        if request.provider:
            wanted = request.provider.strip().lower()
            candidates = [provider for provider in candidates if provider.id.lower() == wanted]
            if not candidates:
                raise ModelUnavailableError(f"LLM provider {request.provider!r} is not configured.")
        if request.images:
            candidates = [provider for provider in candidates if provider.supports_vision]
            if not candidates:
                raise ModelUnavailableError("No vision-capable LLM provider is configured.")
            # A provider that is marked vision-capable but names no vision model
            # keeps its role model (Google's gemini is multimodal either way).
        misses = {
            key[1]: until
            for key, until in self._role_misses.items()
            if key[0] == request.role and until > time.monotonic()
        }
        if misses:
            filtered = [p for p in candidates if p.id not in misses]
            if filtered:
                candidates = filtered
        if request.max_latency_ms is not None:
            fast = [
                p for p in candidates
                if self._latency_ms.get(p.id) is None or self._latency_ms[p.id] <= request.max_latency_ms
            ]
            if fast:
                candidates = fast
        if request.exclude_providers:
            candidates = [p for p in candidates if p.id not in request.exclude_providers]
            if not candidates:
                raise ModelUnavailableError("every candidate provider was excluded for this call")
        available = self._available(candidates)
        if not available:
            cooling = ", ".join(f"{pid}:{left}s" for pid, left in self.cooling().items())
            raise ModelUnavailableError(f"All LLM providers are cooling down ({cooling}).")

        for provider in self._order_for_role(available, request.role):
            try:
                response = None
                models = (
                    (provider.vision_model, *provider.fallback_models)
                    if request.images and provider.vision_model
                    else provider.models_for(request.role)
                )
                if request.model:
                    # The trader picked this exact model: try it first, then the
                    # provider's own models only as failover for a missing or
                    # overloaded model. Never silently switch providers when one
                    # was pinned — the candidate list above already enforces that.
                    chosen = request.model.strip()
                    models = tuple(dict.fromkeys((chosen, *models))) if chosen else models
                for candidate in models:
                    # Free tiers limit per key: a second key is a second budget, so
                    # a 429 rotates the key before it cools the provider down.
                    for key_index in self._key_order(provider):
                        # Re-checked per key: a 429 can park the whole account
                        # group, which makes later keys of that group pointless.
                        if self._parked(provider, key_index):
                            continue
                        attempt = 0
                        tokens_scale = 1.0
                        last_exc: ProviderError | None = None
                        while True:
                            try:
                                response = await self._call(
                                    provider, candidate, request, key_index, tokens_scale=tokens_scale
                                )
                                break
                            except ProviderError as key_exc:
                                last_exc = key_exc
                                attempt += 1
                                if _truncated(key_exc.message or "") and tokens_scale < 2.0:
                                    # Half an object is not a wrong answer, it is an
                                    # unfinished one: ask the same model for room.
                                    tokens_scale = 2.0
                                    self._last_error[provider.id] = "retry: answer was truncated, budget doubled"
                                    if attempt < self.retry_attempts * 2:
                                        continue
                                if (
                                    _transient(key_exc.status)
                                    and not _truncated(key_exc.message or "")
                                    and attempt < self.retry_attempts
                                ):
                                    self._last_error[provider.id] = (
                                        f"retry {attempt}/{self.retry_attempts - 1}: "
                                        f"{(key_exc.message or 'transient fault')[:80]}"
                                    )
                                    if self.retry_backoff:
                                        await asyncio.sleep(self.retry_backoff * attempt)
                                    continue
                                self._last_error[provider.id] = (
                                    f"{key_exc.status or 'error'}: {(key_exc.message or '')[:90]}"
                                    f" (after {attempt} attempt{'s' if attempt > 1 else ''})"
                                )
                                break
                        if response is not None:
                            break
                        assert last_exc is not None  # the loop only exits after a failure
                        more_keys = len(provider.api_keys) > 1
                        if last_exc.status == 429 and more_keys and key_index != self._key_order(provider)[-1]:
                            # A spent daily quota is not a minute-long pause: park
                            # that key for an hour so the next call starts on a key
                            # that still has budget.
                            pause = (
                                self.daily_cooldown_seconds
                                if _daily_quota_exhausted(last_exc.message or "")
                                else self.key_cooldown_seconds
                            )
                            self._key_cool[(provider.id, key_index)] = time.monotonic() + pause
                            self._group_cool[(provider.id, provider.group_at(key_index))] = (
                                time.monotonic() + self.key_cooldown_seconds
                            )
                            self._last_error[provider.id] = f"429 on key {key_index + 1}: key rotated"
                            errors.append(f"{provider.id}:429/key{key_index + 1}")
                            continue
                        model_exc = last_exc
                        break
                    if response is not None:
                        break
                    # A missing or overloaded *model* is not a dead provider: the
                    # same key answered a sibling model in 1.7 s.
                    if model_exc.status not in (404, 503) or candidate == models[-1]:
                        raise model_exc
                    errors.append(f"{exc_name(provider, model_exc)}")
                if response is None:  # pragma: no cover - defensive
                    raise ProviderError(provider.id, "any", None, "no model answered")
            except ProviderError as exc:
                errors.append(f"{exc.provider}:{exc.status or 'error'}")
                # Keep the attempt trail: a bare "503" hides that the router already
                # tried three times before giving up on this provider.
                trail = self._last_error.get(provider.id) or ""
                if "attempt" not in trail:
                    self._last_error[provider.id] = f"{exc.status or 'error'}: {(exc.message or '')[:120]}"
                if exc.status == 429 and _daily_quota_exhausted(exc.message or ""):
                    # "You exceeded your current quota" / "used up your daily
                    # allocation" does not clear in 20 s. Retrying it every turn
                    # wastes the whole panel, so the provider steps aside for an
                    # hour and the roles fall through to a provider that works.
                    self._cool_until[provider.id] = time.monotonic() + self.daily_cooldown_seconds
                    self._last_error[provider.id] = f"daily quota exhausted: {(exc.message or '')[:80]}"
                elif exc.status in (401, 403, 404):
                    # A rejected key or a wrong model name is a configuration
                    # fault: cool down for minutes, not for one throttle window.
                    self._cool_until[provider.id] = time.monotonic() + self.auth_cooldown_seconds
                elif exc.status in (429, 500, 502, 503, 504, None):
                    # Throttled or broken: step aside, and step aside further each
                    # time. A free tier that says "daily allocation used up" keeps
                    # saying it, so a flat 20 s cooldown just re-buys the same 429.
                    streak = self._failures.get(provider.id, 0) + 1
                    self._failures[provider.id] = streak
                    penalty = min(self.cooldown_seconds * (2 ** (streak - 1)), self.auth_cooldown_seconds)
                    self._cool_until[provider.id] = time.monotonic() + penalty
                continue
            if self.response_filter is not None and not self.response_filter(response.text or ""):
                errors.append(f"{provider.id}:unusable_response")
                self._last_error[provider.id] = "quality: response is not an answer"
                streak = self._failures.get(provider.id, 0) + 1
                self._failures[provider.id] = streak
                penalty = min(self.cooldown_seconds * (2 ** (streak - 1)), self.auth_cooldown_seconds)
                self._cool_until[provider.id] = time.monotonic() + penalty
                continue
            self._failures.pop(provider.id, None)
            self._last_error.pop(provider.id, None)
            return response
        detail = ", ".join(errors) if errors else "no provider configured"
        raise ModelUnavailableError(f"All LLM providers failed ({detail}).")

    def _parked(self, provider: ProviderConfig, index: int) -> bool:
        """True while this key — or the account behind it — is rate-limited."""
        now = time.monotonic()
        if self._key_cool.get((provider.id, index), 0.0) > now:
            return True
        return self._group_cool.get((provider.id, provider.group_at(index)), 0.0) > now

    def _key_order(self, provider: ProviderConfig) -> list[int]:
        """Keys to try, skipping the ones that were just rate-limited."""
        total = len(provider.api_keys)
        if total <= 1:
            return [0]
        now = time.monotonic()
        usable = [
            index
            for index in range(total)
            if self._key_cool.get((provider.id, index), 0.0) <= now
            and self._group_cool.get((provider.id, provider.group_at(index)), 0.0) <= now
        ]
        return usable or list(range(total))

    async def _call(
        self,
        provider: ProviderConfig,
        model: str,
        request: ModelRequest,
        key_index: int = 0,
        *,
        tokens_scale: float = 1.0,
    ) -> ModelResponse:
        content: str | list[dict[str, Any]] = request.prompt
        if request.images:
            content = [{"type": "text", "text": request.prompt}]
            content += [{"type": "image_url", "image_url": {"url": uri}} for uri in request.images]
        messages: list[dict[str, Any]] = [{"role": "system", "content": request.system}]
        for turn in request.history:
            role = str(turn.get("role") or "").strip().lower()
            text = str(turn.get("content") or "")
            if role in ("user", "assistant") and text:
                messages.append({"role": role, "content": text})
        messages.append({"role": "user", "content": content})
        payload = {
            "model": model,
            "messages": messages,
            "temperature": request.temperature,
            "max_tokens": min(int(request.max_tokens * tokens_scale), self.max_tokens),
        }
        # Vision replies are read as text and parsed leniently by the caller; a
        # strict json_object mode makes some VL models emit an empty object.
        if request.json_mode and not request.images:
            payload["response_format"] = {"type": "json_object"}
        if request.images and provider.vision_extra_body:
            payload.update(provider.vision_extra_body)
        started = time.perf_counter()
        semaphore = self._semaphores.setdefault(provider.id, asyncio.Semaphore(self.per_provider_concurrency))
        try:
            async with semaphore:
                response = await self._client.post(
                    f"{provider.base_url}/chat/completions",
                    json=payload,
                    headers={
                        provider.auth_header: f"{provider.auth_prefix}{provider.key_at(key_index)}",
                        "content-type": "application/json",
                        **dict(provider.extra_headers),
                    },
                )
        except httpx.HTTPError as exc:
            raise ProviderError(provider.id, model, None, f"transport error: {type(exc).__name__}") from exc

        if response.status_code >= 400:
            body = response.text[:MAX_ERROR_BODY].replace("\n", " ")
            raise ProviderError(provider.id, model, response.status_code, body or "request failed")

        try:
            data = response.json()
            message = data["choices"][0]["message"]
            # Reasoning models can return the answer in a separate field.
            content = message.get("content") or message.get("reasoning_content")
            if content is None and isinstance(message.get("reasoning"), str):
                content = message["reasoning"]
        except (KeyError, IndexError, TypeError, json.JSONDecodeError) as exc:
            raise ProviderError(provider.id, model, response.status_code, "unexpected response shape") from exc

        text = str(content or "").strip()
        finish = str(data["choices"][0].get("finish_reason") or "")
        if not text:
            # A thinking model that spent the whole budget on reasoning returns a
            # message with no ``content`` at all. Treating that as success made the
            # desk show an empty read as if the model had answered, so it fails here
            # and the router moves to the next provider.
            reason = (
                "token budget exhausted before any answer (reasoning model)"
                if finish == "length"
                else "empty response body"
            )
            raise ProviderError(provider.id, model, None, reason)

        latency_ms = round((time.perf_counter() - started) * 1000, 1)
        # Record every successful call, not just the failover path: a provider
        # that answered in one role is still that fast in the next one.
        previous = self._latency_ms.get(provider.id)
        self._latency_ms[provider.id] = latency_ms if previous is None else 0.65 * previous + 0.35 * latency_ms
        return ModelResponse(
            text=text,
            model=str(data.get("model", model)),
            provider=provider.id,
            usage={**data.get("usage", {}), "latency_ms": latency_ms},
        )

    # ---------------------------------------------------------------- health
    async def health(self) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        # Health probes with the first configured key: rotating keys here would
        # make the same provider look healthy and broken at once.
        key_index = 0
        for provider in self.providers:
            started = time.perf_counter()
            entry: dict[str, Any] = {"id": provider.id, "label": provider.label, "base_url": provider.base_url}
            try:
                response = await self._client.get(
                    f"{provider.base_url}/models",
                    headers={
                        provider.auth_header: f"{provider.auth_prefix}{provider.key_at(key_index)}",
                        "accept": "application/json",
                    },
                    timeout=15.0,
                )
                entry["http_status"] = response.status_code
                entry["latency_ms"] = round((time.perf_counter() - started) * 1000, 1)
                if response.status_code < 400:
                    payload = response.json()
                    models = payload.get("data") if isinstance(payload, dict) else None
                    if models is None and isinstance(payload, dict):
                        models = payload.get("result")
                    entry["status"] = "ok"
                    entry["models"] = len(models) if isinstance(models, list) else None
                elif response.status_code in (401, 403):
                    entry["status"] = "unauthorized"
                elif response.status_code in (404, 405):
                    # Some OpenAI-compatible gateways do not expose /models.
                    entry["status"] = "reachable"
                else:
                    entry["status"] = "error"
            except httpx.HTTPError as exc:
                entry["status"] = "unreachable"
                entry["error"] = type(exc).__name__
            results.append(entry)
        return results

    def available_models(self) -> list[dict[str, str]]:
        """Every model the configured providers expose, for the chat model picker."""
        rows: list[dict[str, str]] = []
        for provider in self.providers:
            if not provider.configured:
                continue
            for model in provider.model_choices():
                rows.append(
                    {
                        "provider": provider.id,
                        "provider_label": provider.label,
                        "model": model,
                    }
                )
        return rows

    async def aclose(self) -> None:
        await self._client.aclose()


def router_from_env(
    env: dict[str, str] | None = None,
    *,
    force: bool = False,
    response_filter: Callable[[str], bool] | None = None,
    timeout: float = 60.0,
) -> OpenAICompatibleRouter | None:
    """Build the router when LLM support is enabled and at least one key exists.

    Tests run with ``SPT_ENV=test`` and never call a provider unless forced.
    """
    env = env if env is not None else load_env()
    if env.get("LLM_ENABLED", "1").lower() in ("0", "false", "no"):
        return None
    in_tests = os.environ.get("SPT_ENV") == "test"
    if not force and in_tests and env.get("LLM_FORCE_ENABLE", "0").lower() not in ("1", "true"):
        return None
    providers = provider_order(providers_from_env(env), env)
    if not providers:
        return None
    # Measured on the nine-specialist panel: concurrency 2 -> 22.7 s, 4 -> 17.8 s,
    # 6 -> 12.2 s, 9 -> 31.8 s (the provider starts throttling). Six is the knee.
    try:
        concurrency = int(env.get("LLM_PROVIDER_CONCURRENCY", "6"))
    except ValueError:
        concurrency = 6
    # The ceiling matters for long structured replies (transcribing a chart's
    # candles). Callers still ask for what they need; a request never gets more
    # than this. Measured on gemini: a 1200 cap left 46 tokens for the JSON after
    # the model's own reasoning, so the answer was cut mid-object.
    try:
        ceiling = int(env.get("LLM_MAX_TOKENS", "4000"))
    except ValueError:
        ceiling = 4000
    router = OpenAICompatibleRouter(
        providers,
        response_filter=response_filter,
        per_provider_concurrency=concurrency,
        max_tokens=max(1200, ceiling),
        timeout=timeout,
    )
    known = {provider.id for provider in providers}
    router.role_providers = {
        role: provider for role, provider in role_providers(env).items() if provider in known
    }
    return router


__all__ = [
    "OpenAICompatibleRouter",
    "ProviderConfig",
    "ProviderError",
    "load_env",
    "provider_order",
    "providers_from_env",
    "router_from_env",
]
