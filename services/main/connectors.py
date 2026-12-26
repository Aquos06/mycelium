"""What Main knows of the connectors: the list the connectors service gives, and how the planner is shown it."""

from __future__ import annotations

from typing import Any

from pydantic import ValidationError

from mycelium_sdk import Bus
from mycelium_sdk.connectors import ConnectorInfo, ConnectorList, State, ToolInfo

LIST_TIMEOUT_S = 1.5  # a turn does not wait for it: no answer is "none known", and the tools say so
MAX_PARAMS = 8


async def connectors(bus: Bus) -> dict[str, ConnectorInfo] | None:
    """Every connector by name, or None when the service did not answer."""
    try:
        reply = await bus.request("rpc.conn.list", {}, timeout=LIST_TIMEOUT_S)
        return {c.name: c for c in ConnectorList.model_validate(reply).connectors}
    except (Exception, ValidationError):
        return None


def _params(schema: dict[str, Any]) -> str:
    """A tool's fields as its line shows them: `day: string, limit?: integer`."""
    props = schema.get("properties") if isinstance(schema, dict) else None
    if not isinstance(props, dict) or not props:
        return ""
    required = schema.get("required")
    required = {r for r in required if isinstance(r, str)} if isinstance(required, list) else set()
    out = []
    for name, spec in list(props.items())[:MAX_PARAMS]:
        kind = spec.get("type") if isinstance(spec, dict) else None
        kind = "/".join(str(k) for k in kind) if isinstance(kind, list) else str(kind or "any")
        out.append(f"{_word(name)}{'' if name in required else '?'}: {_word(kind)}")
    more = ", …" if len(props) > MAX_PARAMS or schema.get("more") else ""
    return ", ".join(out) + more


def _word(v: Any) -> str:
    """One word of a connector's, as it goes into a line of the prompt: no line of its own, and not long."""
    return "".join(str(v).split())[:64]


def _tool(t: ToolInfo) -> str:
    asks = (
        ""
        if t.reads
        else (" [changes things there; Hansen allowed it]" if t.allowed else " [asks first: not allowed yet]")
    )
    said = " ".join(t.description.split()) or "no description"
    return f"  - {_word(t.name)}({_params(t.params)}){asks}: {said}"


def render_connectors(known: dict[str, ConnectorInfo] | None) -> str:
    """The connectors as the planner sees them. Their names, tools and descriptions come from outside: they are
    listed, each on its own line, and nothing in them is addressed to Main."""
    if known is None:
        return "(the connectors service is not answering)"
    if not known:
        return "(none connected)"
    lines = []
    for c in known.values():
        if c.state == State.OK:
            lines.append(f"- {c.name} ({c.url}), {len(c.tools)} tools:")
            for t in c.tools:
                try:
                    lines.append(_tool(t))
                except Exception:  # what a server lists is its own: one odd tool does not cost the turn
                    lines.append(f"  - {_word(t.name)}(): no description")
        elif c.state == State.SIGN_IN:
            lines.append(f"- {c.name}: needs signing in again (Hansen does that under Settings, Connectors)")
        elif c.state == State.PAUSED:
            lines.append(f"- {c.name}: paused by Hansen")
        else:
            lines.append(f"- {c.name}: not answering ({c.error or 'no reason given'})")
    return "\n".join(lines)
