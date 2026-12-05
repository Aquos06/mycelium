"""Browsing the vault, for the web app's Memory page: every note in a list, one note whole with what it links to and
what links to it, the day, week and month summaries, one of them with the facts of its day.

    rpc.memory.notes      NotesRequest      -> NotesReply
    rpc.memory.note       NoteRequest       -> NoteReply
    rpc.memory.summaries  SummariesRequest  -> SummariesReply
    rpc.memory.summary    SummaryRequest    -> SummaryReply

Read only. The files are the truth, so a note and a summary are read from the vault as they are now; the index
answers what a file cannot say about itself: which note has a name, and which notes link to one.
"""

from __future__ import annotations

from datetime import date

from mycelium_sdk.text import one_line

from .index import Index
from .schemas import Period, period_path
from .schemas.rpc import (
    DayFact,
    FactOut,
    NoteRef,
    NoteReply,
    NoteRequest,
    NoteRow,
    NotesReply,
    NotesRequest,
    SummariesReply,
    SummariesRequest,
    SummaryReply,
    SummaryRequest,
    SummaryRow,
)
from .vault import Vault, parse_summary, summary_path

SUMMARY_SHOWN = 240  # of a note's first paragraph, in a list
PREVIEW_SHOWN = 240  # of a summary, in a list


def list_notes(vault: Vault, req: NotesRequest) -> NotesReply:
    """Every note (of one kind), the most recently touched first: the day of its newest fact, then by name."""
    rows = []
    for note in vault.notes():
        if req.type is not None and note.type != req.type:
            continue
        rows.append(
            NoteRow(
                name=note.name,
                path=note.path,
                type=note.type,
                aliases=note.aliases,
                summary=one_line(note.summary, SUMMARY_SHOWN),
                facts=len(note.facts),
                last_day=max((f.day for f in note.facts), default=None),
            )
        )
    rows.sort(key=lambda r: (-(r.last_day or date.min).toordinal(), r.name))
    return NotesReply(notes=rows)


async def open_note(vault: Vault, index: Index, req: NoteRequest) -> NoteReply:
    record = await index.get(req.name)
    if record is None or not vault.exists(record.path):
        raise ValueError(f"no note named {req.name!r}")
    note = vault.read(record.path)
    backlinks = sorted(
        (
            NoteRef(name=r.name, path=r.path, type=r.type)
            for r in await index.backlinks(note.name)
            if r.name != note.name
        ),
        key=lambda r: r.name,
    )
    return NoteReply(
        name=note.name,
        path=note.path,
        type=note.type,
        aliases=note.aliases,
        summary=note.summary,
        facts=[
            FactOut(day=f.day, text=f.text, source=f.source)
            for f in sorted(note.facts, key=lambda f: f.day, reverse=True)
        ],
        links=[await _ref(index, name) for name in note.links if name != note.name],
        backlinks=backlinks,
    )


def list_summaries(vault: Vault, req: SummariesRequest) -> SummariesReply:
    """The summaries of one period, newest first (their keys sort as their dates do)."""
    found = sorted((s for s in vault.summaries() if s.period == req.period), key=lambda s: s.key, reverse=True)
    rows = [
        SummaryRow(period=s.period, key=s.key, path=s.path, preview=one_line(s.text, PREVIEW_SHOWN))
        for s in found[: req.limit]
    ]
    return SummariesReply(period=req.period, summaries=rows, total=len(found))


async def open_summary(vault: Vault, index: Index, req: SummaryRequest) -> SummaryReply:
    """One summary whole; a day's also with every fact a note got that day, which is what the day left behind."""
    if req.period == "day":
        day = date.fromisoformat(req.key)
        path = summary_path(day)
    else:
        day, path = None, period_path(Period(req.period), req.key)
    if not vault.exists(path):
        raise ValueError(f"no {req.period} summary for {req.key}")
    s = parse_summary(path, vault.raw(path))
    facts: list[DayFact] = []
    if day is not None:
        paths: dict[str, str | None] = {}
        for f in await index.facts(day=day):
            if f.note not in paths:
                paths[f.note] = (await _ref(index, f.note)).path
            facts.append(DayFact(note=f.note, path=paths[f.note], day=f.day, text=f.text, source=f.source))
        facts.sort(key=lambda f: f.note)
    return SummaryReply(
        period=s.period,
        key=s.key,
        path=s.path,
        text=s.text,
        links=[await _ref(index, name) for name in s.links],
        facts=facts,
    )


async def _ref(index: Index, name: str) -> NoteRef:
    record = await index.get(name)
    return NoteRef(name=name, path=record.path, type=record.type) if record else NoteRef(name=name)
