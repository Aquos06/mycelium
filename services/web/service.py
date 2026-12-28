"""WebGateway: the bus as the browser sees it. The body behind every router in this package.

Subscribes to every event prefix (never rpc.*), keeps the last few hundred events for a page that just
opened, fans each new one out to the connected sockets, and turns what the app says into bus messages
on channel "web": chat into sense.chat, an answer or a vote into sense.feedback. rpc() forwards a
request/reply to any rpc.* subject and returns the responder's own reply; views() is a module's page (its views,
built from what it answers now), kept_views() the views Hansen kept in chat (Main's), drawn the same way. Live stream.* frames (a reply
as the model writes it) are fanned out the same way but never kept.

set_key() / remove_key() are the one thing that does not go on the bus: a model key typed on the settings
page is written to the keys file (mycelium_sdk.keys) and the model gateway is only told to read it again.
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections import deque
from collections.abc import Iterable
from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo

from mycelium_sdk import Bus, Envelope, Message
from mycelium_sdk.blocks import Formatter
from mycelium_sdk.keys import KeyFile
from mycelium_sdk.subjects import EVENT_PREFIXES, STREAM_PREFIX
from mycelium_sdk.uploads import MESSAGE_MAX, Attachment, FileKind, UploadError, Uploads
from mycelium_sdk.views import Range

from .chat.schemas import ChatIn, FeedbackIn, Sent
from .connectors.store import Connectors
from .events.schemas import BusEvent, StreamEvent
from .keys.schemas import KeyStatus
from .modules.schemas import ModuleViews
from .modules.views import module_views
from .rpc.schemas import RpcIn
from .schemas import CHANNEL
from .views.kept import all_kept, delete_kept, one_kept
from .views.schemas import KeptView, KeptViews

log = logging.getLogger("mycelium.web")

RPC_RE = re.compile(r"^rpc(?:\.[A-Za-z0-9_-]+){2,}$")  # rpc.sys.list, rpc.mod.hello.stats, rpc.memory.recall
# never forwarded: only the builder asks for an agent run, and the agent holds a key and reaches the internet,
# so whoever writes its prompt can send the key anywhere; and only the builder removes a module, since it also
# checks that no build of it runs and takes its folder out of grown/ (the web app deletes through rpc.build.remove)
NOT_FORWARDED = {"rpc.sys.agent", "rpc.sys.remove"}
CLIENT_QUEUE = 1000  # frames a slow socket may fall behind before it is dropped

Outgoing = BusEvent | StreamEvent


class KeysOff(RuntimeError):
    """This gateway has no keys file (WEB_KEYS_FILE): keys are set in .env only."""


class UploadsOff(RuntimeError):
    """This gateway has no uploads folder (WEB_UPLOADS_DIR): nothing can be attached to a message."""


class TooMuch(ValueError):
    """The files of one message are more than a model call can carry."""


class UnknownKey(LookupError):
    """Not a key any provider in providers.yaml reads, or not one that was set here."""


class WebGateway:
    def __init__(
        self,
        bus: Bus,
        *,
        buffer: int = 300,
        rpc_timeout: float = 10.0,
        currency: str = "TWD",
        tz: str = "UTC",
        keys: KeyFile | None = None,
        uploads: Uploads | None = None,
        connectors: Connectors | None = None,
    ) -> None:
        self.connectors = connectors  # outside services (connectors/store.py); None: not offered
        self.bus = bus
        self.uploads = uploads  # files attached to a message: kept here, read by the model gateway; None: not offered
        self.keys = keys  # the file the model gateway reads its settings-page keys from; None: not offered
        self.rpc_timeout = rpc_timeout
        self.currency = currency  # money in a module page's blocks, as Main writes it (MAIN_CURRENCY)
        self.zone = ZoneInfo(tz)
        self.recent: deque[BusEvent] = deque(maxlen=buffer)
        self._seq = 0
        self._clients: set[asyncio.Queue[Outgoing | None]] = set()

    async def start(self) -> None:
        await self.bus.connect()
        for prefix in EVENT_PREFIXES:
            await self.bus.subscribe(prefix + ">", self._on_event)
        await self.bus.subscribe(STREAM_PREFIX + ">", self._on_stream)

    # ---- bus -> browser ---------------------------------------------------------------------

    async def _on_event(self, msg: Message) -> None:
        self._seq += 1
        ev = BusEvent(seq=self._seq, subject=msg.subject, data=msg.data, received=datetime.now(UTC).isoformat())
        self.recent.append(ev)
        self._fan_out(ev)

    async def _on_stream(self, msg: Message) -> None:
        self._fan_out(StreamEvent(subject=msg.subject, data=msg.data))  # live only: not numbered, not kept

    def _fan_out(self, item: Outgoing) -> None:
        for q in list(self._clients):
            if q.qsize() >= CLIENT_QUEUE:  # a socket that stopped reading: cut it loose, it will reconnect
                self._clients.discard(q)
                q.put_nowait(None)
                continue
            q.put_nowait(item)

    @property
    def seq(self) -> int:
        return self._seq

    @property
    def clients(self) -> int:
        return len(self._clients)

    def attach(self) -> asyncio.Queue[Outgoing | None]:
        q: asyncio.Queue[Outgoing | None] = asyncio.Queue()
        self._clients.add(q)
        return q

    def detach(self, q: asyncio.Queue[Outgoing | None]) -> None:
        self._clients.discard(q)

    def events(self, limit: int | None = None, after: int = 0) -> list[BusEvent]:
        """The buffered events after `after` (a seq), oldest first, the last `limit` of them."""
        rows: Iterable[BusEvent] = (e for e in self.recent if e.seq > after)
        out = list(rows)
        return out[-limit:] if limit is not None and limit < len(out) else out

    # ---- browser -> bus ---------------------------------------------------------------------

    async def chat(self, req: ChatIn) -> Sent:
        """sense.chat. A file goes along as what it is (id, name, kind, size), never its bytes; UploadError when
        an id names no file kept here, so nothing is said about a file Main could not be shown."""
        env = Envelope(source=CHANNEL)
        fields: dict[str, Any] = {"channel": CHANNEL, "thread": req.thread, "text": req.text.strip()}
        if req.attachments:
            files = [self._uploads().get(a) for a in req.attachments]
            sent = sum(f.size for f in files if f.kind in (FileKind.IMAGE, FileKind.PDF))  # these go as they are
            if sent > MESSAGE_MAX:
                raise TooMuch(
                    f"the pictures and PDFs of one message can be {MESSAGE_MAX // 1024 // 1024} MB together; "
                    f"these are {sent / 1024 / 1024:.0f} MB: send some of them in a message of their own"
                )
            fields["attachments"] = [f.model_dump(mode="json") for f in files]
        await self.bus.publish("sense.chat", env.stamp(**fields))
        return Sent(id=env.id, thread=req.thread)

    def upload(self, name: str, data: bytes) -> Attachment:
        return self._uploads().save(name, data)

    def uploaded(self, file_id: str) -> tuple[Attachment, bytes]:
        return self._uploads().read(file_id)

    def forget(self, file_id: str) -> None:
        """A file taken off a message before it was sent. UploadError when there is none by that id."""
        if not self._uploads().delete(file_id):
            raise UploadError("that file is not here any more")

    def _uploads(self) -> Uploads:
        if self.uploads is None:
            raise UploadsOff("files cannot be attached here: the web gateway has no uploads folder (WEB_UPLOADS_DIR)")
        return self.uploads

    async def feedback(self, req: FeedbackIn) -> Sent:
        env = Envelope(source=CHANNEL)
        fields: dict[str, Any] = {"channel": CHANNEL, "thread": req.thread, "ref": req.ref}
        if req.answer is not None:
            fields["answer"] = req.answer
        if req.vote is not None:
            fields["vote"] = req.vote
        await self.bus.publish("sense.feedback", env.stamp(**fields))
        return Sent(id=env.id, thread=req.thread)

    async def rpc(self, subject: str, req: RpcIn) -> dict[str, Any]:
        if not RPC_RE.match(subject):
            raise ValueError(f"not an rpc subject: {subject!r}")
        if subject in NOT_FORWARDED:
            raise ValueError(f"{subject} is not open to the web app")
        return await self.bus.request(subject, req.payload, timeout=req.timeout or self.rpc_timeout)

    # ---- model keys: browser -> file, never the bus -----------------------------------------

    async def set_key(self, name: str, value: str) -> KeyStatus:
        """Store one model key and have the gateway use it. Only a name some provider reads is accepted, so
        this cannot be used to put anything else in the gateway's environment."""
        keys = self._key_file()
        if name not in self._key_names(await self._llm("rpc.llm.config")):
            raise UnknownKey(f"no provider in providers.yaml reads {name}")
        before = keys.load()
        keys.set(name, value)  # ValueError on a value that cannot be a key
        return self._key_status(name, await self._reloaded(keys, before))

    async def remove_key(self, name: str) -> KeyStatus:
        """Forget a key set here. The environment's own (.env), if there is one, is used again."""
        keys = self._key_file()
        before = keys.load()
        if not keys.remove(name):
            raise UnknownKey(f"{name} was not set from the settings page")
        return self._key_status(name, await self._reloaded(keys, before))

    async def _reloaded(self, keys: KeyFile, before: dict[str, str]) -> dict[str, Any]:
        """Have the model gateway read the file. If it does not answer, the file goes back to what it held, so
        the refusal the page shows is true: nothing changed, and the same thing can be tried again."""
        try:
            return await self._llm("rpc.llm.keys.reload")
        except TimeoutError:
            keys.write(before)
            raise

    def _key_file(self) -> KeyFile:
        if self.keys is None:
            raise KeysOff("this gateway has no keys file (WEB_KEYS_FILE); set the key in .env and restart the gateway")
        return self.keys

    async def _llm(self, subject: str) -> dict[str, Any]:
        reply = await self.bus.request(subject, {}, timeout=self.rpc_timeout)
        if not reply.get("ok"):
            raise TimeoutError(str(reply.get("error") or f"{subject} said no"))  # the router's 504: the gateway cannot
        return reply

    @staticmethod
    def _providers(config: dict[str, Any]) -> Iterable[dict[str, Any]]:
        for slot in (config.get("slots") or {}).values():
            yield from (slot.get("providers") or {}).values()

    def _key_names(self, config: dict[str, Any]) -> set[str]:
        return {p["key_env"] for p in self._providers(config) if p.get("key_env")}

    def _key_status(self, name: str, config: dict[str, Any]) -> KeyStatus:
        for p in self._providers(config):
            if p.get("key_env") == name:
                return KeyStatus(env=name, state=str(p.get("key_state") or "missing"), source=p.get("key_source"))
        return KeyStatus(env=name, state="missing")

    async def views(self, name: str, over: Range | None = None) -> ModuleViews:
        """A module's page: its views, each built from what the module answers now (modules/views.py)."""
        fmt = Formatter(currency=self.currency, zone=self.zone, today=datetime.now(self.zone).date())
        return await module_views(self.bus, name, fmt, self.rpc_timeout, over)

    async def kept_views(self) -> KeptViews:
        """The Views page: every view Hansen kept in chat, drawn from what its module answers now (views/kept.py)."""
        fmt = Formatter(currency=self.currency, zone=self.zone, today=datetime.now(self.zone).date())
        return await all_kept(self.bus, fmt, self.rpc_timeout)

    async def kept_view(self, module: str, view_id: str, over: Range | None = None) -> KeptView:
        """One kept view over a range picked on the Views page (its own when none is)."""
        fmt = Formatter(currency=self.currency, zone=self.zone, today=datetime.now(self.zone).date())
        return await one_kept(self.bus, module, view_id, fmt, self.rpc_timeout, over)

    async def delete_view(self, module: str, view_id: str) -> None:
        await delete_kept(self.bus, module, view_id)
