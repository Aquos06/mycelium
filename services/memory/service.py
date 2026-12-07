"""The memory service on the bus.

    rpc.memory.remember     RememberRequest    -> RememberReply
    rpc.memory.lookup       LookupRequest      -> LookupReply
    rpc.memory.recall       RecallRequest      -> RecallPack
    rpc.memory.reindex      {}                 -> IndexStats
    rpc.memory.consolidate  ConsolidateRequest -> ConsolidationReport   (default: yesterday)
    rpc.memory.rollup       RollupRequest      -> RollupReport           (a week or month from its days)
    rpc.memory.embed        {}                 -> EmbedSweepReport       (vectors for rows that lack one)
    rpc.memory.notes        NotesRequest       -> NotesReply             (browsing, read only: browse.py)
    rpc.memory.note         NoteRequest        -> NoteReply
    rpc.memory.summaries    SummariesRequest   -> SummariesReply
    rpc.memory.summary      SummaryRequest     -> SummaryReply
    rpc.memory.fix          FixRequest         -> NoteReply              (editing by hand: edit.py)
    rpc.memory.forget       ForgetRequest      -> NoteReply
    rpc.memory.edit         EditRequest        -> NoteReply
    rpc.memory.merge        MergeRequest       -> MergeReply
    rpc.memory.delete       NoteRequest        -> DeleteReply
    sys.memory.edited       <- published after each of those five: what Hansen changed, in a line
    sys.module.deployed     -> writes modules/<name>.md from the manifest
    sys.module.removed      -> says in modules/<name>.md that it was deleted, and where its data went

Payloads are validated with the models in schemas/rpc.py (the contract Main codes against).
Replies are {"ok": true, ...} or {"ok": false, "error": ...}, like the supervisor's.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from datetime import date, timedelta
from typing import Any

from pydantic import BaseModel, ValidationError

from mycelium_sdk import Bus, Message, validation_message

from . import edit
from .browse import list_notes, list_summaries, open_note, open_summary
from .consolidate import Consolidator
from .decide import Decider
from .embedder import Embedder
from .index import Index
from .indexer import index_file, reindex
from .recall import lookup, recall
from .schemas import (
    NAME_RE,
    ConsolidateRequest,
    Fact,
    LookupMatch,
    LookupReply,
    LookupRequest,
    Note,
    RecallRequest,
    RememberReply,
    RememberRequest,
    RollupRequest,
)
from .schemas.rpc import (
    EditRequest,
    FixRequest,
    ForgetRequest,
    MemoryEdited,
    MergeRequest,
    NoteRequest,
    NotesRequest,
    SummariesRequest,
    SummaryRequest,
)
from .vault import Vault

log = logging.getLogger("mycelium.memory")


class MemoryService:
    def __init__(
        self,
        bus: Bus,
        vault: Vault,
        index: Index,
        consolidator: Consolidator | None = None,
        embedder: Embedder | None = None,
        decider: Decider | None = None,
        today: Callable[[], date] = date.today,
    ) -> None:
        self.bus = bus
        self.vault = vault
        self.index = index
        self.consolidator = consolidator
        self.embedder = embedder
        self.decider = decider
        self.today = today
        self._sweep: asyncio.Task | None = None  # at most one background sweep queued behind a write

    async def start(self) -> None:
        await self.bus.connect()
        stats = await reindex(self.vault, self.index)
        log.info("indexed vault: %s", stats)
        await self.bus.subscribe("rpc.memory.remember", self._wrap(self.remember), queue="memory")
        await self.bus.subscribe("rpc.memory.lookup", self._wrap(self.lookup), queue="memory")
        await self.bus.subscribe("rpc.memory.recall", self._wrap(self.recall), queue="memory")
        await self.bus.subscribe("rpc.memory.reindex", self._wrap(self.reindex), queue="memory")
        await self.bus.subscribe("rpc.memory.consolidate", self._wrap(self.consolidate), queue="memory")
        await self.bus.subscribe("rpc.memory.rollup", self._wrap(self.rollup), queue="memory")
        await self.bus.subscribe("rpc.memory.embed", self._wrap(self.embed), queue="memory")
        await self.bus.subscribe("rpc.memory.notes", self._wrap(self.notes), queue="memory")
        await self.bus.subscribe("rpc.memory.note", self._wrap(self.note), queue="memory")
        await self.bus.subscribe("rpc.memory.summaries", self._wrap(self.summaries), queue="memory")
        await self.bus.subscribe("rpc.memory.summary", self._wrap(self.summary), queue="memory")
        for action in ("fix", "forget", "edit", "merge", "delete"):
            await self.bus.subscribe(f"rpc.memory.{action}", self._wrap(self._edit(action)), queue="memory")
        await self.bus.subscribe("sys.module.deployed", self.on_module_deployed, queue="memory")
        await self.bus.subscribe("sys.module.removed", self.on_module_removed, queue="memory")

    def _wrap(self, fn):
        async def handler(msg: Message) -> None:
            try:
                reply: BaseModel = await fn(msg.data)
                payload = {"ok": True, **reply.model_dump(mode="json")}
            except ValidationError as e:
                payload = {"ok": False, "error": validation_message(e)}
            except (ValueError, KeyError, TypeError) as e:
                payload = {"ok": False, "error": str(e)}
            except Exception as e:  # never let a handler take the service down
                log.exception("memory handler failed on %s", msg.subject)
                payload = {"ok": False, "error": f"{type(e).__name__}: {e}"}
            if msg.reply:
                await msg.respond(payload)

        return handler

    # ---- handlers ------------------------------------------------------------------------

    async def remember(self, data: dict[str, Any]) -> RememberReply:
        req = RememberRequest.model_validate(data)
        async with self.vault.lock:
            reply = await self._remember(req)
        self.sweep_soon(cause=str(data.get("id")) if data.get("id") else None)
        return reply

    async def _remember(self, req: RememberRequest) -> RememberReply:
        existing = await self.index.get(req.note)
        if existing:
            note = self.vault.read(existing.path)
            created = False
        else:
            note_type = req.type or "thing"
            note = Note(name=req.note, path=self.vault.path_for(req.note, note_type), type=note_type)
            created = True

        for alias in req.aliases:
            if alias not in note.aliases:
                note.aliases.append(alias)
        if req.summary:
            note.summary = req.summary
        if req.fact:
            note.facts.insert(0, Fact(day=req.fact.day or self.today(), text=req.fact.text, source=req.source))

        self.vault.write(note)
        await index_file(self.vault, self.index, note.path)
        return RememberReply(path=note.path, created=created)

    async def lookup(self, data: dict[str, Any]) -> LookupReply:
        req = LookupRequest.model_validate(data)
        matches = await lookup(self.index, req.name)
        return LookupReply(
            matches=[
                LookupMatch(name=m.record.name, path=m.record.path, type=m.record.type, via=m.via, score=m.score)
                for m in matches
            ]
        )

    async def recall(self, data: dict[str, Any]):
        req = RecallRequest.model_validate(data)
        return await recall(
            self.vault,
            self.index,
            req.query,
            today=req.today or self.today(),
            budget=req.budget,
            embedder=self.embedder,
            decider=self.decider,
            cause=str(data.get("id")) if data.get("id") else None,
        )

    async def reindex(self, _data: dict[str, Any]):
        return await reindex(self.vault, self.index)

    async def consolidate(self, data: dict[str, Any]):
        req = ConsolidateRequest.model_validate(data)
        if self.consolidator is None:
            raise ValueError("consolidation is not configured (no event source)")
        day = req.day or self.today() - timedelta(days=1)
        cause = str(data.get("id")) if data.get("id") else None
        report = await self.consolidator.run(day, cause=cause)
        self.sweep_soon(cause)
        return report

    async def rollup(self, data: dict[str, Any]):
        req = RollupRequest.model_validate(data)
        if self.consolidator is None:
            raise ValueError("consolidation is not configured (no event source)")
        cause = str(data.get("id")) if data.get("id") else None
        report = await self.consolidator.rollup(req.period, req.key, cause=cause)
        self.sweep_soon(cause)
        return report

    async def embed(self, data: dict[str, Any]):
        if self.embedder is None:
            raise ValueError("embeddings are off (MEMORY_EMBED=false)")
        return await self.embedder.sweep(cause=str(data.get("id")) if data.get("id") else None)

    # ---- browsing (browse.py): the web app's Memory page, read only -------------------------------------

    async def notes(self, data: dict[str, Any]):
        return await asyncio.to_thread(list_notes, self.vault, NotesRequest.model_validate(data))

    async def note(self, data: dict[str, Any]):
        return await open_note(self.vault, self.index, NoteRequest.model_validate(data))

    async def summaries(self, data: dict[str, Any]):
        return await asyncio.to_thread(list_summaries, self.vault, SummariesRequest.model_validate(data))

    async def summary(self, data: dict[str, Any]):
        return await open_summary(self.vault, self.index, SummaryRequest.model_validate(data))

    # ---- editing by hand (edit.py): the Memory page's fix, remove, edit, merge, delete ------------------

    def _edit(self, action: str):
        models = {
            "fix": FixRequest,
            "forget": ForgetRequest,
            "edit": EditRequest,
            "merge": MergeRequest,
            "delete": NoteRequest,
        }
        do = getattr(edit, action)

        async def handler(data: dict[str, Any]):
            req = models[action].model_validate(data)
            async with self.vault.lock:
                reply, said = await do(self.vault, self.index, req)
            await self._say_edited(said)
            self.sweep_soon(cause=str(data.get("id")) if data.get("id") else None)
            return reply

        return handler

    async def _say_edited(self, said: MemoryEdited) -> None:
        try:
            await self.bus.publish("sys.memory.edited", said)
        except Exception:  # the edit is done; the day's log missing a line must not fail it
            log.exception("could not publish sys.memory.edited for %s", said.note)

    def sweep_soon(self, cause: str | None = None) -> None:
        """Embed what a write just changed, in the background: the caller's reply never waits on the embed slot.
        One queued sweep is enough, since a sweep takes everything stale at the time it runs."""
        if self.embedder is None or (self._sweep is not None and not self._sweep.done()):
            return
        self._sweep = asyncio.create_task(self.embedder.sweep(cause))

    async def on_module_deployed(self, msg: Message) -> None:
        name = str(msg.data.get("name", "")).strip().lower()
        version = str(msg.data.get("version", "")).strip()
        if not NAME_RE.match(name):
            return
        try:
            manifest = await self._manifest_for(name)
            existing = await self.index.get(name)
            if existing:
                note = self.vault.read(existing.path)
            else:
                note = Note(name=name, path=self.vault.path_for(name, "module"), type="module")
            purpose = str(manifest.get("purpose") or f"Module {name}.").strip()
            requests = [f"`rpc.mod.{name}.{a}`" for a in manifest.get("requests") or []]
            asks = f" Exact data lives in the module: ask {', '.join(requests)}." if requests else ""
            note.summary = f"{purpose}{asks}"
            note.facts.insert(
                0, Fact(day=self.today(), text=f"deployed v{version}" if version else "deployed", source="sys")
            )
            self.vault.write(note)
            await index_file(self.vault, self.index, note.path)
            self.sweep_soon()
        except Exception:
            log.exception("could not write module note for %s", name)

    async def on_module_removed(self, msg: Message) -> None:
        """A module deleted for good: its note stops telling Main to ask it, since recall would send Main to a module
        that is gone, and keeps where its data went. Grown again under its name, the next deploy rewrites it."""
        name = str(msg.data.get("name", "")).strip().lower()
        if not NAME_RE.match(name):
            return
        try:
            existing = await self.index.get(name)
            if not existing:
                return
            note = self.vault.read(existing.path)
            data = str(msg.data.get("data") or "").strip()
            was = note.summary.split(" Exact data lives in the module")[0].strip()
            kept = f" Its data was copied to {data}." if data else ""
            note.summary = f"Deleted on {self.today()}: it no longer runs and cannot be asked.{kept} It was: {was}"
            fact = f"deleted, its data copied to {data}" if data else "deleted"
            note.facts.insert(0, Fact(day=self.today(), text=fact, source="sys"))
            self.vault.write(note)
            await index_file(self.vault, self.index, note.path)
            self.sweep_soon()
        except Exception:
            log.exception("could not mark the module note for %s deleted", name)

    async def _manifest_for(self, name: str) -> dict[str, Any]:
        try:
            reply = await self.bus.request("rpc.sys.list", {}, timeout=5.0)
        except Exception as e:
            log.warning("rpc.sys.list unavailable (%s); writing a minimal module note", e)
            return {}
        for row in reply.get("modules") or []:
            if row.get("name") == name:
                return row.get("manifest") or {}
        return {}
