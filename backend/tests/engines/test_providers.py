"""Provider router: failover, health, env parsing and secret hygiene (no network)."""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from app.engines.llm.providers import (
    OpenAICompatibleRouter,
    ProviderConfig,
    provider_order,
    providers_from_env,
    router_from_env,
)
from app.engines.llm.router import ModelRequest, ModelUnavailableError


def provider(pid: str, key: str = "test-key", base: str | None = None) -> ProviderConfig:
    return ProviderConfig(
        id=pid,
        label=pid.upper(),
        base_url=base or f"https://{pid}.test/v1",
        api_key=key,
        reasoning_model=f"{pid}-big",
        fast_model=f"{pid}-small",
    )


def transport(handler):
    return httpx.MockTransport(handler)


def make_router(*providers: ProviderConfig, handler, **kwargs) -> OpenAICompatibleRouter:
    return OpenAICompatibleRouter(list(providers), transport=transport(handler), timeout=5.0, **kwargs)


def completion(model: str, text: str = "OK") -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "model": model,
            "choices": [{"index": 0, "message": {"role": "assistant", "content": text}, "finish_reason": "stop"}],
            "usage": {"total_tokens": 7},
        },
    )


def test_failover_uses_the_next_provider() -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.host)
        if request.url.host == "a.test":
            return httpx.Response(401, json={"error": {"message": "bad key"}})
        return completion("b-small")

    router = make_router(provider("a"), provider("b"), handler=handler)
    response = asyncio.run(router.complete(ModelRequest(role="technical_analyst", system="s", prompt="p")))
    # Providers are rotated on purpose so parallel roles spread out, so the
    # contract is "a working provider answers and the dead one is not retried".
    assert response.provider == "b"
    assert response.text == "OK"
    assert "b.test" in seen
    assert seen.count("a.test") <= 1


def test_decision_role_uses_the_reasoning_model() -> None:
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = json.loads(request.content)
        return completion("a-big")

    router = make_router(provider("a"), handler=handler)
    asyncio.run(router.complete(ModelRequest(role="decision_maker", system="s", prompt="p")))
    assert captured["body"]["model"] == "a-big"


def test_reasoning_content_is_accepted_when_content_is_null() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"role": "assistant", "content": None, "reasoning_content": '{"ok": true}'}}]
            },
        )

    router = make_router(provider("a"), handler=handler)
    response = asyncio.run(router.complete(ModelRequest(role="technical_analyst", system="s", prompt="p")))
    assert response.text == '{"ok": true}'


def test_all_providers_failing_raises_without_leaking_keys() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"error": {"message": "boom"}})

    router = make_router(
        provider("a", key="super-secret-key-a"), provider("b", key="super-secret-key-b"), handler=handler
    )
    with pytest.raises(ModelUnavailableError) as excinfo:
        asyncio.run(router.complete(ModelRequest(role="technical_analyst", system="s", prompt="p")))
    message = str(excinfo.value)
    assert "a:500" in message and "b:500" in message
    assert "super-secret" not in message


def test_health_reports_ok_unauthorized_and_unreachable() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        host = request.url.host
        if host == "a.test":
            return httpx.Response(200, json={"data": [{"id": "m1"}, {"id": "m2"}]})
        if host == "b.test":
            return httpx.Response(401, json={"error": "nope"})
        raise httpx.ConnectError("down", request=request)

    router = make_router(provider("a"), provider("b"), provider("c"), handler=handler)
    health = {entry["id"]: entry for entry in asyncio.run(router.health())}
    assert health["a"]["status"] == "ok" and health["a"]["models"] == 2
    assert health["b"]["status"] == "unauthorized"
    assert health["c"]["status"] == "unreachable"


def test_describe_never_contains_the_key() -> None:
    config = provider("a", key="cfut_super_secret_value")
    router = OpenAICompatibleRouter([config])
    payload = json.dumps(router.describe())
    assert "cfut_super_secret_value" not in payload
    assert router.describe()["providers"][0]["configured"] is True


def test_select_returns_a_profile_only_when_providers_exist() -> None:
    assert OpenAICompatibleRouter([]).select("decision_maker") is None
    router = OpenAICompatibleRouter([provider("a")])
    profile = router.select("decision_maker")
    assert profile is not None and profile.model == "a"


def test_explicit_provider_and_model_are_honoured() -> None:
    seen: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        model = json.loads(request.content)["model"]
        seen.append((request.url.host, model))
        return completion(model)

    router = make_router(provider("a"), provider("b"), handler=handler)
    response = asyncio.run(
        router.complete(
            ModelRequest(role="chat", system="s", prompt="p", provider="b", model="b-chosen")
        )
    )
    assert response.provider == "b"
    assert seen == [("b.test", "b-chosen")]

    with pytest.raises(ModelUnavailableError):
        asyncio.run(
            router.complete(ModelRequest(role="chat", system="s", prompt="p", provider="nope"))
        )





def test_env_parsing_skips_missing_keys_and_builds_cloudflare_url() -> None:
    env = {
        "LLM_NVIDIA_API_KEY": "nvapi-test",
        "LLM_CLOUDFLARE_ACCOUNT_ID": "acct123",
        "LLM_CLOUDFLARE_API_KEY": "cfut-test",
        "LLM_XKIRO_API_KEY": "",
        "LLM_PROVIDER_ORDER": "cloudflare,nvidia",
    }
    providers = providers_from_env(env)
    ids = [item.id for item in providers]
    assert ids == ["nvidia", "cloudflare"]
    cloudflare = next(item for item in providers if item.id == "cloudflare")
    assert cloudflare.base_url.endswith("/accounts/acct123/ai/v1")
    ordered = provider_order(providers, env)
    assert [item.id for item in ordered] == ["cloudflare", "nvidia"]


def test_router_from_env_respects_disable_flag() -> None:
    env = {"LLM_NVIDIA_API_KEY": "nvapi-test", "LLM_ENABLED": "0"}
    assert router_from_env(env, force=True) is None
    env["LLM_ENABLED"] = "1"
    router = router_from_env(env, force=True)
    assert router is not None and [p.id for p in router.providers] == ["nvidia"]


def test_router_is_absent_in_tests_without_force(monkeypatch) -> None:
    monkeypatch.setenv("SPT_ENV", "test")
    env = {"LLM_NVIDIA_API_KEY": "nvapi-test", "LLM_ENABLED": "1"}
    assert router_from_env(env) is None


def test_chat_role_defaults_to_groq() -> None:
    env = {
        "LLM_GROQ_API_KEY": "gsk-test",
        "LLM_GOOGLE_API_KEY": "gm-test",
        "LLM_PROVIDER_ORDER": "google,groq",
    }
    router = router_from_env(env, force=True)
    assert router is not None
    assert router.role_providers.get("chat") == "groq"


def test_a_throttled_provider_cools_down_instead_of_being_hammered() -> None:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.host)
        return httpx.Response(429, json={"error": {"message": "slow down"}})

    router = make_router(provider("a"), handler=handler, cooldown_seconds=30.0)
    with pytest.raises(ModelUnavailableError):
        asyncio.run(router.complete(ModelRequest(role="technical_analyst", system="s", prompt="p")))
    assert calls == ["a.test"]
    assert router.cooling().get("a") is not None

    # Still cooling: fail fast without a second HTTP round trip.
    with pytest.raises(ModelUnavailableError):
        asyncio.run(router.complete(ModelRequest(role="technical_analyst", system="s", prompt="p")))
    assert calls == ["a.test"], calls


def test_concurrency_per_provider_is_bounded() -> None:
    in_flight = {"now": 0, "max": 0}

    async def handler(request: httpx.Request) -> httpx.Response:
        in_flight["now"] += 1
        in_flight["max"] = max(in_flight["max"], in_flight["now"])
        await asyncio.sleep(0.02)
        in_flight["now"] -= 1
        return completion("a-small")

    router = make_router(provider("a"), per_provider_concurrency=2, handler=handler)

    async def burst():
        await asyncio.gather(
            *(router.complete(ModelRequest(role="technical_analyst", system="s", prompt="p")) for _ in range(8))
        )

    asyncio.run(burst())
    assert in_flight["max"] <= 2, in_flight


# ------------------------------------------------- routing under real conditions


def test_a_rejected_key_cools_down_instead_of_being_retried_on_every_turn() -> None:
    """401/403 is a configuration fault, not a throttle (measured: groq 401, blaze 403)."""

    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.host)
        return httpx.Response(401, json={"error": {"message": "invalid api key"}})

    router = make_router(provider("a"), handler=handler, cooldown_seconds=1.0, auth_cooldown_seconds=600.0)
    with pytest.raises(ModelUnavailableError):
        asyncio.run(router.complete(ModelRequest(role="specialist", system="s", prompt="p")))
    assert calls == ["a.test"]
    assert router.cooling()["a"] > 60, router.cooling()

    # The next turn must not spend a round trip on the same dead key.
    with pytest.raises(ModelUnavailableError):
        asyncio.run(router.complete(ModelRequest(role="specialist", system="s", prompt="p")))
    assert calls == ["a.test"], calls
    assert "401" in router.describe()["last_error"]["a"]


def test_a_throttle_keeps_the_short_cooldown() -> None:
    """429 is transient, so it must not be punished like a bad key."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, json={"error": {"message": "slow down"}})

    router = make_router(provider("a"), handler=handler, cooldown_seconds=5.0, auth_cooldown_seconds=600.0)
    with pytest.raises(ModelUnavailableError):
        asyncio.run(router.complete(ModelRequest(role="specialist", system="s", prompt="p")))
    assert 0 < router.cooling()["a"] <= 5.0


def test_the_measured_fastest_provider_is_tried_first() -> None:
    """Measured: nvidia answers in ~3 s, xkiro in ~29 s. Order must not be blind."""

    async def handler(request: httpx.Request) -> httpx.Response:
        # the slow host answers slowly, the fast host at once
        if request.url.host == "slow.test":
            await asyncio.sleep(0.12)
            return completion("slow-small")
        return completion("fast-small")

    router = OpenAICompatibleRouter(
        [provider("slow"), provider("fast")],
        transport=httpx.MockTransport(handler),
        timeout=5.0,
    )

    async def run() -> None:
        request = ModelRequest(role="specialist", system="s", prompt="p")
        slow_provider = next(p for p in router.providers if p.id == "slow")
        fast_provider = next(p for p in router.providers if p.id == "fast")
        await router._call(slow_provider, "slow-small", request)
        await router._call(fast_provider, "fast-small", request)
        assert router.latency_ms()["fast"] < router.latency_ms()["slow"]
        order = [p.id for p in router._ordered(list(router.providers))]
        assert order == ["fast", "slow"], order

    asyncio.run(run())


def test_unmeasured_providers_keep_the_configured_order() -> None:
    """Rotating them put the slow provider first on a cold start (measured live)."""

    def handler(request: httpx.Request) -> httpx.Response:
        return completion("a-small")

    router = make_router(provider("a"), provider("b"), provider("c"), handler=handler)
    orders = {tuple(p.id for p in router._ordered(list(router.providers))) for _ in range(3)}
    assert orders == {("a", "b", "c")}, orders


def test_desk_ai_reuses_one_router_across_turns(monkeypatch) -> None:
    """A per-request router forgot cooldowns, so a dead key was retried every turn."""

    from app.services import desk_ai

    built: list[object] = []

    def fake_router_from_env(*args, **kwargs):
        router = object()
        built.append(router)
        return router

    monkeypatch.setattr(desk_ai, "router_from_env", fake_router_from_env)
    desk_ai.reset_router()
    first = desk_ai._router()
    second = desk_ai._router()
    assert first is second
    assert len(built) == 1


def test_measured_providers_are_ordered_by_their_latency() -> None:
    """A measured 900 ms provider must not queue behind a measured 6 s one."""

    async def handler(request: httpx.Request) -> httpx.Response:
        return completion("a-small")

    router = make_router(provider("slow"), provider("new"), handler=handler)
    router._latency_ms["slow"] = 6000.0
    # Nothing measured for "new" yet: it keeps configured order behind "slow".
    assert [p.id for p in router._ordered(list(router.providers))] == ["slow", "new"]

    # Once both are measured, latency decides.
    router._latency_ms["new"] = 900.0
    assert [p.id for p in router._ordered(list(router.providers))] == ["new", "slow"]


def test_a_repeating_throttle_escalates_the_cooldown() -> None:
    """A per-minute 429 that keeps repeating backs off further every time.

    A *daily* quota is a different fact and is handled by
    ``test_a_spent_daily_quota_parks_the_provider_for_an_hour``: that one does not
    clear in 20 s, so it is parked for an hour instead of escalating.
    """

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, json={"error": {"message": "slow down"}})

    router = make_router(provider("a"), handler=handler, cooldown_seconds=10.0, auth_cooldown_seconds=600.0)
    windows: list[float] = []
    for _ in range(3):
        with pytest.raises(ModelUnavailableError):
            asyncio.run(router.complete(ModelRequest(role="specialist", system="s", prompt="p")))
        windows.append(router.cooling()["a"])
        # clear the window so the next attempt is allowed to fail again
        router._cool_until.clear()
    assert windows[0] < windows[1] < windows[2], windows
    assert windows[-1] <= 600.0


def test_a_success_clears_the_failure_streak() -> None:
    state = {"fail": True}

    def handler(request: httpx.Request) -> httpx.Response:
        if state["fail"]:
            return httpx.Response(503, json={"error": {"message": "unavailable"}})
        return completion("a-small")

    router = make_router(provider("a"), handler=handler, cooldown_seconds=5.0)
    with pytest.raises(ModelUnavailableError):
        asyncio.run(router.complete(ModelRequest(role="specialist", system="s", prompt="p")))
    assert router._failures["a"] == 1
    state["fail"] = False
    router._cool_until.clear()
    asyncio.run(router.complete(ModelRequest(role="specialist", system="s", prompt="p")))
    assert "a" not in router._failures
    assert router.latency_ms()["a"] >= 0


def test_a_model_that_narrates_its_plan_is_rejected_and_the_next_provider_answers() -> None:
    """Measured on nvidia's minimax-m3.1-flash: it answers with its own plan."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "talky.test":
            return completion(
                "talky-small",
                "We need answer at most 90 words, plain prose, no markdown. Need give invalidation for this read.",
            )
        return completion("quiet-small", "A 15m close beyond 3780.66 voids this read.")

    router = OpenAICompatibleRouter(
        [provider("talky"), provider("quiet")],
        transport=httpx.MockTransport(handler),
        timeout=5.0,
        cooldown_seconds=5.0,
        response_filter=lambda text: not text.lower().startswith("we need"),
    )
    # Make the talky provider the measured-fastest one, so it really is tried first.
    router._latency_ms.update({"talky": 100.0, "quiet": 900.0})
    response = asyncio.run(router.complete(ModelRequest(role="specialist", system="s", prompt="p")))
    assert response.provider == "quiet"
    assert response.text.startswith("A 15m close")
    assert "quality" in router.describe()["last_error"]["talky"]


def test_the_desk_answer_filter_rejects_meta_narration_only() -> None:
    from app.services.desk_ai import clean_answer

    assert clean_answer("The read is NO TRADE at 20% confidence; a 15m close beyond 3780.66 voids it.")
    assert not clean_answer("We need answer at most 90 words, plain prose, no markdown.")
    assert not clean_answer("The user is asking for the invalidation of the read.")
    assert not clean_answer("Let me restate the context first.")
    assert not clean_answer("too short")
