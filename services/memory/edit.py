"""Putting memory right by hand, from the web app's Memory page: a fact that is wrong, a fact that should not be
there, a note's state or names, two notes that are one thing, a note that should not exist.

    rpc.memory.fix     FixRequest     -> NoteReply     a fact's text or day
    rpc.memory.forget  ForgetRequest  -> NoteReply     one fact removed
    rpc.memory.edit    EditRequest    -> NoteReply     the state paragraph, the other names
    rpc.memory.merge   MergeRequest   -> MergeReply    `name` into `into`; links to it follow
    rpc.memory.delete  NoteRequest    -> DeleteReply   the whole note

The files are the truth, so every change is a change to a file, then the index follows. A fix, a removal and an
edit change their own line of the file and leave the rest as it was written (a section Hansen added in Obsidian
stays). Nothing is destroyed: a deleted or merged-away note's file goes to .trash/ in the vault. The summaries
keep their own words: a day's summary that said the old thing still says it. Each function returns its reply and one line saying
what Hansen did (sys.memory.edited), which the nightly review reads so it does not write the old words back.
Hansen's own note and a module's note (the system writes it) cannot be deleted or merged away.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime

from mycelium_sdk.text import one_line

from .browse import open_note
from .index import Index
from .indexer import index_file
from .schemas import Fact, Note, NoteType
from .schemas.rpc import (
    DeleteReply,
    EditRequest,
    FactAt,
    FixRequest,
    ForgetRequest,
    MemoryEdited,
    MergeReply,
    MergeRequest,
    NoteReply,
    NoteRequest,
)
from .vault import Vault, parse_note, set_aliases, set_summary, swap_fact

LINK = re.compile(r"\[\[([^\]|#]+)([|#][^\]]*)?\]\]")
SAID = 160  # chars of a fact in the line that says what was done


def relink(text: str, old: str, new: str) -> str:
    """Every [[old]] in the text named as `new`: [[old]] -> [[new]], [[people/old|小美]] -> [[new|小美]]."""

    def swap(m: re.Match[str]) -> str:
        target = m.group(1).strip().lower().removesuffix(".md").rsplit("/", 1)[-1]
        return f"[[{new}{m.group(2) or ''}]]" if target == old else m.group(0)

    return LINK.sub(swap, text)


async def _note(vault: Vault, index: Index, name: str) -> Note:
    record = await index.get(name)
    if record is None or not vault.exists(record.path):
        raise ValueError(f"no note named {name!r}")
    return vault.read(record.path)


def _find(note: Note, at: FactAt) -> int:
    for i, f in enumerate(note.facts):
        if f.day == at.day and _flat(f.text) == at.text:
            return i
    raise ValueError(f"{note.name} has no fact on {at.day} saying {one_line(at.text, 80)!r}; it may have changed")


def _flat(text: str) -> str:
    return " ".join(text.split())


async def _save(vault: Vault, index: Index, note: Note, raw: str | None) -> NoteReply:
    """Write the note and answer with it as it is now. `raw` is its file with only the edited line changed: used when
    it reads back as the note we mean, so whatever else Hansen wrote in the file stays; else the note is rendered."""
    if raw is not None and _same(parse_note(note.path, raw), note):
        vault.write_text(note.path, raw)
    else:
        vault.write(note)
    await index_file(vault, index, note.path)
    return await open_note(vault, index, NoteRequest(name=note.name))


def _same(a: Note, b: Note) -> bool:
    facts = lambda n: sorted((f.day, f.text, f.source or "") for f in n.facts)  # noqa: E731
    return (a.type, a.aliases, a.summary, facts(a)) == (b.type, b.aliases, b.summary, facts(b))


async def fix(vault: Vault, index: Index, req: FixRequest) -> tuple[NoteReply, MemoryEdited]:
    note = await _note(vault, index, req.name)
    i = _find(note, req)
    old = note.facts[i]
    new = Fact(day=req.new_day or old.day, text=req.new_text or old.text, source="hansen")  # his words now
    if (new.day, new.text) == (old.day, old.text):
        raise ValueError("nothing to change: the fact already says that")
    if any(f.day == new.day and _flat(f.text) == new.text for j, f in enumerate(note.facts) if j != i):
        raise ValueError(f"{note.name} already has that fact on {new.day}; remove this one instead")
    raw = swap_fact(vault.raw(note.path), old.day, _flat(old.text), new)
    note.facts[i] = new
    was, now = one_line(old.text, SAID), one_line(new.text, SAID)
    moved = f" ({old.day} -> {new.day})" if new.day != old.day else ""
    said = f'Hansen corrected memory, note {note.name}: "{was}" is wrong, it is "{now}"{moved}.'
    if new.text == old.text:
        said = f'Hansen corrected memory, note {note.name}: "{was}" was on {new.day}, not {old.day}.'
    return await _save(vault, index, note, raw), MemoryEdited(note=note.name, action="fix", text=said)


async def forget(vault: Vault, index: Index, req: ForgetRequest) -> tuple[NoteReply, MemoryEdited]:
    note = await _note(vault, index, req.name)
    old = note.facts.pop(_find(note, req))
    raw = swap_fact(vault.raw(note.path), old.day, _flat(old.text), None)
    said = f'Hansen removed from memory, note {note.name}: "{one_line(old.text, SAID)}" ({old.day}). Do not keep it.'
    return await _save(vault, index, note, raw), MemoryEdited(note=note.name, action="forget", text=said)


async def _free(index: Index, alias: str, note: Note) -> None:
    """A name two notes answer to makes every later mention a guess: refuse it."""
    taken = await index.get(alias)
    others = [taken] if taken else await index.by_alias(alias)
    for r in others:
        if r.name != note.name:
            raise ValueError(f"{alias!r} is already a name of the note {r.name}; if they are one thing, merge them")


async def edit(vault: Vault, index: Index, req: EditRequest) -> tuple[NoteReply, MemoryEdited]:
    note = await _note(vault, index, req.name)
    raw = vault.raw(note.path)
    done: list[str] = []
    if req.summary is not None and req.summary != note.summary:
        note.summary = req.summary
        raw = set_summary(raw, req.summary)
        done.append(f'its state now reads "{one_line(req.summary, SAID)}"')
    if req.aliases is not None and req.aliases != note.aliases:
        for alias in req.aliases:
            if alias not in note.aliases:
                await _free(index, alias, note)
        gone = [a for a in note.aliases if a not in req.aliases]
        note.aliases = req.aliases
        raw = set_aliases(raw, req.aliases, note.type)
        done.append(f"its other names are {', '.join(req.aliases) or 'none'}")
        if gone:
            done.append(f"it is not called {', '.join(gone)}")
    if not done:
        raise ValueError("nothing to change: the note already says that")
    said = f"Hansen edited memory, note {note.name}: {'; '.join(done)}."
    return await _save(vault, index, note, raw), MemoryEdited(note=note.name, action="edit", text=said)


def _stays(note: Note, doing: str) -> None:
    if note.type == NoteType.SELF:
        raise ValueError(f"{note.name} is Hansen's own note and cannot be {doing}; fix or remove its facts instead")
    if note.type == NoteType.MODULE:
        raise ValueError(f"{note.name} is a module's note, written by the system; delete the module instead")


def _stamp() -> str:
    return datetime.now(UTC).strftime("%Y%m%d-%H%M%SZ")  # UTC, and the name says so


async def merge(vault: Vault, index: Index, req: MergeRequest) -> tuple[MergeReply, MemoryEdited]:
    gone = await _note(vault, index, req.name)
    stays = await _note(vault, index, req.into)
    _stays(gone, "merged away")
    if stays.type == NoteType.MODULE:
        raise ValueError(f"{stays.name} is a module's note, written by the system; nothing can be merged into it")

    for alias in [gone.name, *gone.aliases]:
        if alias != stays.name and alias not in stays.aliases:
            stays.aliases.append(alias)
    if gone.summary and gone.summary != stays.summary:
        stays.summary = f"{stays.summary} {gone.summary}".strip()
    have = {(f.day, " ".join(f.text.split())) for f in stays.facts}
    moved = [f for f in gone.facts if (f.day, " ".join(f.text.split())) not in have]
    stays.facts.extend(moved)
    stays.summary = relink(stays.summary, gone.name, stays.name)
    stays.facts = [f.model_copy(update={"text": relink(f.text, gone.name, stays.name)}) for f in stays.facts]

    # the note that stays first, then the other is taken away: a failure in between leaves both, never neither
    vault.write(stays)
    kept = vault.trash(gone.path, _stamp())
    await index.delete_note(gone.path)
    await index_file(vault, index, stays.path)
    relinked = 0
    for path in vault.paths():  # the other notes and the summaries that name it, changed in place
        if path == stays.path:
            continue
        text = vault.raw(path)
        new = relink(text, gone.name, stays.name)
        if new != text:
            vault.write_text(path, new)
            relinked += 1
            try:
                await index_file(vault, index, path)
            except ValueError:  # a file under summaries/ that is not a summary: relinked, never indexed
                continue
    said = f"Hansen merged memory's note {gone.name} into {stays.name}: they are the same; use {stays.name}."
    reply = MergeReply(name=stays.name, path=stays.path, moved=len(moved), relinked=relinked, kept=kept)
    return reply, MemoryEdited(note=stays.name, action="merge", text=said)


async def delete(vault: Vault, index: Index, req: NoteRequest) -> tuple[DeleteReply, MemoryEdited]:
    note = await _note(vault, index, req.name)
    _stays(note, "deleted")
    kept = vault.trash(note.path, _stamp())
    await index.delete_note(note.path)
    said = f"Hansen deleted memory's note {note.name}. Do not make it again from today's chat."
    return DeleteReply(name=note.name, kept=kept), MemoryEdited(note=note.name, action="delete", text=said)
