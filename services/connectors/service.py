"""ConnectorsService: each connector's tools, and a call to one, for whoever asks on the bus.

    rpc.conn.list    {}                         -> {ok, connectors: [{name, url, auth, state, error, tools, …}]}
    rpc.conn.call    {connector, tool, args}    -> {ok, text, cut} | {ok: false, error}
    rpc.conn.reload  {}                         -> the list, after reading the file and asking each server again

A connection is opened for each look and each call and closed after it, with nothing to keep alive. What each
connector has is remembered from the last look (`reload`: at start, and after every change on the settings page);
one that was not answering then is looked at again when it is called, and in the background when the list is
asked for, so a server that came back is found without anyone touching the settings.

What may run is not the caller's to say: a tool the server marks as only reading, or one Hansen allowed by name
(the file's `allowed`, set on the settings page). Anything else is refused here, whoever asks.

What a connector answers is another party's text. It goes back as a result, cut to what a reply can carry; nothing
in it is acted on here.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from collections.abc import Callable
from contextlib import asynccontextmanager
from typing import Any

from pydantic import ValidationError

from mycelium_sdk import Bus, Message, now_iso, validation_message
from mycelium_sdk.connector_catalog import known_at
from mycelium_sdk.connectors import (
    OWNER,
    TOOL_RE,
    Auth,
    Connector,
    ConnectorCall,
    ConnectorFile,
    ConnectorInfo,
    ConnectorList,
    ConnectorResult,
    State,
    ToolInfo,
)

log = logging.getLogger("mycelium.connectors")

MAX_RESULT = 20_000  # characters of one result: it goes into a model's context
MAX_TOOLS = 80  # of one connector
MAX_DESCRIPTION = 600
MAX_ERROR = 300
MAX_PARAMS = 30  # fields of one tool that are kept: the list is one bus message, and the planner is shown a few
PARAM_RE = re.compile(r"^[A-Za-z0-9_.$@\-]{1,64}$")
MEND_AFTER_S = 60.0  # a connector that was not answering is looked at again no sooner than this
CALLS_AT_ONCE = 8

Opener = Callable[[str, Connector], Any]  # (name, connector) -> an `mcp.Client` to enter


class ConnectorsService:
    def __init__(
        self,
        bus: Bus,
        file: ConnectorFile,
        oauth: Any = None,
        *,
        timeout: float = 30.0,
        opener: Opener | None = None,
        tz: str = "UTC",
    ) -> None:
        self.bus = bus
        self.file = file
        self.oauth = oauth  # the MCP SDK's OAuthApp over the shared store; None: no connector can sign in
        self.timeout = timeout
        self.tz = tz  # Hansen's zone: a day an adapter is asked about is his day
        self._opener = opener or self._client
        self.defs: dict[str, Connector] = {}
        self.infos: dict[str, ConnectorInfo] = {}
        self._lock = asyncio.Lock()
        self._calls = asyncio.Semaphore(CALLS_AT_ONCE)
        self._tasks: set[asyncio.Task[None]] = set()
        self._looked: dict[str, float] = {}  # when each connector was last asked, on the monotonic clock

    def _spawn(self, coro: Any) -> None:
        task = asyncio.create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def start(self) -> None:
        await self.bus.subscribe("rpc.conn.list", self.on_list, queue="connectors")
        await self.bus.subscribe("rpc.conn.reload", self.on_reload, queue="connectors")
        await self.bus.subscribe("rpc.conn.call", self.on_call, queue="connectors")
        await self.reload()

    # ---- the connectors and their tools ----------------------------------------------------------------

    async def reload(self) -> ConnectorList:
        """Read the file and ask every connector what it has. One that fails is listed with why."""
        async with self._lock:
            self.defs = self.file.read()
            looked = await asyncio.gather(*(self._look(n, c) for n, c in self.defs.items()))
            self.infos = {i.name: i for i in looked}
            for i in looked:
                log.info("connector %s: %s tools=%d %s", i.name, i.state.value, len(i.tools), i.error)
            return self.listed()

    def listed(self) -> ConnectorList:
        return ConnectorList(connectors=sorted(self.infos.values(), key=lambda i: i.name))

    async def _look(self, name: str, c: Connector) -> ConnectorInfo:
        info = ConnectorInfo(
            name=name, url=c.url, auth=c.auth, added=c.added, checked=now_iso(), own_app=bool(c.client_id)
        )
        self._looked[name] = time.monotonic()
        if c.paused:
            return info.model_copy(update={"state": State.PAUSED})
        try:
            async with asyncio.timeout(self.timeout):
                async with self._opener(name, c) as client:
                    tools, cursor = [], None
                    while len(tools) < MAX_TOOLS:
                        page = await client.list_tools(cursor=cursor)
                        tools.extend(page.tools)
                        cursor = getattr(page, "next_cursor", None)
                        if not cursor:
                            break
        except BaseException as e:
            if isinstance(e, asyncio.CancelledError | KeyboardInterrupt | SystemExit):
                raise
            state, why = failure(e)
            return info.model_copy(update={"state": state, "error": why})
        return info.model_copy(
            update={
                "state": State.OK,
                # a name that is not a plain token is not listed: it would be a line of its own in a prompt
                "tools": [tool_info(t, c) for t in tools[:MAX_TOOLS] if TOOL_RE.match(str(t.name or ""))],
            }
        )

    async def _mend(self, name: str) -> ConnectorInfo | None:
        """Look again at a connector that was not answering. The file is not read: what it is has not changed."""
        c = self.defs.get(name)
        if c is None:
            return None
        info = await self._look(name, c)
        if self.defs.get(name) is c:  # not changed or removed while it was being asked
            self.infos[name] = info
        return info

    async def _mend_stale(self) -> None:
        now = time.monotonic()
        stale = [
            n
            for n, i in self.infos.items()
            if i.state == State.ERROR and now - self._looked.get(n, 0.0) >= MEND_AFTER_S
        ]
        for n in stale:
            self._looked[n] = now  # one look at a time for each
        await asyncio.gather(*(self._mend(n) for n in stale))

    def _client(self, name: str, c: Connector) -> Any:
        from mcp import Client
        from mcp.client.oauth import BearerAuth

        listed = known_at(c.url)
        if listed is not None and listed.adapter:
            return self._through(listed.adapter, c)
        if c.auth == Auth.TOKEN:
            auth = BearerAuth(c.token, allow_insecure_http=True)  # connectors.clean_url let http through only nearby
        elif c.auth == Auth.OAUTH:
            if self.oauth is None:
                raise RuntimeError("this service has no OAuth store (CONNECTORS_OAUTH)")
            auth = self.oauth.auth(c.url, user_id=OWNER)
        else:
            auth = None
        return Client(c.url, auth=auth, read_timeout_seconds=self.timeout)

    @asynccontextmanager
    async def _through(self, adapter: str, c: Connector) -> Any:
        """A client on the MCP server this service is itself for that connector (adapters/). The token is asked for
        first: with no sign-in the connector says so, as one out on the network would."""
        from mcp import Client

        from .adapters import SERVERS

        if self.oauth is None or adapter not in SERVERS:
            raise RuntimeError(
                f"this service cannot reach {adapter}: it has no OAuth store, or no adapter by that name"
            )
        auth = self.oauth.auth(c.url, user_id=OWNER)
        await auth.get_access_token()
        async with Client(SERVERS[adapter](auth.get_access_token, self.tz)) as client:
            yield client

    # ---- the bus ----------------------------------------------------------------------------------------

    async def on_list(self, msg: Message) -> None:
        await msg.respond(self.listed().model_dump(mode="json"))
        self._spawn(self._mend_stale())  # after the answer: whoever asks next sees one that came back

    async def on_reload(self, msg: Message) -> None:
        await msg.respond((await self.reload()).model_dump(mode="json"))

    async def on_call(self, msg: Message) -> None:
        """Each call runs on its own: a subscription hands over one message at a time, and a slow server must not
        hold up a call to another until its caller has given up."""
        try:
            call = ConnectorCall.model_validate(msg.data)
        except ValidationError as e:
            await msg.respond({"ok": False, "error": validation_message(e)})
            return
        if self._calls.locked():
            await msg.respond({"ok": False, "error": "the connectors are busy with other calls: try again shortly"})
            return
        self._spawn(self._answer(msg, call))

    async def _answer(self, msg: Message, call: ConnectorCall) -> None:
        async with self._calls:
            try:
                result = await self.call(call)
            except Refusal as e:
                await msg.respond({"ok": False, "error": str(e)})
                return
            except Exception as e:  # never leave the caller waiting for nothing
                log.exception("connector call %s.%s", call.connector, call.tool)
                await msg.respond({"ok": False, "error": f"{call.connector}.{call.tool}: {type(e).__name__}"})
                return
            await msg.respond(result.model_dump(mode="json"))

    async def call(self, call: ConnectorCall) -> ConnectorResult:
        c, info = self.defs.get(call.connector), self.infos.get(call.connector)
        if c is None or info is None:
            raise Refusal(f"no connector {call.connector!r} (there are: {', '.join(sorted(self.infos)) or 'none'})")
        if info.state == State.PAUSED:
            raise Refusal(f"{call.connector} is paused: Hansen can resume it under Settings, Connectors")
        if info.state == State.SIGN_IN:
            raise Refusal(f"{call.connector} needs signing in again: Hansen does that under Settings, Connectors")
        if info.state == State.ERROR:  # it was not answering at the last look: it may be back
            info = await self._mend(call.connector) or info
            if info.state == State.SIGN_IN:
                raise Refusal(f"{call.connector} needs signing in again: Hansen does that under Settings, Connectors")
        tool = next((t for t in info.tools if t.name == call.tool), None)
        if tool is None:
            if info.state != State.OK:
                raise Refusal(f"{call.connector} is not answering: {info.error or 'no tools listed'}")
            raise Refusal(
                f"{call.connector} has no tool {call.tool!r} (it has: {', '.join(t.name for t in info.tools)})"
            )
        if not tool.allowed:
            raise Refusal(
                f"{call.connector}.{call.tool} changes something there, and Hansen has not allowed it: that is done "
                "under Settings, Connectors. Say so; do not try another way."
            )
        try:
            async with asyncio.timeout(self.timeout):
                async with self._opener(call.connector, c) as client:
                    got = await client.call_tool(call.tool, call.args)
        except BaseException as e:
            if isinstance(e, asyncio.CancelledError | KeyboardInterrupt | SystemExit):
                raise
            state, why = failure(e, calling=True)
            if state == State.SIGN_IN:
                self.infos[call.connector] = info.model_copy(update={"state": state, "error": why, "tools": []})
            raise Refusal(f"{call.connector}.{call.tool}: {why}") from None
        text = result_text(got)
        if getattr(got, "is_error", False):
            raise Refusal(f"{call.connector}.{call.tool} failed: {text[:MAX_ERROR] or 'no reason given'}")
        return ConnectorResult(text=text[:MAX_RESULT], cut=len(text) > MAX_RESULT)


class Refusal(Exception):
    """A call that was not made, or failed: the words go back to the caller as {ok: false, error}."""


def tool_info(tool: Any, c: Connector) -> ToolInfo:
    reads = bool(getattr(getattr(tool, "annotations", None), "read_only_hint", False))
    return ToolInfo(
        name=tool.name,
        description=" ".join((tool.description or "").split())[:MAX_DESCRIPTION],
        params=slim(tool.input_schema),
        reads=reads,
        allowed=reads or tool.name in c.allowed,
    )


def slim(schema: Any) -> dict[str, Any]:
    """A tool's fields as they are kept: each plain name with its type, and which are required. What a server
    sends is its own (any size, any shape); the list of every connector's tools has to fit one bus message."""
    props = schema.get("properties") if isinstance(schema, dict) else None
    if not isinstance(props, dict):
        return {}
    kept: dict[str, Any] = {}
    for name, spec in props.items():
        if len(kept) >= MAX_PARAMS:
            break
        if not isinstance(name, str) or not PARAM_RE.match(name):
            continue
        kind = spec.get("type") if isinstance(spec, dict) else None
        if isinstance(kind, list):
            kept[name] = {"type": [str(k)[:20] for k in kind[:4]]}
        else:
            kept[name] = {"type": str(kind)[:20]} if isinstance(kind, str) else {}
    required = schema.get("required")
    return {
        "properties": kept,
        "required": [r for r in required if isinstance(r, str) and r in kept] if isinstance(required, list) else [],
        **({"more": True} if len(props) > len(kept) else {}),
    }


def failure(e: BaseException, *, calling: bool = False) -> tuple[State, str]:
    """What went wrong with a connector, in a line. A group (the client's task group) is read for what is in it;
    a refused token or a missing sign-in is its own state, since Hansen can mend it. `calling`: it happened in a
    call to one tool, where a 403 says that one thing is not permitted, not that the sign-in is gone."""
    from mcp.client.oauth import AuthorizationRequiredError, OAuthError

    found = list(_leaves(e))
    if any(isinstance(x, AuthorizationRequiredError) for x in found):
        return State.SIGN_IN, "it wants a sign-in, or refused the token"
    if any(isinstance(x, OAuthError) for x in found):
        return State.SIGN_IN, "the sign-in did not hold: sign in again"
    first = found[0] if found else e
    if isinstance(first, TimeoutError):
        return State.ERROR, "it did not answer in time"
    status = getattr(getattr(first, "response", None), "status_code", None)
    if status == 403 and calling:
        return State.ERROR, "it does not permit that with this sign-in (403)"
    if status in (401, 403):
        return State.SIGN_IN, f"it refused the sign-in ({status})"
    why = " ".join(str(first).split())[:MAX_ERROR]
    return State.ERROR, f"{type(first).__name__}: {why}" if why else type(first).__name__


def _leaves(e: BaseException):
    if isinstance(e, BaseExceptionGroup):
        for inner in e.exceptions:
            yield from _leaves(inner)
    else:
        yield e


def result_text(result: Any) -> str:
    """A tool's result as words: its text parts, or its structured value as JSON when it has no text."""
    parts = []
    for item in getattr(result, "content", None) or []:
        text = getattr(item, "text", None)
        parts.append(text if isinstance(text, str) else f"[{getattr(item, 'type', 'content')} not shown]")
    text = "\n".join(p for p in parts if p).strip()
    structured = getattr(result, "structured_content", None)
    if not text and structured is not None:
        text = json.dumps(structured, ensure_ascii=False, default=str)
    return text
