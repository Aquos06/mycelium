"""Anything with /v1/chat/completions: the generic provider every OpenAI-shaped vendor builds on.

Converts the Anthropic-shaped request to the OpenAI shape and the response back:

    system                      -> a leading {"role": "system"} message
    assistant tool_use blocks   -> message.tool_calls [{type: function, function: {name, arguments: json}}]
    user tool_result blocks     -> {"role": "tool", "tool_call_id", "content"}
    a user's picture            -> one user message of parts: {"type": "image_url"} beside its {"type": "text"}
    a user's PDF                -> a line saying one was attached: these vendors do not read a PDF in a message
    tools[].input_schema        -> tools[].function.parameters
    finish_reason               -> stop_reason (stop/tool_calls/length -> end_turn/tool_use/max_tokens)

Vendor classes (openai.py, ollama.py, vllm.py) override the little that differs; cloud vendors
without quirks (groq, deepseek, mistral, ...) use this class directly with their kind's defaults.
"""

from __future__ import annotations

import json
import math
from collections.abc import AsyncIterator, Mapping
from datetime import UTC, datetime
from typing import Any

from ..schemas import CompletionRequest, CompletionResult, ModelInfo, ToolCall, Usage
from .base import ProviderError, StreamSink

_FINISH = {"stop": "end_turn", "tool_calls": "tool_use", "length": "max_tokens"}


def to_openai_messages(system: str, messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    if system:
        out.append({"role": "system", "content": system})
    for m in messages:
        role, content = m["role"], m["content"]
        if isinstance(content, str):
            out.append({"role": role, "content": content})
            continue
        if role == "assistant":
            text = "".join(b.get("text", "") for b in content if b.get("type") == "text")
            calls = [
                {
                    "id": b["id"],
                    "type": "function",
                    "function": {"name": b["name"], "arguments": json.dumps(b.get("input") or {})},
                }
                for b in content
                if b.get("type") == "tool_use"
            ]
            msg: dict[str, Any] = {"role": "assistant", "content": text or None}
            if calls:
                msg["tool_calls"] = calls
            out.append(msg)
        else:
            # What a user said is one user message, however many blocks it came in (a file's words and the question
            # about it, Main's note after his message): two user messages in a row is what a strict chat template
            # refuses. With a picture in it the message is a list of parts, otherwise one string.
            seen = any(b.get("type") in ("image", "document") for b in content)
            parts: list[dict[str, Any]] = []
            for b in content:
                if b.get("type") in ("text", "image", "document"):
                    parts.append(_part(b))
                elif b.get("type") == "tool_result":
                    c = b.get("content")
                    out.append(
                        {
                            "role": "tool",
                            "tool_call_id": b["tool_use_id"],
                            "content": c if isinstance(c, str) else json.dumps(c, default=str),
                        }
                    )
            if parts and not seen:
                out.append({"role": "user", "content": "\n\n".join(p["text"] for p in parts)})
            elif parts:
                out.append({"role": "user", "content": parts})
    return out


def _part(block: dict[str, Any]) -> dict[str, Any]:
    """One block of a user's message that has a file in it, as a chat-completions content part."""
    if block.get("type") == "image":
        src = block.get("source") or {}
        return {"type": "image_url", "image_url": {"url": f"data:{src.get('media_type')};base64,{src.get('data')}"}}
    if block.get("type") == "document":
        name = block.get("title") or "a PDF"
        return {"type": "text", "text": f"(A PDF was attached, {name}. This model cannot read a PDF: say so.)"}
    return {"type": "text", "text": block.get("text", "")}


def to_openai_tools(tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "type": "function",
            "function": {
                "name": t["name"],
                "description": t.get("description", ""),
                "parameters": t["input_schema"],
            },
        }
        for t in tools
    ]


def parse_openai_response(data: Mapping[str, Any], model: str) -> CompletionResult:
    choices = data.get("choices") or []
    if not choices:
        raise ProviderError("no choices in response")
    msg = choices[0].get("message") or {}
    calls: list[ToolCall] = []
    for tc in msg.get("tool_calls") or []:
        fn = tc.get("function") or {}
        raw = fn.get("arguments") or "{}"
        try:
            args = json.loads(raw) if isinstance(raw, str) else dict(raw)
        except json.JSONDecodeError:
            args = {"_raw": raw}
        calls.append(ToolCall(id=str(tc.get("id") or f"call_{len(calls)}"), name=fn.get("name", ""), input=args))
    usage = data.get("usage") or {}
    finish = choices[0].get("finish_reason")
    return CompletionResult(
        text=msg.get("content") or "",
        tool_calls=calls,
        # tool calls win: some servers (Ollama) report finish_reason=stop while returning tool calls. Except over
        # running out of room: the last call is then cut off, and Main must be told so to not run it
        stop_reason="max_tokens" if finish == "length" else "tool_use" if calls else _FINISH.get(finish, "end_turn"),
        model=str(data.get("model") or model),
        usage=Usage(
            input_tokens=int(usage.get("prompt_tokens") or 0), output_tokens=int(usage.get("completion_tokens") or 0)
        ),
    )


async def collect_sse(lines: AsyncIterator[str], sink: StreamSink) -> dict[str, Any]:
    """A `stream: true` response, reassembled into the shape parse_openai_response reads.

    Content deltas go to `sink.on_text` as they arrive and are joined; reasoning deltas go to `sink.on_thinking`
    and nowhere else (vLLM with a reasoning parser and DeepSeek name them `reasoning_content`, newer vLLM,
    Ollama and OpenRouter `reasoning`); tool-call deltas are keyed by `index` and
    their `arguments` fragments concatenated (that is how every OpenAI-shaped server streams a call); the
    last chunk carries `usage` when `stream_options.include_usage` was honoured, and finish_reason comes on
    the last chunk of the choice.
    """
    content: list[str] = []
    calls: dict[int, dict[str, Any]] = {}
    finish: str | None = None
    usage: dict[str, Any] = {}
    model: str | None = None
    async for line in lines:
        if not line.startswith("data:"):
            continue
        payload = line[5:].strip()
        if not payload or payload == "[DONE]":
            if payload == "[DONE]":
                break
            continue
        try:
            chunk = json.loads(payload)
        except json.JSONDecodeError:
            continue  # a keep-alive or a partial line: nothing to read
        model = chunk.get("model") or model
        if chunk.get("usage"):
            usage = chunk["usage"]
        for choice in chunk.get("choices") or []:
            delta = choice.get("delta") or {}
            thought = delta.get("reasoning_content") or delta.get("reasoning")
            if thought and isinstance(thought, str):
                await sink.on_thinking(thought)
            piece = delta.get("content")
            if piece:
                content.append(piece)
                await sink.on_text(piece)
            for tc in delta.get("tool_calls") or []:
                slot = calls.setdefault(
                    int(tc.get("index") or 0), {"id": None, "function": {"name": "", "arguments": ""}}
                )
                if tc.get("id"):
                    slot["id"] = tc["id"]
                fn = tc.get("function") or {}
                if fn.get("name"):
                    slot["function"]["name"] = fn["name"]
                if fn.get("arguments"):
                    slot["function"]["arguments"] += fn["arguments"]
            if choice.get("finish_reason"):
                finish = choice["finish_reason"]
    tool_calls = [calls[i] for i in sorted(calls)]
    return {
        "model": model,
        "usage": usage,
        "choices": [
            {
                "finish_reason": finish,
                "message": {"content": "".join(content) or None, "tool_calls": tool_calls or None},
            }
        ],
    }


def _per_million(per_token: Any) -> float | None:
    """USD per token -> per million. None for no price and for a marker that is not one (OpenRouter lists
    "-1" on its routers, whose price depends on where the call lands)."""
    try:
        price = float(per_token) * 1_000_000
    except (TypeError, ValueError):
        return None
    return round(price, 6) if math.isfinite(price) and price >= 0 else None


def _created(seconds: int) -> str | None:
    try:
        return datetime.fromtimestamp(seconds, UTC).isoformat() if seconds > 0 else None
    except (ValueError, OverflowError, OSError):  # milliseconds, or nonsense: the model is still a model
        return None


def parse_openai_models(data: Mapping[str, Any]) -> list[ModelInfo]:
    """GET /models as every OpenAI-shaped server answers it: {data: [{id, created?}]}, newest first.

    The extras are read where a vendor gives them: OpenRouter's `name`, `context_length` and `pricing`
    (USD per token, as strings), vLLM's `max_model_len`.
    """
    out: list[tuple[int, ModelInfo]] = []
    for m in data.get("data") or []:
        if not isinstance(m, Mapping) or not m.get("id"):
            continue
        created = m.get("created") if isinstance(m.get("created"), int) else 0
        pricing = m.get("pricing") if isinstance(m.get("pricing"), Mapping) else {}
        context = m.get("context_length") or m.get("max_model_len")
        out.append(
            (
                created,
                ModelInfo(
                    id=str(m["id"]),
                    name=m.get("name") if isinstance(m.get("name"), str) else None,
                    created=_created(created),
                    context=context if isinstance(context, int) else None,
                    price_in_per_m=_per_million(pricing.get("prompt")),
                    price_out_per_m=_per_million(pricing.get("completion")),
                ),
            )
        )
    out.sort(key=lambda pair: (-pair[0], pair[1].id))
    return [info for _, info in out]


class OpenAICompatProvider:
    max_tokens_field = "max_tokens"  # OpenAI itself moved on to max_completion_tokens (openai.py)

    def __init__(
        self,
        name: str,
        model: str,
        endpoint: str,
        api_key: str | None = None,
        max_tokens: int = 1024,
        http: Any = None,
        timeout: float = 120.0,
        require_key: bool = False,
        headers: Mapping[str, str] | None = None,
        extra_body: Mapping[str, Any] | None = None,
    ):
        self.name = name
        self.model = model
        self.endpoint = endpoint.rstrip("/")
        self.api_key = api_key
        self.max_tokens = max_tokens
        self.timeout = timeout
        self.require_key = require_key
        self.headers = dict(headers or {})
        self.extra_body = dict(extra_body or {})
        self._http = http

    def _get_http(self) -> Any:
        if self._http is None:
            import httpx

            self._http = httpx.AsyncClient(timeout=self.timeout)
        return self._http

    def body(self, req: CompletionRequest) -> dict[str, Any]:
        body: dict[str, Any] = {
            "model": self.model,
            "messages": to_openai_messages(req.system, [m.model_dump(mode="json") for m in req.messages]),
            self.max_tokens_field: req.max_tokens or self.max_tokens,
        }
        if req.tools:
            body["tools"] = to_openai_tools([t.model_dump(mode="json") for t in req.tools])
        if req.tool_choice:
            body["tool_choice"] = {"type": "function", "function": {"name": req.tool_choice}}
        if req.temperature is not None:
            body["temperature"] = req.temperature
        body.update(self.extra_body)
        return body

    async def models(self) -> list[ModelInfo]:
        """Every model the server lists (GET {endpoint}/models): chat models and whatever else it serves."""
        if self.require_key and not self.api_key:
            raise ProviderError(f"provider {self.name!r} has no API key")
        headers = dict(self.headers)
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        try:
            r = await self._get_http().get(f"{self.endpoint}/models", headers=headers, timeout=15.0)
            r.raise_for_status()
            data = r.json()
        except Exception as e:
            raise ProviderError(f"{self.name}: {type(e).__name__}: {e}") from e
        if not isinstance(data, Mapping):
            raise ProviderError(f"{self.name}: unexpected /models response")
        return parse_openai_models(data)

    async def complete(self, req: CompletionRequest, sink: StreamSink | None = None) -> CompletionResult:
        if self.require_key and not self.api_key:
            raise ProviderError(f"provider {self.name!r} has no API key")
        headers = dict(self.headers)
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        url = f"{self.endpoint}/chat/completions"
        timeout = req.timeout or self.timeout  # the caller's budget, not a fixed client default
        try:
            if sink is None:
                r = await self._get_http().post(url, json=self.body(req), headers=headers, timeout=timeout)
                r.raise_for_status()
                data = r.json()
            else:
                body = {**self.body(req), "stream": True, "stream_options": {"include_usage": True}}
                async with self._get_http().stream("POST", url, json=body, headers=headers, timeout=timeout) as r:
                    r.raise_for_status()
                    data = await collect_sse(r.aiter_lines(), sink)
        except Exception as e:
            raise ProviderError(f"{self.name}: {type(e).__name__}: {e}") from e
        return parse_openai_response(data, self.model)
