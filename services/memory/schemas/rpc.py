"""rpc.memory.* requests and replies: the contract Main and mctl code against.

    rpc.memory.remember     RememberRequest   -> RememberReply
    rpc.memory.lookup       LookupRequest     -> LookupReply
    rpc.memory.recall       RecallRequest     -> RecallPack (recall.py)
    rpc.memory.reindex      {}                -> IndexStats (index.py)
    rpc.memory.consolidate  ConsolidateRequest -> ConsolidationReport (consolidate.py)
    rpc.memory.rollup       RollupRequest      -> RollupReport (consolidate.py)
    rpc.memory.notes        NotesRequest       -> NotesReply      (browsing: the web app's Memory page)
    rpc.memory.note         NoteRequest        -> NoteReply
    rpc.memory.summaries    SummariesRequest   -> SummariesReply
    rpc.memory.summary      SummaryRequest     -> SummaryReply
    rpc.memory.fix          FixRequest         -> NoteReply       (editing by hand: edit.py)
    rpc.memory.forget       ForgetRequest      -> NoteReply
    rpc.memory.edit         EditRequest        -> NoteReply
    rpc.memory.merge        MergeRequest       -> MergeReply
    rpc.memory.delete       NoteRequest        -> DeleteReply

The handler adds ok=true; errors are {"ok": false, "error": "<field>: <message>"}.
"""

from __future__ import annotations

from datetime import date

from pydantic import BaseModel, Field, field_validator, model_validator

from .periods import Period, parse_period_key
from .recall import MatchVia
from .vault import NAME_RE, NoteType

DEFAULT_BUDGET = 8


def _collapse(text: str) -> str:
    return " ".join(text.split())


class FactIn(BaseModel):
    text: str = Field(min_length=1)
    day: date | None = None  # default: today

    @field_validator("text")
    @classmethod
    def _text(cls, v: str) -> str:
        v = _collapse(v)
        if not v:
            raise ValueError("fact.text is required")
        return v


class RememberRequest(BaseModel):
    note: str
    type: NoteType | None = None  # used only when the note does not exist yet
    aliases: list[str] = Field(default_factory=list)
    summary: str | None = None  # replaces the note's first paragraph
    fact: FactIn | None = None
    source: str | None = None  # ev:<id> | hansen | consolidation | sys

    @field_validator("note")
    @classmethod
    def _note(cls, v: str) -> str:
        v = v.strip().lower()
        if not NAME_RE.match(v):
            raise ValueError(f"bad note name: {v!r}")
        return v

    @field_validator("aliases")
    @classmethod
    def _aliases(cls, v: list[str]) -> list[str]:
        out: list[str] = []
        for a in v:
            a = a.strip().lower()
            if a and a not in out:
                out.append(a)
        return out

    @field_validator("summary")
    @classmethod
    def _summary(cls, v: str | None) -> str | None:
        return _collapse(v) if v is not None else None

    @model_validator(mode="after")
    def _something_to_remember(self) -> RememberRequest:
        if self.fact is None and not self.summary:
            raise ValueError("a fact or a summary is required")
        return self


class RememberReply(BaseModel):
    path: str
    created: bool


class LookupRequest(BaseModel):
    name: str = Field(min_length=1)

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("name is required")
        return v


class LookupMatch(BaseModel):
    name: str
    path: str
    type: str
    via: MatchVia
    score: float


class LookupReply(BaseModel):
    matches: list[LookupMatch] = Field(default_factory=list)


class RecallRequest(BaseModel):
    query: str = Field(min_length=1)
    budget: int = Field(default=DEFAULT_BUDGET, ge=1, le=50)
    today: date | None = None  # for replays and tests; default: the service's clock

    @field_validator("query")
    @classmethod
    def _query(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("query is required")
        return v


class ConsolidateRequest(BaseModel):
    day: date | None = None  # default: yesterday by the service's clock


class RollupRequest(BaseModel):
    period: Period
    key: str  # 2026-W43 | 2026-10, any case

    @model_validator(mode="after")
    def _key_matches_period(self) -> RollupRequest:
        self.key = parse_period_key(self.period, self.key)  # raises a ValueError naming the problem
        return self


# ---- browsing: what the web app's Memory page reads (browse.py) ------------------------------------------

SUMMARY_KINDS = ("day", "week", "month")


def _summary_kind(v: str) -> str:
    v = v.strip().lower()
    if v not in SUMMARY_KINDS:
        raise ValueError(f"period must be one of {', '.join(SUMMARY_KINDS)}")
    return v


class NotesRequest(BaseModel):
    type: NoteType | None = None  # only notes of this kind; None: all


class NoteRow(BaseModel):
    """A note in a list: what it is, its current state in a line, and how much it holds."""

    name: str
    path: str
    type: str
    aliases: list[str] = Field(default_factory=list)
    summary: str = ""  # its first paragraph, cut to a line or two
    facts: int = 0
    last_day: date | None = None  # its newest fact's day: when something last happened to it


class NotesReply(BaseModel):
    notes: list[NoteRow] = Field(default_factory=list)  # most recently touched first, then by name


class NoteRequest(BaseModel):
    name: str  # the note's name (its file's stem): mei, ramen-place-xinyi, hansen

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        v = v.strip().lower()
        if not NAME_RE.match(v):
            raise ValueError(f"bad note name: {v!r}")
        return v


class NoteRef(BaseModel):
    """Another note, by name; `path` None when no note has that name (a [[link]] to nothing yet)."""

    name: str
    path: str | None = None
    type: str | None = None


class FactOut(BaseModel):
    day: date
    text: str
    source: str | None = None  # ev:<id> | hansen | consolidation | sys


class NoteReply(BaseModel):
    name: str
    path: str
    type: str
    aliases: list[str] = Field(default_factory=list)
    summary: str = ""
    facts: list[FactOut] = Field(default_factory=list)  # newest first
    links: list[NoteRef] = Field(default_factory=list)  # the notes it names with [[...]]
    backlinks: list[NoteRef] = Field(default_factory=list)  # the notes that name it


class SummariesRequest(BaseModel):
    period: str = "day"  # day | week | month
    limit: int = Field(default=60, ge=1, le=400)

    @field_validator("period")
    @classmethod
    def _period(cls, v: str) -> str:
        return _summary_kind(v)


class SummaryRow(BaseModel):
    period: str
    key: str  # 2026-10-14 | 2026-W42 | 2026-10
    path: str
    preview: str = ""  # its first lines


class SummariesReply(BaseModel):
    period: str
    summaries: list[SummaryRow] = Field(default_factory=list)  # newest first
    total: int = 0  # of that period, before `limit`


class SummaryRequest(BaseModel):
    period: str
    key: str

    @model_validator(mode="after")
    def _key(self) -> SummaryRequest:
        self.period = _summary_kind(self.period)
        if self.period == "day":
            self.key = date.fromisoformat(self.key.strip()).isoformat()  # a ValueError names the problem
        else:
            self.key = parse_period_key(Period(self.period), self.key)
        return self


class DayFact(BaseModel):
    note: str
    path: str | None = None
    day: date
    text: str
    source: str | None = None


class SummaryReply(BaseModel):
    period: str
    key: str
    path: str
    text: str
    links: list[NoteRef] = Field(default_factory=list)
    facts: list[DayFact] = Field(default_factory=list)  # a day: every fact any note got that day


# ---- editing by hand: Hansen puts memory right from the Memory page (edit.py) ------------------------------


class FactAt(NoteRequest):
    """One fact of a note, named by what it says now: its day and its text."""

    day: date
    text: str = Field(min_length=1)

    @field_validator("text")
    @classmethod
    def _text(cls, v: str) -> str:
        v = _collapse(v)
        if not v:
            raise ValueError("text is required")
        return v


class FixRequest(FactAt):
    """Change what a fact says, the day it is about, or both."""

    new_text: str | None = None
    new_day: date | None = None

    @field_validator("new_text")
    @classmethod
    def _new_text(cls, v: str | None) -> str | None:
        if v is None:
            return None
        v = _collapse(v)
        if not v:
            raise ValueError("new_text is empty: to remove the fact, use rpc.memory.forget")
        return v

    @model_validator(mode="after")
    def _something_to_change(self) -> FixRequest:
        if self.new_text is None and self.new_day is None:
            raise ValueError("new_text or new_day is required")
        return self


class ForgetRequest(FactAt):
    """Remove one fact from a note."""


class EditRequest(NoteRequest):
    """Rewrite a note's current state, or say all its other names again (the list replaces the old one)."""

    summary: str | None = None
    aliases: list[str] | None = None

    @field_validator("summary")
    @classmethod
    def _summary(cls, v: str | None) -> str | None:
        return _collapse(v) if v is not None else None

    @field_validator("aliases")
    @classmethod
    def _aliases(cls, v: list[str] | None) -> list[str] | None:
        if v is None:
            return None
        out: list[str] = []
        for a in v:
            a = _collapse(a).lower()
            if a and a not in out:
                out.append(a)
        return out

    @model_validator(mode="after")
    def _something_to_change(self) -> EditRequest:
        if self.summary is None and self.aliases is None:
            raise ValueError("summary or aliases is required")
        return self


class MergeRequest(NoteRequest):
    """`name` is the same thing as `into`: its facts and names move there and it is gone."""

    into: str

    @field_validator("into")
    @classmethod
    def _into(cls, v: str) -> str:
        v = v.strip().lower()
        if not NAME_RE.match(v):
            raise ValueError(f"bad note name: {v!r}")
        return v

    @model_validator(mode="after")
    def _two_notes(self) -> MergeRequest:
        if self.name == self.into:
            raise ValueError("a note cannot be merged into itself")
        return self


class MergeReply(BaseModel):
    name: str  # the note that stays
    path: str
    moved: int = 0  # facts it gained
    relinked: int = 0  # other files whose [[links]] now name it
    kept: str  # where the merged note's file was put, outside what memory reads


class DeleteReply(BaseModel):
    name: str
    kept: str  # where its file was put, outside what memory reads


class MemoryEdited(BaseModel):
    """sys.memory.edited: Hansen changed memory by hand. `text` says it in a line, for the day's log: the nightly
    review reads it, so what was removed or put right is not written back from the day's chat."""

    note: str
    action: str  # fix | forget | edit | merge | delete
    text: str
