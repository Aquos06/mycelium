"""The model gateway: schemas (config, wire shapes, usage, traces), providers, and the service over the bus."""

import asyncio
import json
import re
import time
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from pydantic import ValidationError

from gateway.providers import (
    ClaudeProvider,
    OllamaProvider,
    OpenAICompatProvider,
    OpenAIProvider,
    ProviderError,
    VLLMProvider,
    build_provider,
)
from gateway.providers.claude import parse_claude_response
from gateway.providers.openai_compat import parse_openai_response, to_openai_messages, to_openai_tools
from gateway.schemas import (
    KINDS,
    CompletionRequest,
    CompletionResult,
    DecideRequest,
    EmbedRequest,
    EmbedResult,
    GatewayConfig,
    LlmTrace,
    ProviderConfig,
    ProviderKind,
    ToolCall,
    Usage,
    UsageRecord,
)
from gateway.service import GatewayService
from mycelium_sdk import InMemoryBus, InMemoryKV

REPO = Path(__file__).resolve().parents[2]

REMEMBER_TOOL = {
    "name": "remember",
    "description": "Write a fact to memory.",
    "input_schema": {"type": "object", "properties": {"note": {"type": "string"}}, "required": ["note"]},
}

# ---- config --------------------------------------------------------------------------------------


def test_config_accepts_the_doc_shape_and_infers_kind():
    cfg = GatewayConfig.model_validate(
        {
            "budget_usd_month": 30,
            "planner": {
                "active": "claude",
                "shadow": "local",
                "claude": {"model": "claude-sonnet-5-5", "key_env": "ANTHROPIC_API_KEY", "price_in_per_m": 3},
                "local": {"model": "qwen2.5:14b", "endpoint": "http://ollama:11434/v1"},
            },
        }
    )
    planner = cfg.slots["planner"]
    assert planner.active == "claude" and planner.shadow == "local"
    assert planner.providers["claude"].kind == "claude"
    assert planner.providers["local"].kind == "openai_compat"  # an endpoint and no kind: a generic server
    assert cfg.budget_usd_month == 30


@pytest.mark.parametrize(
    "slot,msg",
    [
        ({"active": "nope", "claude": {"model": "x"}}, "not defined"),
        ({"active": "claude", "shadow": "claude", "claude": {"model": "x"}}, "differ"),
        ({"active": "local", "local": {"model": "x", "kind": "openai_compat"}}, "endpoint"),
        ({"active": "x", "x": {"model": "m", "kind": "bedrock"}}, "kind"),
    ],
)
def test_config_rejects_bad_slots(slot, msg):
    with pytest.raises(ValidationError, match=msg):
        GatewayConfig.model_validate({"planner": slot})


# ---- kinds ---------------------------------------------------------------------------------------


def test_every_kind_has_defaults_and_they_fill_the_config():
    assert set(ProviderKind) == set(KINDS)
    ollama = ProviderConfig(kind="ollama", model="qwen2.5:14b")
    assert ollama.endpoint == "http://ollama:11434/v1" and ollama.key_env is None and ollama.protocol == "openai"
    assert ollama.key_state({}) == "not-needed" and ollama.info.local
    openai = ProviderConfig(kind="openai", model="gpt-5-mini")
    assert openai.endpoint == "https://api.openai.com/v1" and openai.key_env == "OPENAI_API_KEY"
    assert openai.key_state({}) == "missing" and openai.key_state({"OPENAI_API_KEY": "k"}) == "ok"
    claude = ProviderConfig(model="claude-sonnet-5-5")
    assert claude.kind == "claude" and claude.key_env == "ANTHROPIC_API_KEY" and claude.endpoint is None
    groq = ProviderConfig(kind="groq", model="llama-3.3-70b", endpoint="http://proxy:8080/v1", key_env="MY_KEY")
    assert groq.endpoint == "http://proxy:8080/v1" and groq.key_env == "MY_KEY"  # explicit values win


def test_build_provider_picks_the_class_per_kind():
    env = {"OPENAI_API_KEY": "k1", "ANTHROPIC_API_KEY": "k2"}
    c = build_provider("c", ProviderConfig(kind="claude", model="m", endpoint="http://proxy/anthropic"), env)
    assert isinstance(c, ClaudeProvider) and c.api_key == "k2" and c.base_url == "http://proxy/anthropic"
    o = build_provider("o", ProviderConfig(kind="openai", model="m"), env)
    assert isinstance(o, OpenAIProvider) and o.api_key == "k1" and o.require_key
    assert isinstance(build_provider("l", ProviderConfig(kind="ollama", model="m"), env), OllamaProvider)
    assert isinstance(build_provider("v", ProviderConfig(kind="vllm", model="m"), env), VLLMProvider)
    g = build_provider("g", ProviderConfig(kind="groq", model="m", headers={"X-Title": "mycelium"}), env)
    assert type(g) is OpenAICompatProvider and g.endpoint == "https://api.groq.com/openai/v1"
    assert g.require_key and g.api_key is None and g.headers == {"X-Title": "mycelium"}


async def test_openai_kind_sends_max_completion_tokens_headers_and_extra_body():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content)
        seen["headers"] = dict(request.headers)
        return httpx.Response(200, json={"choices": [{"finish_reason": "stop", "message": {"content": "hi"}}]})

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    p = OpenAIProvider(
        "openai",
        "gpt-5-mini",
        "https://api.openai.com/v1",
        api_key="k",
        http=http,
        headers={"X-Title": "mycelium"},
        extra_body={"reasoning_effort": "low"},
    )
    r = await p.complete(CompletionRequest(messages=[{"role": "user", "content": "hi"}], max_tokens=64))
    assert r.text == "hi"
    assert seen["body"]["max_completion_tokens"] == 64 and "max_tokens" not in seen["body"]
    assert seen["body"]["reasoning_effort"] == "low"
    assert seen["headers"]["x-title"] == "mycelium" and seen["headers"]["authorization"] == "Bearer k"


async def test_cloud_kind_without_key_fails_before_any_request_and_local_kinds_need_none():
    p = OpenAIProvider("openai", "gpt-5-mini", "https://api.openai.com/v1", api_key=None, require_key=True)
    with pytest.raises(ProviderError, match="no API key"):
        await p.complete(CompletionRequest(messages=[{"role": "user", "content": "x"}]))
    local = OllamaProvider("ollama", "qwen2.5:14b", "http://ollama:11434/v1")
    assert local.require_key is False and local.timeout == 300.0  # first call loads the model


def test_tool_calls_win_over_a_stop_finish_reason():  # Ollama reports finish_reason=stop with tool calls
    data = {
        "choices": [
            {
                "finish_reason": "stop",
                "message": {
                    "content": None,
                    "tool_calls": [{"id": "c", "function": {"name": "recall", "arguments": "{}"}}],
                },
            }
        ]
    }
    assert parse_openai_response(data, "m").stop_reason == "tool_use"


def test_cost_from_prices():
    p = ProviderConfig(model="m", price_in_per_m=3.0, price_out_per_m=15.0)
    assert p.cost(1_000_000, 0) == 3.0
    assert p.cost(1000, 1000) == 0.018
    assert ProviderConfig(model="m").cost(10**6, 10**6) == 0.0  # local: free


def test_shipped_providers_yaml_loads():
    cfg = GatewayConfig.from_yaml(REPO / "services/gateway/providers.yaml", env={})
    planner = cfg.slots["planner"]
    assert planner.active in planner.providers and cfg.budget_usd_month
    assert {p.kind for p in planner.providers.values()} == {"claude", "openai", "ollama", "vllm"}
    assert all(p.key_env or not p.info.needs_key for p in planner.providers.values())  # a key name, or none needed


# ---- usage counter and traces --------------------------------------------------------------------


def test_usage_record_adds_a_call_and_checks_the_budget():
    rec = UsageRecord().add(0.0045, Usage(input_tokens=1000, output_tokens=100))
    assert rec == UsageRecord(usd=0.0045, calls=1, input_tokens=1000, output_tokens=100)
    assert rec.over(0.004) and not rec.over(10.0) and not rec.over(None)
    assert UsageRecord.model_validate({"usd": 10.0, "calls": 5}).output_tokens == 0  # older records: defaults


def test_llm_trace_is_an_envelope_without_content():
    t = LlmTrace(cause="ev1", slot="planner", provider="claude", ok=True, cost_usd=0.01)
    assert t.source == "gateway" and t.hops == 0 and re.fullmatch(r"[0-9a-f]{21}", t.id)
    d = t.model_dump(mode="json")
    assert d["cause"] == "ev1" and d["usage"] is None and d["tool_calls"] == []
    assert not {"text", "system", "messages"} & set(d)
    with pytest.raises(ValidationError):
        LlmTrace(slot="planner", provider="claude", ok=True, latency_ms=-1)


# ---- wire formats --------------------------------------------------------------------------------


def test_request_validation():
    with pytest.raises(ValidationError, match="role"):
        CompletionRequest(messages=[{"role": "system", "content": "x"}])
    with pytest.raises(ValidationError, match="input_schema"):
        CompletionRequest(messages=[{"role": "user", "content": "x"}], tools=[{"name": "t"}])
    req = CompletionRequest(messages=[{"role": "user", "content": "hi"}], tools=[REMEMBER_TOOL])
    assert req.slot == "planner" and req.max_tokens is None


def test_parse_claude_response_text_and_tool_use():
    resp = SimpleNamespace(
        content=[
            SimpleNamespace(type="text", text="Saving that."),
            SimpleNamespace(type="tool_use", id="toolu_1", name="remember", input={"note": "mei"}),
        ],
        stop_reason="tool_use",
        model="claude-sonnet-5-5",
        usage=SimpleNamespace(input_tokens=120, output_tokens=30),
    )
    r = parse_claude_response(resp, "fallback")
    assert r.text == "Saving that."
    assert r.tool_calls == [ToolCall(id="toolu_1", name="remember", input={"note": "mei"})]
    assert r.stop_reason == "tool_use" and r.model == "claude-sonnet-5-5"
    assert r.usage == Usage(input_tokens=120, output_tokens=30)


def test_openai_conversion_round_trip_of_tool_turns():
    messages = [
        {"role": "user", "content": "remember mei"},
        {
            "role": "assistant",
            "content": [
                {"type": "text", "text": "ok"},
                {"type": "tool_use", "id": "call_1", "name": "remember", "input": {"note": "mei"}},
            ],
        },
        {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "call_1", "content": '{"ok": true}'}]},
    ]
    out = to_openai_messages("You are Main.", messages)
    assert out[0] == {"role": "system", "content": "You are Main."}
    assert out[1] == {"role": "user", "content": "remember mei"}
    assert out[2]["role"] == "assistant" and out[2]["content"] == "ok"
    assert out[2]["tool_calls"][0]["function"] == {"name": "remember", "arguments": '{"note": "mei"}'}
    assert out[3] == {"role": "tool", "tool_call_id": "call_1", "content": '{"ok": true}'}
    assert to_openai_tools([REMEMBER_TOOL])[0]["function"]["parameters"] == REMEMBER_TOOL["input_schema"]


def test_parse_openai_response_with_tool_calls():
    data = {
        "model": "qwen2.5:14b",
        "choices": [
            {
                "finish_reason": "tool_calls",
                "message": {
                    "content": None,
                    "tool_calls": [
                        {"id": "call_9", "function": {"name": "remember", "arguments": '{"note": "mei"}'}},
                    ],
                },
            }
        ],
        "usage": {"prompt_tokens": 50, "completion_tokens": 10},
    }
    r = parse_openai_response(data, "x")
    assert r.text == "" and r.stop_reason == "tool_use" and r.model == "qwen2.5:14b"
    assert r.tool_calls[0].input == {"note": "mei"}
    assert r.usage.input_tokens == 50 and r.usage.output_tokens == 10
    with pytest.raises(ProviderError):
        parse_openai_response({"choices": []}, "x")


async def test_openai_provider_posts_to_chat_completions():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["body"] = json.loads(request.content)
        seen["auth"] = request.headers.get("authorization")
        seen["timeout"] = request.extensions.get("timeout")
        return httpx.Response(
            200,
            json={
                "choices": [{"finish_reason": "stop", "message": {"content": "hello"}}],
                "usage": {"prompt_tokens": 5, "completion_tokens": 2},
            },
        )

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    p = OpenAICompatProvider("local", "qwen2.5:14b", "http://ollama:11434/v1/", api_key="k", http=http)
    r = await p.complete(
        CompletionRequest(system="S", messages=[{"role": "user", "content": "hi"}], max_tokens=64, timeout=7)
    )
    assert r.text == "hello" and r.stop_reason == "end_turn"
    assert seen["url"] == "http://ollama:11434/v1/chat/completions"
    assert seen["body"]["messages"][0] == {"role": "system", "content": "S"}
    assert seen["body"]["max_tokens"] == 64 and seen["body"]["model"] == "qwen2.5:14b"
    assert seen["auth"] == "Bearer k"
    assert seen["timeout"]["read"] == 7.0  # the vendor call waits as long as the caller does, no longer


class FakeMessages:
    def __init__(self, resp):
        self.resp = resp
        self.kwargs = None

    async def create(self, **kwargs):
        self.kwargs = kwargs
        return self.resp


async def test_claude_provider_passes_system_and_tools():
    resp = SimpleNamespace(
        content=[SimpleNamespace(type="text", text="hi")],
        stop_reason="end_turn",
        model="claude-sonnet-5-5",
        usage=SimpleNamespace(input_tokens=1, output_tokens=1),
    )
    client = SimpleNamespace(messages=FakeMessages(resp))
    p = ClaudeProvider("claude", "claude-sonnet-5-5", api_key="k", max_tokens=777, client=client)
    r = await p.complete(
        CompletionRequest(system="S", messages=[{"role": "user", "content": "x"}], tools=[REMEMBER_TOOL])
    )
    assert r.text == "hi"
    assert client.messages.kwargs["system"] == "S"
    assert client.messages.kwargs["tools"] == [REMEMBER_TOOL]
    assert client.messages.kwargs["max_tokens"] == 777
    assert "timeout" not in client.messages.kwargs  # no caller budget: the SDK default


async def test_claude_provider_without_key_fails_clearly():
    p = ClaudeProvider("claude", "claude-sonnet-5-5", api_key=None)
    with pytest.raises(ProviderError, match="no API key"):
        await p.complete(CompletionRequest(messages=[{"role": "user", "content": "x"}]))


# ---- service -------------------------------------------------------------------------------------


class ScriptedProvider:
    """Returns the next scripted result on each call; records what it was asked."""

    def __init__(self, name, model, results):
        self.name = name
        self.model = model
        self.results = list(results)
        self.requests = []

    async def complete(self, req):
        self.requests.append(req)
        r = self.results.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def _config(shadow=None, budget=10.0, active="claude"):
    return GatewayConfig.model_validate(
        {
            "budget_usd_month": budget,
            "planner": {
                "active": active,
                "shadow": shadow,
                "claude": {"model": "claude-sonnet-5-5", "price_in_per_m": 3.0, "price_out_per_m": 15.0},
                "local": {"model": "qwen", "endpoint": "http://ollama:11434/v1"},
            },
        }
    )


def _result(text="hello", tool_calls=(), tokens=(1000, 100)):
    return CompletionResult(
        text=text,
        tool_calls=list(tool_calls),
        stop_reason="tool_use" if tool_calls else "end_turn",
        model="claude-sonnet-5-5",
        usage=Usage(input_tokens=tokens[0], output_tokens=tokens[1]),
    )


async def _service(active_results, shadow=None, shadow_results=(), budget=10.0, kv=None):
    bus = InMemoryBus()
    kv = kv or InMemoryKV()
    providers = {
        ("planner", "claude"): ScriptedProvider("claude", "claude-sonnet-5-5", active_results),
        ("planner", "local"): ScriptedProvider("local", "qwen", shadow_results),
    }
    svc = GatewayService(
        bus, _config(shadow, budget), kv, providers=providers, now=lambda: datetime(2026, 10, 23, tzinfo=UTC)
    )
    await svc.start()
    return svc


async def test_complete_replies_traces_and_counts_usage():
    svc = await _service([_result(tool_calls=[ToolCall(id="t1", name="remember", input={"note": "mei"})])])
    reply = await svc.bus.request(
        "rpc.llm.complete",
        {"slot": "planner", "messages": [{"role": "user", "content": "hi"}], "tools": [REMEMBER_TOOL], "cause": "ev1"},
    )
    assert reply["ok"] and reply["provider"] == "claude" and reply["model"] == "claude-sonnet-5-5"
    assert reply["tool_calls"] == [{"id": "t1", "name": "remember", "input": {"note": "mei"}}]
    assert reply["stop_reason"] == "tool_use"
    assert reply["cost_usd"] == 0.0045  # 1000 in * 3 + 100 out * 15, per million

    traces = svc.bus.events("trace.llm")
    assert len(traces) == 1
    t = traces[0][1]
    assert t["cause"] == "ev1" and t["hops"] == 1 and t["ok"] and t["slot"] == "planner" and t["cost_usd"] == 0.0045
    assert t["tool_calls"] == ["remember"] and t["tools_offered"] == ["remember"]
    assert "text" not in t  # content never goes in trace.llm

    usage = await svc.bus.request("rpc.llm.usage", {})
    assert usage["month"] == "2026-10" and usage["calls"] == 1 and usage["usd"] == 0.0045
    assert usage["input_tokens"] == 1000 and usage["budget_usd_month"] == 10.0


async def test_budget_exceeded_fails_fast_and_traces():
    kv = InMemoryKV()
    await kv.put("usage/2026-10", {"usd": 10.0, "calls": 5})
    svc = await _service([_result()], kv=kv)
    reply = await svc.bus.request("rpc.llm.complete", {"messages": [{"role": "user", "content": "hi"}]})
    assert not reply["ok"] and "budget exceeded" in reply["error"]
    assert svc.providers[("planner", "claude")].requests == []  # the provider was never called
    assert svc.bus.events("trace.llm")[0][1]["ok"] is False


async def test_provider_error_is_a_clean_reply():
    svc = await _service([ProviderError("claude: AuthenticationError: bad key")])
    reply = await svc.bus.request("rpc.llm.complete", {"messages": [{"role": "user", "content": "hi"}]})
    assert reply == {"ok": False, "error": "claude: AuthenticationError: bad key"}
    assert svc.bus.events("trace.llm")[0][1]["error"].startswith("claude:")


async def test_bad_requests_are_rejected_with_field_paths():
    svc = await _service([_result()])
    reply = await svc.bus.request("rpc.llm.complete", {"messages": []})
    assert not reply["ok"] and reply["error"].startswith("messages:")
    reply = await svc.bus.request("rpc.llm.complete", {"slot": "coder", "messages": [{"role": "user", "content": "x"}]})
    assert not reply["ok"] and "unknown slot 'coder'" in reply["error"]


async def test_shadow_runs_after_the_reply_and_is_billed_and_traced():
    svc = await _service([_result("A")], shadow="local", shadow_results=[_result("B", tokens=(50, 5))])
    reply = await svc.bus.request(
        "rpc.llm.complete", {"messages": [{"role": "user", "content": "hi"}], "cause": "e", "hops": 1}
    )
    assert reply["ok"] and reply["text"] == "A" and reply["provider"] == "claude"
    await svc.drain()
    shadow = svc.bus.events("trace.llm.shadow")
    assert len(shadow) == 1
    s = shadow[0][1]
    assert s["shadow"]["provider"] == "local" and s["shadow"]["text"] == "B" and s["agree"] is True
    assert s["cause"] == "e" and s["hops"] == 2
    llm = [t for _, t in svc.bus.events("trace.llm")]
    assert [(t["provider"], t["shadow"]) for t in llm] == [("claude", False), ("local", True)]
    assert all(t["hops"] == 2 for t in llm)
    usage = await svc.bus.request("rpc.llm.usage", {})
    assert usage["calls"] == 2 and usage["input_tokens"] == 1050 and usage["usd"] == 0.0045  # local is free


class SlowProvider:
    def __init__(self, name="claude", model="m", delay=0.2):
        self.name, self.model, self.delay = name, model, delay

    async def complete(self, req):
        await asyncio.sleep(self.delay)
        return _result()


async def test_the_callers_timeout_is_enforced_before_the_vendor_call_is_billed():
    svc = await _service([])
    svc.providers[("planner", "claude")] = SlowProvider(delay=0.2)
    reply = await svc.bus.request(
        "rpc.llm.complete", {"messages": [{"role": "user", "content": "hi"}], "timeout": 0.05}
    )
    assert not reply["ok"] and reply["error"] == "claude: timed out after 0.05s"
    t = svc.bus.events("trace.llm")[0][1]
    assert t["ok"] is False and "timed out" in t["error"] and t["hops"] == 0  # no cause: a root trace
    assert (await svc.bus.request("rpc.llm.usage", {}))["calls"] == 0


async def test_requests_are_served_concurrently():
    svc = await _service([])
    svc.providers[("planner", "claude")] = SlowProvider(delay=0.1)
    t0 = time.monotonic()
    replies = await asyncio.gather(
        *(svc.bus.request("rpc.llm.complete", {"messages": [{"role": "user", "content": str(i)}]}) for i in range(3))
    )
    assert all(r["ok"] for r in replies) and time.monotonic() - t0 < 0.25  # not 3 x 0.1 in a row
    assert (await svc.bus.request("rpc.llm.usage", {}))["calls"] == 3  # the counter survived concurrent updates


# ---- forced tool (structured output) ---------------------------------------------------------------


async def test_tool_choice_forces_the_tool_on_both_wire_shapes():
    with pytest.raises(ValidationError, match="tool_choice"):
        CompletionRequest(messages=[{"role": "user", "content": "x"}], tools=[REMEMBER_TOOL], tool_choice="other")
    req = CompletionRequest(messages=[{"role": "user", "content": "x"}], tools=[REMEMBER_TOOL], tool_choice="remember")

    resp = SimpleNamespace(
        content=[SimpleNamespace(type="tool_use", id="t", name="remember", input={"note": "mei"})],
        stop_reason="tool_use",
        model="m",
        usage=SimpleNamespace(input_tokens=1, output_tokens=1),
    )
    client = SimpleNamespace(messages=FakeMessages(resp))
    await ClaudeProvider("claude", "m", api_key="k", client=client).complete(req)
    assert client.messages.kwargs["tool_choice"] == {"type": "tool", "name": "remember"}

    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"choices": [{"finish_reason": "stop", "message": {"content": "hi"}}]})

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    await OpenAICompatProvider("local", "m", "http://ollama:11434/v1", http=http).complete(req)
    assert seen["body"]["tool_choice"] == {"type": "function", "function": {"name": "remember"}}


def test_shipped_yaml_has_the_consolidate_slot_on_a_cheap_model():
    cfg = GatewayConfig.from_yaml(REPO / "services/gateway/providers.yaml", env={})
    slot = cfg.slots["consolidate"]
    assert slot.active == "claude" and slot.providers["claude"].max_tokens >= 4096
    assert slot.providers["claude"].price_in_per_m < cfg.slots["planner"].providers["claude"].price_in_per_m


def test_from_yaml_fills_env_placeholders_with_defaults(tmp_path):
    from gateway.schemas.config import expand_env

    assert expand_env("a=${X:-dflt} b=${Y} c=${Z:-}", {"Y": "set"}) == "a=dflt b=set c="
    assert expand_env("${X:-dflt}", {"X": ""}) == "dflt"  # compose passes empty for unset .env keys
    y = tmp_path / "p.yaml"
    y.write_text(
        "planner:\n  active: ${PLANNER_PROVIDER:-claude}\n  claude: {model: m}\n"
        "  vllm: {kind: vllm, endpoint: ${VLLM_ENDPOINT:-http://vllm:8000/v1}, model: ${VLLM_MODEL:-Qwen/Q}}\n"
    )
    cfg = GatewayConfig.from_yaml(y, env={})
    assert cfg.slots["planner"].active == "claude" and cfg.slots["planner"].providers["vllm"].model == "Qwen/Q"
    cfg = GatewayConfig.from_yaml(y, env={"PLANNER_PROVIDER": "vllm", "VLLM_ENDPOINT": "http://192.168.0.107:8000/v1"})
    assert cfg.slots["planner"].active == "vllm"
    assert cfg.slots["planner"].providers["vllm"].endpoint == "http://192.168.0.107:8000/v1"


async def test_a_model_that_rejects_a_forced_tool_is_asked_once_more_without_forcing():
    svc = await _service(
        [
            ProviderError("claude: BadRequestError: tool_choice type 'tool' is not supported for this model"),
            _result(tool_calls=[ToolCall(id="t1", name="remember", input={"note": "mei"})]),
        ]
    )
    reply = await svc.bus.request(
        "rpc.llm.complete",
        {"messages": [{"role": "user", "content": "hi"}], "tools": [REMEMBER_TOOL], "tool_choice": "remember"},
    )
    assert reply["ok"] and reply["tool_calls"][0]["name"] == "remember"
    requests = svc.providers[("planner", "claude")].requests
    assert requests[0].tool_choice == "remember" and requests[1].tool_choice is None
    assert len(svc.bus.events("trace.llm")) == 1  # the retry is the call that counts


# ---- embeddings ------------------------------------------------------------------------------------


EMBED_YAML = {
    "budget_usd_month": 10.0,
    "planner": {"active": "claude", "claude": {"model": "m"}},
    "embed": {
        "task": "embed",
        "active": "tei",
        "tei": {"kind": "tei", "model": "BAAI/bge-m3", "dimensions": 4},
        "openai": {"kind": "openai", "model": "text-embedding-3-small", "dimensions": 4, "price_in_per_m": 0.02},
    },
}


def test_embed_slots_need_an_openai_shaped_vendor_and_know_their_dimensions():
    cfg = GatewayConfig.model_validate(EMBED_YAML)
    embed = cfg.slots["embed"]
    assert embed.task == "embed" and embed.providers["tei"].endpoint == "http://tei:80/v1"
    assert embed.providers["tei"].dimensions == 4 and cfg.slots["planner"].task == "complete"
    with pytest.raises(ValidationError, match="cannot embed"):
        GatewayConfig.model_validate({"embed": {"task": "embed", "active": "c", "c": {"kind": "claude", "model": "m"}}})
    from gateway.providers import OpenAIEmbeddingsProvider

    p = build_provider("tei", embed.providers["tei"], {}, task="embed")
    assert isinstance(p, OpenAIEmbeddingsProvider) and p.request_dimensions is None  # TEI returns its native size
    o = build_provider("openai", embed.providers["openai"], {"OPENAI_API_KEY": "k"}, task="embed")
    assert isinstance(o, OpenAIEmbeddingsProvider) and o.request_dimensions == 4  # OpenAI is asked for the slot's size


async def test_embeddings_provider_posts_to_v1_embeddings_and_keeps_the_order():
    from gateway.providers import OpenAIEmbeddingsProvider

    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"], seen["body"] = str(request.url), json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "model": "bge-m3",
                "data": [
                    {"index": 1, "embedding": [0.0, 1.0, 0.0, 0.0]},
                    {"index": 0, "embedding": [1.0, 0.0, 0.0, 0.0]},
                ],
                "usage": {"prompt_tokens": 9, "total_tokens": 9},
            },
        )

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    p = OpenAIEmbeddingsProvider("tei", "BAAI/bge-m3", "http://tei:80/v1/", http=http)
    r = await p.embed(EmbedRequest(texts=["first", "second"]))
    assert seen["url"] == "http://tei/v1/embeddings" and seen["body"] == {  # httpx drops the default port
        "model": "BAAI/bge-m3",
        "input": ["first", "second"],
    }
    assert r.vectors == [[1.0, 0.0, 0.0, 0.0], [0.0, 1.0, 0.0, 0.0]] and r.dimensions == 4  # back in input order
    assert r.model == "bge-m3" and r.usage.input_tokens == 9


class ScriptedEmbedder:
    def __init__(self, name, model, dims):
        self.name, self.model, self.dims = name, model, dims
        self.requests = []

    async def embed(self, req):
        self.requests.append(req)
        return EmbedResult(
            vectors=[[float(i)] * self.dims for i, _ in enumerate(req.texts)],
            model=self.model,
            dimensions=self.dims,
            usage=Usage(input_tokens=5 * len(req.texts)),
        )


async def test_rpc_llm_embed_bills_input_tokens_traces_and_checks_dimensions():
    bus, kv = InMemoryBus(), InMemoryKV()
    cfg = GatewayConfig.model_validate(EMBED_YAML)
    providers = {
        ("embed", "tei"): ScriptedEmbedder("tei", "bge-m3", 4),
        ("embed", "openai"): ScriptedEmbedder("openai", "te3", 4),
    }
    svc = GatewayService(bus, cfg, kv, providers=providers, now=lambda: datetime(2026, 10, 24, tzinfo=UTC))
    await svc.start()
    reply = await bus.request("rpc.llm.embed", {"slot": "embed", "texts": ["mei", "ramen"], "cause": "r1", "hops": 1})
    assert reply["ok"] and reply["provider"] == "tei" and reply["dimensions"] == 4 and len(reply["vectors"]) == 2
    assert reply["cost_usd"] == 0.0  # local
    t = bus.events("trace.llm")[0][1]
    assert t["op"] == "embed" and t["items"] == 2 and t["hops"] == 2 and t["usage"]["input_tokens"] == 10
    usage = await bus.request("rpc.llm.usage", {})
    assert usage["calls"] == 1 and usage["input_tokens"] == 10 and usage["output_tokens"] == 0

    bad = await bus.request("rpc.llm.embed", {"slot": "planner", "texts": ["x"]})
    assert not bad["ok"] and "is a complete slot" in bad["error"]
    bad = await bus.request("rpc.llm.complete", {"slot": "embed", "messages": [{"role": "user", "content": "x"}]})
    assert not bad["ok"] and "is a embed slot" in bad["error"]
    bad = await bus.request("rpc.llm.embed", {"texts": ["", "x"]})
    assert not bad["ok"] and "non-empty" in bad["error"]

    svc.providers[("embed", "tei")] = ScriptedEmbedder("tei", "other", 8)  # a provider with the wrong size
    bad = await bus.request("rpc.llm.embed", {"texts": ["x"]})
    assert not bad["ok"] and "8 dimensions, the slot expects 4" in bad["error"]


# ---- decide -----------------------------------------------------------------------------------------


DECIDE_YAML = {
    "budget_usd_month": 10.0,
    "decide": {
        "task": "decide",
        "active": "tei",
        "tei": {"kind": "tei", "model": "BAAI/bge-reranker-v2-m3", "endpoint": "http://tei-rerank:80", "floor": 0.1},
        "vllm": {"kind": "vllm", "model": "/model", "price_in_per_m": 1.0, "price_out_per_m": 2.0},
    },
}
CANDIDATES = [
    {"id": "places/ramen-place-xinyi.md", "text": "ramen-place-xinyi, place. Ramen shop; usual order is the shoyu."},
    {"id": "people/mei.md", "text": "mei (小美), person. 朋友，預計12月搬到台南。"},
    {"id": "routines/dentist-appointment.md", "text": "dentist-appointment, routine"},
]


def test_decide_slots_take_a_reranker_or_any_chat_model():
    from gateway.providers import TeiRerankProvider, ToolDecideProvider

    cfg = GatewayConfig.model_validate(DECIDE_YAML)
    slot = cfg.slots["decide"]
    assert slot.task == "decide" and slot.providers["tei"].floor == 0.1 and slot.providers["vllm"].floor is None
    assert isinstance(build_provider("tei", slot.providers["tei"], {}, task="decide"), TeiRerankProvider)
    tool = build_provider("vllm", slot.providers["vllm"], {}, task="decide")
    assert isinstance(tool, ToolDecideProvider) and tool.inner.name == "vllm"


async def test_tei_reranker_posts_to_rerank_at_the_root_and_maps_indexes_back():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"], seen["body"] = str(request.url), json.loads(request.content)
        return httpx.Response(200, json=[{"index": 1, "score": 0.91}, {"index": 0, "score": 0.12}])  # index 2 missing

    from gateway.providers import TeiRerankProvider

    p = TeiRerankProvider(
        "tei",
        "bge-reranker-v2-m3",
        "http://tei-rerank:80/v1",
        http=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )
    r = await p.decide(DecideRequest(query="who is moving", candidates=CANDIDATES))
    assert seen["url"] == "http://tei-rerank/rerank" and seen["body"]["query"] == "who is moving"
    assert seen["body"]["texts"] == [c["text"] for c in CANDIDATES] and seen["body"]["raw_scores"] is False
    assert [(s.id, s.score) for s in r.ranked()] == [
        ("people/mei.md", 0.91),
        ("places/ramen-place-xinyi.md", 0.12),
        ("routines/dentist-appointment.md", 0.0),
    ]
    assert r.usage.input_tokens == 0  # nothing to bill


async def test_tool_decide_provider_scores_through_the_forced_tool_and_retries_unforced():
    from gateway.providers import ToolDecideProvider

    sheet = {
        "scores": [
            {"id": "people/mei.md", "score": 0.95},
            {"id": "places/ramen-place-xinyi.md", "score": 0.1},
            {"id": "ghost.md", "score": 1},
        ]
    }
    inner = ScriptedProvider(
        "vllm",
        "/model",
        [
            CompletionResult(
                model="/model",
                tool_calls=[ToolCall(id="t1", name="score_candidates", input=sheet)],
                stop_reason="tool_use",
                usage=Usage(input_tokens=400, output_tokens=60),
            )
        ],
    )
    p = ToolDecideProvider("vllm", inner, "/model")
    r = await p.decide(DecideRequest(query="the friend who is moving south", candidates=CANDIDATES, cause="m1", hops=1))
    req = inner.requests[0]
    assert req.tool_choice == "score_candidates" and req.tools[0].name == "score_candidates" and req.temperature == 0.0
    assert "- id: people/mei.md\n  mei (小美)" in req.messages[0].content and req.cause == "m1" and req.hops == 1
    assert [(s.id, s.score) for s in r.ranked()] == [
        ("people/mei.md", 0.95),
        ("places/ramen-place-xinyi.md", 0.1),
        ("routines/dentist-appointment.md", 0.0),
    ]
    assert r.usage.input_tokens == 400 and r.model == "/model"

    inner = ScriptedProvider(
        "vllm",
        "/model",
        [
            ProviderError("vllm: tool_choice is not supported"),
            CompletionResult(
                model="/model",
                tool_calls=[ToolCall(id="t2", name="score_candidates", input={"scores": []})],
                stop_reason="tool_use",
            ),
        ],
    )
    r = await ToolDecideProvider("vllm", inner, "/model").decide(DecideRequest(query="q", candidates=CANDIDATES))
    assert inner.requests[1].tool_choice is None and all(s.score == 0.0 for s in r.scores)

    inner = ScriptedProvider("vllm", "/model", [CompletionResult(model="/model", text="I think mei.")])
    with pytest.raises(ProviderError, match="did not call score_candidates"):
        await ToolDecideProvider("vllm", inner, "/model").decide(DecideRequest(query="q", candidates=CANDIDATES))


async def test_rpc_llm_decide_bills_tokens_and_traces_items():
    bus, kv = InMemoryBus(), InMemoryKV()
    cfg = GatewayConfig.model_validate({**DECIDE_YAML, "decide": {**DECIDE_YAML["decide"], "active": "vllm"}})
    sheet = {"scores": [{"id": "people/mei.md", "score": 0.9}]}
    inner = ScriptedProvider(
        "vllm",
        "/model",
        [
            CompletionResult(
                model="/model",
                tool_calls=[ToolCall(id="t1", name="score_candidates", input=sheet)],
                stop_reason="tool_use",
                usage=Usage(input_tokens=1000, output_tokens=500),
            )
        ],
    )
    from gateway.providers import ToolDecideProvider

    svc = GatewayService(
        bus,
        cfg,
        kv,
        providers={("decide", "vllm"): ToolDecideProvider("vllm", inner, "/model")},
        now=lambda: datetime(2026, 10, 25, tzinfo=UTC),
    )
    await svc.start()
    reply = await bus.request("rpc.llm.decide", {"query": "who is moving", "candidates": CANDIDATES, "cause": "m2"})
    assert reply["ok"] and reply["provider"] == "vllm" and reply["floor"] is None  # vllm names no floor here
    assert reply["cost_usd"] == pytest.approx(0.002)  # 1000*1 + 500*2 per M
    assert {s["id"]: s["score"] for s in reply["scores"]}["people/mei.md"] == 0.9
    t = bus.events("trace.llm")[0][1]
    assert t["op"] == "decide" and t["items"] == 3 and t["cause"] == "m2" and t["usage"]["output_tokens"] == 500
    bad = await bus.request(
        "rpc.llm.decide", {"query": "q", "candidates": [{"id": "a", "text": "x"}, {"id": "a", "text": "y"}]}
    )
    assert not bad["ok"] and "unique" in bad["error"]
    bad = await bus.request("rpc.llm.decide", {"slot": "planner", "query": "q", "candidates": CANDIDATES})
    assert not bad["ok"] and "unknown slot" in bad["error"]


async def test_rpc_llm_config_describes_slots_with_key_states_and_never_a_key():
    bus = InMemoryBus()
    cfg = _config(shadow="local")
    providers = {
        ("planner", "claude"): ScriptedProvider("claude", "claude-sonnet-5-5", []),
        ("planner", "local"): ScriptedProvider("local", "qwen", []),
    }
    svc = GatewayService(bus, cfg, InMemoryKV(), providers=providers, env={"ANTHROPIC_API_KEY": "sk-ant-secret"})
    await svc.start()
    reply = await bus.request("rpc.llm.config", {})
    assert reply["ok"] and reply["budget_usd_month"] == 10.0 and list(reply["slots"]) == ["planner"]
    slot = reply["slots"]["planner"]
    assert slot["task"] == "complete" and slot["active"] == "claude" and slot["shadow"] == "local"
    claude, local = slot["providers"]["claude"], slot["providers"]["local"]
    assert claude["kind"] == "claude" and claude["key_env"] == "ANTHROPIC_API_KEY" and claude["key_state"] == "ok"
    assert claude["price_in_per_m"] == 3.0 and claude["max_tokens"] == 1024
    assert local["kind"] == "openai_compat" and local["endpoint"] == "http://ollama:11434/v1"
    assert local["key_state"] == "not-needed"
    assert claude["protocol"] == "anthropic" and local["protocol"] == "openai"  # how a coding agent is set up
    assert claude["extras"] is False and local["extras"] is False  # no headers or extra_body: an agent can use it
    assert "secret" not in str(reply)
    # the supervisor reads this same reply for the coding agents' model (supervisor.schemas.GatewaySlots)
    from supervisor.schemas import GatewaySlots

    read = GatewaySlots.model_validate(reply).slots["planner"]
    assert read.active == "claude" and read.providers["claude"].key_env == "ANTHROPIC_API_KEY"
    assert read.providers["local"].endpoint == "http://ollama:11434/v1"

    bare = GatewayService(bus, cfg, InMemoryKV(), providers=providers, env={})
    assert (await bare.describe({})).slots["planner"].providers["claude"].key_state == "missing"


# ---- streaming ---------------------------------------------------------------------------------------


async def test_text_streamer_batches_pieces_and_ends_with_a_done_frame():
    from gateway.stream import TextStreamer

    bus = InMemoryBus()
    s = TextStreamer(bus, cause="m1", slot="planner", provider="claude", flush_ms=20, flush_chars=10)
    await s.on_text("Hel")
    await s.on_text("lo ")  # 6 chars: below the batch size, so it waits for the tick
    assert bus.events("stream.llm") == []
    await asyncio.sleep(0.06)
    await s.on_text("world, and more")  # over the batch size: sent at once
    await s.close()
    await s.close()  # idempotent
    frames = [d for _, d in bus.events("stream.llm")]
    assert [f["text"] for f in frames] == ["Hello ", "world, and more", ""]
    assert [f["seq"] for f in frames] == [1, 2, 3] and [f["done"] for f in frames] == [False, False, True]
    assert {f["cause"] for f in frames} == {"m1"} and len({f["request"] for f in frames}) == 1
    assert frames[0]["slot"] == "planner" and frames[0]["provider"] == "claude"
    assert {f["thinking"] for f in frames} == {""}


async def test_text_streamer_sends_the_thinking_in_the_same_frames_and_never_as_text():
    from gateway.stream import TextStreamer

    bus = InMemoryBus()
    s = TextStreamer(bus, cause="m1", slot="planner", provider="vllm", flush_ms=20, flush_chars=10)
    await s.on_thinking("The user ")  # 9 chars: waits for the tick
    assert bus.events("stream.llm") == []
    await s.on_thinking("says hi.")  # 17 together: over the batch size, sent at once
    await s.on_text("Hi!")
    await s.close()
    frames = [d for _, d in bus.events("stream.llm")]
    assert [(f["thinking"], f["text"], f["done"]) for f in frames] == [
        ("The user says hi.", "", False),
        ("", "Hi!", True),
    ]


class Sink:
    """What a provider streams into, kept (gateway.stream.TextStreamer in production)."""

    def __init__(self):
        self.text, self.thinking = [], []

    async def on_text(self, text):
        self.text.append(text)

    async def on_thinking(self, text):
        self.thinking.append(text)


class StreamingProvider(ScriptedProvider):
    """A provider that can stream: hands its thinking, then the text over in pieces before answering whole."""

    def __init__(self, name, model, results, pieces=("Hi ", "there"), thoughts=()):
        super().__init__(name, model, results)
        self.pieces = pieces
        self.thoughts = thoughts
        self.streamed = 0

    async def complete(self, req, sink=None):
        if sink is not None:
            self.streamed += 1
            for thought in self.thoughts:
                await sink.on_thinking(thought)
            for piece in self.pieces:
                await sink.on_text(piece)
        return await super().complete(req)


async def test_rpc_llm_complete_streams_the_text_when_asked_and_only_for_a_known_cause():
    bus, kv = InMemoryBus(), InMemoryKV()
    active = StreamingProvider("claude", "claude-sonnet-5-5", [_result("Hi there")] * 3)
    shadow = ScriptedProvider("local", "qwen", [_result("shadow")] * 3)  # written before streaming: one argument
    svc = GatewayService(
        bus,
        _config(shadow="local"),
        kv,
        providers={("planner", "claude"): active, ("planner", "local"): shadow},
        now=lambda: datetime(2026, 10, 26, tzinfo=UTC),
    )
    await svc.start()
    msgs = [{"role": "user", "content": "hi"}]

    reply = await bus.request("rpc.llm.complete", {"messages": msgs, "cause": "ev1", "stream": True})
    await svc.drain()
    assert reply["ok"] and reply["text"] == "Hi there"
    frames = [d for _, d in bus.events("stream.llm")]
    assert "".join(f["text"] for f in frames) == "Hi there" and frames[-1]["done"] is True
    assert {f["cause"] for f in frames} == {"ev1"} and len({f["request"] for f in frames}) == 1
    assert active.streamed == 1 and len(shadow.requests) == 1  # the shadow ran, whole, never streamed

    await bus.request("rpc.llm.complete", {"messages": msgs, "stream": True})  # no cause: nothing to match by
    await bus.request("rpc.llm.complete", {"messages": msgs, "cause": "ev2"})  # not asked
    await svc.drain()
    assert len(bus.events("stream.llm")) == len(frames) and active.streamed == 1


async def test_rpc_llm_complete_streams_the_thinking_before_the_text():
    bus, kv = InMemoryBus(), InMemoryKV()
    thought = "A greeting: one short line back is all it needs. "  # over the batch size: its own frame, at once
    active = StreamingProvider("local", "qwen", [_result("Hi there")], thoughts=(thought,))
    svc = GatewayService(
        bus,
        _config(active="local"),
        kv,
        providers={("planner", "local"): active},
        now=lambda: datetime(2026, 10, 26, tzinfo=UTC),
    )
    await svc.start()
    reply = await bus.request(
        "rpc.llm.complete", {"messages": [{"role": "user", "content": "hi"}], "cause": "ev1", "stream": True}
    )
    await svc.drain()
    assert reply["ok"] and reply["text"] == "Hi there"  # the thinking never reaches the reply
    frames = [d for _, d in bus.events("stream.llm")]
    assert [(f["thinking"], f["text"], f["done"]) for f in frames] == [(thought, "", False), ("", "Hi there", True)]


async def test_openai_compat_streams_when_given_a_sink_and_reassembles_the_tool_call():
    seen = {}
    sse = "\n".join(
        [
            'data: {"model":"qwen2.5:14b","choices":[{"index":0,"delta":{"role":"assistant","content":"Hel"}}]}',
            "",
            'data: {"choices":[{"index":0,"delta":{"content":"lo"}}]}',
            "",
            ": keep-alive",
            'data: {"choices":[{"index":0,"delta":{"tool_calls":[{"index":0,"id":"call_1","function":{"name":"remember","arguments":"{\\"no"}}]}}]}',
            'data: {"choices":[{"index":0,"delta":{"tool_calls":[{"index":0,"function":{"arguments":"te\\": \\"mei\\"}"}}]}}]}',
            'data: {"choices":[{"index":0,"delta":{},"finish_reason":"tool_calls"}]}',
            'data: {"choices":[],"usage":{"prompt_tokens":12,"completion_tokens":5}}',
            "data: [DONE]",
            "",
        ]
    )

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content)
        if not seen["body"].get("stream"):  # the plain path still asks for one JSON document
            return httpx.Response(200, json={"choices": [{"message": {"content": "Hello"}, "finish_reason": "stop"}]})
        return httpx.Response(200, content=sse.encode(), headers={"content-type": "text/event-stream"})

    sink = Sink()
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    p = OpenAICompatProvider("local", "qwen2.5:14b", "http://ollama:11434/v1", http=http)
    r = await p.complete(CompletionRequest(messages=[{"role": "user", "content": "x"}], tools=[REMEMBER_TOOL]), sink)
    assert seen["body"]["stream"] is True and seen["body"]["stream_options"] == {"include_usage": True}
    assert sink.text == ["Hel", "lo"] and sink.thinking == [] and r.text == "Hello"
    assert r.tool_calls == [ToolCall(id="call_1", name="remember", input={"note": "mei"})]
    assert r.stop_reason == "tool_use" and r.usage.input_tokens == 12 and r.usage.output_tokens == 5
    assert r.model == "qwen2.5:14b"

    plain = await p.complete(CompletionRequest(messages=[{"role": "user", "content": "x"}]))  # the old path, unchanged
    assert "stream" not in seen["body"] and plain.text == "Hello"  # the mock answers the same bytes either way


async def test_openai_compat_sends_reasoning_deltas_to_the_thinking_and_keeps_them_out_of_the_reply():
    sse = "\n".join(
        [
            'data: {"model":"/model","choices":[{"index":0,"delta":{"role":"assistant","reasoning_content":"The user"}}]}',
            'data: {"choices":[{"index":0,"delta":{"reasoning":" says hi."}}]}',  # newer vLLM, Ollama, OpenRouter
            'data: {"choices":[{"index":0,"delta":{"content":"\\n\\nHi!"}}]}',
            'data: {"choices":[{"index":0,"delta":{},"finish_reason":"stop"}]}',
            "data: [DONE]",
            "",
        ]
    )
    http = httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(200, content=sse.encode(), headers={"content-type": "text/event-stream"})
        )
    )
    sink = Sink()
    p = OpenAICompatProvider("vllm", "/model", "http://vllm:8000/v1", http=http)
    r = await p.complete(CompletionRequest(messages=[{"role": "user", "content": "hi"}]), sink)
    assert sink.thinking == ["The user", " says hi."] and sink.text == ["\n\nHi!"] and r.text == "\n\nHi!"


async def test_claude_provider_streams_through_the_sdk_helper_when_given_a_sink():
    final = SimpleNamespace(
        content=[SimpleNamespace(type="text", text="hi there")],
        stop_reason="end_turn",
        model="claude-sonnet-5-5",
        usage=SimpleNamespace(input_tokens=3, output_tokens=2),
    )

    class FakeStream:
        def __init__(self, kwargs):
            self.kwargs = kwargs

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        @property
        async def text_stream(self):
            for piece in ("hi ", "there"):
                yield piece

        async def get_final_message(self):
            return final

    class StreamingMessages(FakeMessages):
        def stream(self, **kwargs):
            self.stream_kwargs = kwargs
            return FakeStream(kwargs)

    client = SimpleNamespace(messages=StreamingMessages(final))
    p = ClaudeProvider("claude", "claude-sonnet-5-5", api_key="k", client=client)
    sink = Sink()
    r = await p.complete(CompletionRequest(system="S", messages=[{"role": "user", "content": "x"}], timeout=9), sink)
    assert sink.text == ["hi ", "there"] and r.text == "hi there" and r.usage.output_tokens == 2
    assert client.messages.stream_kwargs["system"] == "S" and client.messages.stream_kwargs["timeout"] == 9
    assert client.messages.kwargs is None  # create() was not used
    await p.complete(CompletionRequest(messages=[{"role": "user", "content": "x"}]))
    assert client.messages.kwargs is not None  # without a sink: create(), as before


# ---- the vendor's model list, and a choice made in Settings ---------------------------------------------


def test_openai_models_reads_what_each_vendor_adds_newest_first():
    from gateway.providers.openai_compat import parse_openai_models

    models = parse_openai_models(
        {
            "data": [
                {"id": "old", "created": 1_700_000_000},
                {
                    "id": "anthropic/claude-opus-5-5",
                    "created": 1_780_000_000,
                    "name": "Claude Opus 5.5",
                    "context_length": 1_000_000,
                    "pricing": {"prompt": "0.000004", "completion": "0.00002"},
                },
                {"id": "/model", "max_model_len": 32768},
                {"object": "model"},
            ]
        }
    )
    assert [m.id for m in models] == ["anthropic/claude-opus-5-5", "old", "/model"]
    top = models[0]
    assert top.name == "Claude Opus 5.5" and top.context == 1_000_000 and top.created.startswith("2026-")
    assert top.price_in_per_m == 4.0 and top.price_out_per_m == 20.0
    assert models[1].price_in_per_m is None and models[2].context == 32768 and models[2].created is None


async def test_openai_compat_lists_models_with_its_key_and_claude_through_the_sdk():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"], seen["auth"] = str(request.url), request.headers.get("authorization")
        return httpx.Response(200, json={"data": [{"id": "gpt-5-mini", "created": 2}, {"id": "gpt-5", "created": 3}]})

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    p = OpenAIProvider("openai", "gpt-5-mini", endpoint="https://api.openai.com/v1", api_key="k", http=http)
    assert [m.id for m in await p.models()] == ["gpt-5", "gpt-5-mini"]
    assert seen == {"url": "https://api.openai.com/v1/models", "auth": "Bearer k"}
    with pytest.raises(ProviderError, match="no API key"):
        await OpenAIProvider("openai", "m", endpoint="https://x/v1", require_key=True, http=http).models()

    class Models:
        def list(self):
            async def pages():
                yield SimpleNamespace(
                    id="claude-opus-5-5",
                    display_name="Claude Opus 5.5",
                    created_at=datetime(2026, 9, 1, tzinfo=UTC),
                    max_input_tokens=1_000_000,
                )
                yield SimpleNamespace(id="claude-next-9", display_name="Claude Next", created_at=None)

            return pages()

    claude = ClaudeProvider("claude", "claude-sonnet-5-5", api_key="k", client=SimpleNamespace(models=Models()))
    opus, unknown = await claude.models()
    assert opus.name == "Claude Opus 5.5" and opus.context == 1_000_000 and opus.created.startswith("2026-09-01")
    assert (opus.price_in_per_m, opus.price_out_per_m) == (4.0, 20.0)  # prices.py: the Models API lists none
    assert unknown.price_in_per_m is None and unknown.context is None


def test_known_price_takes_a_dated_id_to_its_family_and_never_guesses():
    from gateway.prices import known_price

    assert known_price("claude", "claude-haiku-4-5-20251001") == (1.0, 5.0)
    assert known_price("claude", "claude-opus-5-5") == (4.0, 20.0) != known_price("claude", "claude-opus-5")
    assert known_price("claude", "claude-opus-9") is None and known_price("openai", "claude-opus-5-5") is None
    assert known_price("claude", "claude-opus-5-6") is None and known_price("claude", "claude-fable-5-3") is None


class ListingProvider(ScriptedProvider):
    def __init__(self, name, model, listed):
        super().__init__(name, model, [])
        self.listed = listed

    async def models(self):
        if isinstance(self.listed, Exception):
            raise self.listed
        return self.listed


async def _choosing_service(kv=None, listed=None):
    from gateway.schemas import ModelInfo

    built = []

    def build(name, cfg, env, task):
        built.append((name, cfg.model))
        return ListingProvider(name, cfg.model, [])

    if listed is None:
        listed = [ModelInfo(id="claude-opus-5-5", name="Claude Opus 5.5"), ModelInfo(id="claude-next-9")]
    providers = {
        ("planner", "claude"): ListingProvider("claude", "claude-sonnet-5-5", listed),
        ("planner", "local"): ScriptedProvider("local", "qwen", []),
    }
    bus = InMemoryBus()
    env = {"ANTHROPIC_API_KEY": "k"}
    svc = GatewayService(bus, _config(), kv or InMemoryKV(), providers=providers, env=env, build=build)
    await svc.start()
    return svc, bus, built


async def test_rpc_llm_models_asks_the_vendor_and_keeps_the_current_model_in_the_list():
    svc, bus, _ = await _choosing_service()
    reply = await bus.request("rpc.llm.models", {"slot": "planner", "provider": "claude"})
    assert reply["ok"] and reply["listed"] and reply["current"] == "claude-sonnet-5-5"
    assert [m["id"] for m in reply["models"]][:2] == ["claude-sonnet-5-5", "claude-opus-5-5"]  # current first: unlisted
    bare = await bus.request("rpc.llm.models", {"slot": "planner", "provider": "local"})  # no list to ask
    assert bare["ok"] and not bare["listed"] and [m["id"] for m in bare["models"]] == ["qwen"]
    bad = await bus.request("rpc.llm.models", {"slot": "planner", "provider": "nope"})
    assert not bad["ok"] and "no provider 'nope'" in bad["error"]

    down, bus2, _ = await _choosing_service(listed=ProviderError("claude: AuthenticationError: bad key"))
    failed = await bus2.request("rpc.llm.models", {"slot": "planner", "provider": "claude"})
    assert not failed["ok"] and "bad key" in failed["error"]


async def test_rpc_llm_config_set_changes_who_answers_and_on_which_model_and_survives_a_restart():
    kv = InMemoryKV()
    svc, bus, built = await _choosing_service(kv)
    reply = await bus.request(
        "rpc.llm.config.set", {"slot": "planner", "provider": "claude", "model": "claude-opus-5-5"}
    )
    claude = reply["slots"]["planner"]["providers"]["claude"]
    assert reply["ok"] and claude["model"] == "claude-opus-5-5" and claude["seed_model"] == "claude-sonnet-5-5"
    assert (claude["price_in_per_m"], claude["price_out_per_m"], claude["price_known"]) == (4.0, 20.0, True)
    assert built == [("claude", "claude-opus-5-5")] and svc.providers[("planner", "claude")].model == "claude-opus-5-5"

    reply = await bus.request("rpc.llm.config.set", {"slot": "planner", "active": "local"})
    assert reply["slots"]["planner"]["active"] == "local" and reply["slots"]["planner"]["seed_active"] == "claude"
    svc.providers[("planner", "local")].results = [_result()]
    done = await bus.request("rpc.llm.complete", {"messages": [{"role": "user", "content": "hi"}]})
    assert done["ok"] and done["provider"] == "local"

    again, bus2, built2 = await _choosing_service(kv)  # a restart: the seed again, then what was chosen
    planner = (await again.describe({})).slots["planner"]
    assert planner.active == "local" and planner.providers["claude"].model == "claude-opus-5-5"
    assert built2 == [("claude", "claude-opus-5-5")]

    await bus2.request("rpc.llm.config.set", {"slot": "planner", "active": "claude"})  # back to the seed: nothing kept
    await bus2.request("rpc.llm.config.set", {"slot": "planner", "provider": "claude", "model": "claude-sonnet-5-5"})
    assert await kv.get("config/choices") == {"slots": {}}
    assert (await again.describe({})).slots["planner"].providers["claude"].price_in_per_m == 3.0


async def test_rpc_llm_config_set_says_when_a_price_is_not_known_and_refuses_what_cannot_be():
    svc, bus, _ = await _choosing_service()
    reply = await bus.request("rpc.llm.config.set", {"slot": "planner", "provider": "claude", "model": "claude-next-9"})
    claude = reply["slots"]["planner"]["providers"]["claude"]
    assert claude["price_known"] is False and claude["price_in_per_m"] == 0.0

    for change, why in (
        ({"slot": "planner"}, "nothing to change"),
        ({"slot": "planner", "model": "x"}, "both"),
        ({"slot": "nope", "active": "claude"}, "unknown slot"),
        ({"slot": "planner", "active": "nope"}, "no provider 'nope'"),
        ({"slot": "planner", "provider": "claude", "model": "whisper-1"}, "does not list"),
    ):
        bad = await bus.request("rpc.llm.config.set", change)
        assert not bad["ok"] and why in bad["error"], bad

    shadowed = GatewayService(InMemoryBus(), _config(shadow="local"), InMemoryKV(), providers=svc.providers, env={})
    with pytest.raises(ValueError, match="shadows"):
        await shadowed.set_config({"slot": "planner", "active": "local"})


async def test_an_embed_slot_takes_no_choice():
    cfg = GatewayConfig.model_validate(
        {
            "embed": {
                "task": "embed",
                "active": "tei",
                "tei": {"kind": "tei", "model": "BAAI/bge-m3", "dimensions": 1024},
            }
        }
    )
    bus = InMemoryBus()
    svc = GatewayService(bus, cfg, InMemoryKV(), env={})
    await svc.start()
    bad = await bus.request("rpc.llm.config.set", {"slot": "embed", "provider": "tei", "model": "other"})
    assert not bad["ok"] and "one model" in bad["error"]
    assert (await svc.describe({})).slots["embed"].locked
    listed = await bus.request("rpc.llm.models", {"slot": "embed", "provider": "tei"})
    assert listed["ok"] and not listed["listed"] and [m["id"] for m in listed["models"]] == ["BAAI/bge-m3"]


def test_openai_models_takes_no_price_from_a_marker_and_no_date_from_nonsense():
    from gateway.providers.openai_compat import parse_openai_models

    ms, auto = parse_openai_models(
        {
            "data": [
                {"id": "openrouter/auto", "created": 5, "pricing": {"prompt": "-1", "completion": "nan"}},
                {"id": "ms", "created": 1_780_000_000_000_000},
            ]
        }
    )
    assert ms.id == "ms" and ms.created is None
    assert auto.price_in_per_m is None and auto.price_out_per_m is None


async def test_a_change_that_cannot_be_stored_changes_nothing():
    class DownKV(InMemoryKV):
        async def put(self, key, value):
            raise RuntimeError("kv is down")

    svc, bus, _ = await _choosing_service(DownKV())
    bad = await bus.request("rpc.llm.config.set", {"slot": "planner", "provider": "claude", "model": "claude-opus-5-5"})
    assert not bad["ok"] and "kv is down" in bad["error"]
    bad = await bus.request("rpc.llm.config.set", {"slot": "planner", "active": "local"})
    assert not bad["ok"]
    planner = (await svc.describe({})).slots["planner"]
    assert planner.active == "claude" and planner.providers["claude"].model == "claude-sonnet-5-5"
    assert svc.providers[("planner", "claude")].model == "claude-sonnet-5-5" and not svc.choices.slots


async def test_a_provider_without_its_key_is_not_made_active_and_a_stored_price_is_learned_later():
    cfg = GatewayConfig.model_validate(
        {
            "planner": {
                "active": "local",
                "local": {"kind": "ollama", "model": "qwen"},
                "claude": {"model": "claude-sonnet-5-5"},
            }
        }
    )
    kv = InMemoryKV()
    await kv.put(
        "config/choices",
        {"slots": {"planner": {"active": "claude", "models": {"claude": {"model": "claude-opus-5-5"}}}}},
    )
    bus = InMemoryBus()
    svc = GatewayService(bus, cfg, kv, env={}, build=lambda n, c, e, t: ScriptedProvider(n, c.model, []))
    await svc.start()
    planner = (await svc.describe({})).slots["planner"]
    assert planner.active == "local"  # chosen once, but its key is gone: stay on what can answer
    claude = planner.providers["claude"]
    assert claude.model == "claude-opus-5-5" and claude.price_known and claude.price_in_per_m == 4.0
    bad = await bus.request("rpc.llm.config.set", {"slot": "planner", "active": "claude"})
    assert not bad["ok"] and "ANTHROPIC_API_KEY" in bad["error"]


async def test_a_call_out_while_the_slot_is_switched_is_traced_under_who_answered_it():
    svc, bus, _ = await _choosing_service()
    gate = asyncio.Event()

    class Slow(ScriptedProvider):
        async def complete(self, req):
            await gate.wait()
            return _result()

    svc.providers[("planner", "claude")] = Slow("claude", "claude-sonnet-5-5", [])
    call = asyncio.create_task(bus.request("rpc.llm.complete", {"messages": [{"role": "user", "content": "hi"}]}))
    await asyncio.sleep(0.01)
    assert (await bus.request("rpc.llm.config.set", {"slot": "planner", "active": "local"}))["ok"]
    gate.set()
    assert (await call)["provider"] == "claude"
    assert bus.events("trace.llm")[0][1]["provider"] == "claude"


async def test_a_local_box_keeps_the_price_its_seed_gave_it_and_a_new_model_keeps_the_open_client():
    cfg = GatewayConfig.model_validate(
        {
            "planner": {
                "active": "gpu",
                "gpu": {"kind": "vllm", "model": "a", "price_in_per_m": 1.0, "price_out_per_m": 2.0},
            }
        }
    )
    bus = InMemoryBus()
    svc = GatewayService(bus, cfg, InMemoryKV(), env={})
    await svc.start()
    http = svc.providers[("planner", "gpu")]._http = object()
    svc._listed[("planner", "gpu")] = {}
    reply = await bus.request("rpc.llm.config.set", {"slot": "planner", "provider": "gpu", "model": "b"})
    gpu = reply["slots"]["planner"]["providers"]["gpu"]
    assert (gpu["model"], gpu["price_in_per_m"], gpu["price_out_per_m"], gpu["price_known"]) == ("b", 1.0, 2.0, True)
    assert svc.providers[("planner", "gpu")].model == "b" and svc.providers[("planner", "gpu")]._http is http


def test_a_reply_that_ran_out_of_room_inside_a_tool_call_says_so():
    """Tool calls win over `stop`, but not over `length`: Main does not run the call that was cut off."""
    data = {
        "model": "gpt",
        "choices": [
            {
                "finish_reason": "length",
                "message": {
                    "content": None,
                    "tool_calls": [{"id": "c1", "function": {"name": "ask_module", "arguments": '{"day": "2026-12-2'}}],
                },
            }
        ],
    }
    got = parse_openai_response(data, "m")
    assert got.stop_reason == "max_tokens" and got.tool_calls[0].input == {"_raw": '{"day": "2026-12-2'}
