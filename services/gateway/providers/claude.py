"""Claude through the Anthropic SDK. The request is already in the Messages shape, so nothing to convert."""

from __future__ import annotations

from typing import Any

from ..prices import known_price
from ..schemas import CompletionRequest, CompletionResult, ModelInfo, ProviderKind, ToolCall, Usage
from .base import ProviderError, StreamSink


def parse_claude_response(resp: Any, model: str) -> CompletionResult:
    """Works on the anthropic SDK's Message object or anything with the same attributes."""
    text: list[str] = []
    calls: list[ToolCall] = []
    for block in getattr(resp, "content", None) or []:
        kind = getattr(block, "type", None)
        if kind == "text":
            text.append(getattr(block, "text", "") or "")
        elif kind == "tool_use":
            calls.append(ToolCall(id=block.id, name=block.name, input=dict(block.input or {})))
    usage = getattr(resp, "usage", None)
    return CompletionResult(
        text="".join(text),
        tool_calls=calls,
        stop_reason=getattr(resp, "stop_reason", None) or ("tool_use" if calls else "end_turn"),
        model=getattr(resp, "model", None) or model,
        usage=Usage(
            input_tokens=int(getattr(usage, "input_tokens", 0) or 0),
            output_tokens=int(getattr(usage, "output_tokens", 0) or 0),
        ),
    )


class ClaudeProvider:
    def __init__(
        self,
        name: str,
        model: str,
        api_key: str | None,
        max_tokens: int = 1024,
        client: Any = None,
        base_url: str | None = None,  # only to go through a proxy; the SDK knows the real endpoint
    ):
        self.name = name
        self.model = model
        self.api_key = api_key
        self.max_tokens = max_tokens
        self.base_url = base_url
        self._client = client

    def _get_client(self) -> Any:
        if self._client is None:
            if not self.api_key:
                raise ProviderError(f"provider {self.name!r} has no API key")
            from anthropic import AsyncAnthropic  # lazy: tests never need the SDK

            kwargs: dict[str, Any] = {"api_key": self.api_key}
            if self.base_url:
                kwargs["base_url"] = self.base_url
            self._client = AsyncAnthropic(**kwargs)
        return self._client

    async def models(self) -> list[ModelInfo]:
        """Every model this key can call (GET /v1/models, the SDK pages through it), newest first as listed."""
        client = self._get_client()
        out: list[ModelInfo] = []
        try:
            async for m in client.models.list():
                created = getattr(m, "created_at", None)
                price = known_price(ProviderKind.CLAUDE, m.id)
                out.append(
                    ModelInfo(
                        id=m.id,
                        name=getattr(m, "display_name", None),
                        created=created.isoformat() if hasattr(created, "isoformat") else created,
                        context=getattr(m, "max_input_tokens", None),
                        price_in_per_m=price[0] if price else None,
                        price_out_per_m=price[1] if price else None,
                    )
                )
        except Exception as e:
            raise ProviderError(f"{self.name}: {type(e).__name__}: {e}") from e
        return out

    async def complete(self, req: CompletionRequest, sink: StreamSink | None = None) -> CompletionResult:
        client = self._get_client()
        kwargs: dict[str, Any] = {
            "model": self.model,
            "max_tokens": req.max_tokens or self.max_tokens,
            "messages": [m.model_dump(mode="json") for m in req.messages],
        }
        if req.system:
            kwargs["system"] = req.system
        if req.tools:
            kwargs["tools"] = [t.model_dump(mode="json") for t in req.tools]
        if req.tool_choice:
            kwargs["tool_choice"] = {"type": "tool", "name": req.tool_choice}
        if req.temperature is not None:
            kwargs["temperature"] = req.temperature
        if req.timeout:
            kwargs["timeout"] = req.timeout  # the SDK's per-request timeout follows the caller's budget
        try:
            if sink is not None and hasattr(client.messages, "stream"):
                # the SDK's stream helper: text pieces as they come, then the same Message object as create().
                # Extended thinking is never requested, so there is no thinking to hand to the sink.
                async with client.messages.stream(**kwargs) as stream:
                    async for piece in stream.text_stream:
                        await sink.on_text(piece)
                    resp = await stream.get_final_message()
            else:
                resp = await client.messages.create(**kwargs)
        except Exception as e:
            raise ProviderError(f"{self.name}: {type(e).__name__}: {e}") from e
        return parse_claude_response(resp, self.model)
