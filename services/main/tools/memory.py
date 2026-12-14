"""The memory tools: `remember` writes to the vault, `recall` opens more of it, `correct` puts right a fact the
vault has wrong or takes one out (rpc.memory.*)."""

from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import date
from pathlib import PurePosixPath
from typing import Any

from pydantic import BaseModel, Field, field_validator, model_validator

from mycelium_sdk import NOTE_NAME, NoteType  # the same list memory files notes by, and the same names

from .base import Saved, Tool, ToolContext

# ---- remember --------------------------------------------------------------------------------------

# where a fact goes, as a refused call is told: the planner made up a note for each logged expense (taxi-fare-nov3,
# breakfast-2026-11-03, mei-expenses) or left the note out and the entry was lost
WHERE = (
    "the note is one lasting person, place, project, routine or thing, by its name, or hansen for Hansen's own "
    "facts. Money spent goes in expense-log, another kind of log (a weight, a reading) in its own <kind>-log, each "
    "entry with its `day`: never a new note for one entry or one day"
)
LINK = re.compile(r"\[\[([^\[\]|]+)(?:\|[^\[\]]*)?\]\]")  # [[mei]], [[people/mei|小美]]
# a date in a note's name: one day's entry, not a lasting thing (2026-11-03, nov3, november-3)
DATED = re.compile(
    r"\d{4}-\d{1,2}|(?:^|[-_])(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*-?\d{1,2}(?:[-_]|$)"
)


def note_slug(v: str) -> str:
    """The slug, also when the planner hands back the path it saw in the pack (people/mei.md -> mei) or a link
    ([[mei]]). A sentence is not a note, and neither is a name with a date in it (taxi-fare-nov3)."""
    given = v
    v = v.strip().lower()
    if m := LINK.fullmatch(v):
        v = m.group(1).strip()
    if v.startswith("summaries/"):
        raise ValueError("a day summary is not a note; name the person, place or thing it is about")
    *folders, v = v.removesuffix(".md").split("/")
    if not all(NOTE_NAME.match(p) for p in [*folders, v]):
        raise ValueError(f"{given!r} is not a note's name ({WHERE}); what happened goes in `fact`")
    if DATED.search(v):
        raise ValueError(f"{v!r} is one day's note: {WHERE}")
    return v


class RememberArgs(BaseModel):
    note: str = Field(
        min_length=1,
        description=(
            "entity slug (mei, ramen-place-xinyi) or the note path the memory pack shows (people/mei.md); hansen for "
            "Hansen; expense-log for money spent no module takes"
        ),
    )
    type: NoteType | None = Field(default=None, description="only used when the note is new")
    aliases: list[str] = Field(default_factory=list, description="other names, e.g. 小美")
    fact: str | None = Field(
        default=None,
        description="what happened or is true, one line, past tense, without the date: 'is moving to Tainan in December'",
    )
    day: date | None = Field(default=None, description="YYYY-MM-DD the fact is about; default today")
    summary: str | None = Field(default=None, description="replace the note's current-state paragraph")

    @model_validator(mode="before")
    @classmethod
    def _note_given(cls, data: Any) -> Any:
        """A call without a note is told where its fact goes, so the next one does not make a note up."""
        if isinstance(data, dict) and not str(data.get("note") or "").strip():
            raise ValueError(f"note is missing: {WHERE}")
        return data

    @field_validator("note")
    @classmethod
    def _slug(cls, v: str) -> str:
        return note_slug(v)

    @model_validator(mode="after")
    def _date_goes_in_day(self) -> RememberArgs:
        """'2026-10-23 moved to Tainan' -> day=2026-10-23, fact='moved to Tainan'; a day without a fact is a mistake."""
        if self.fact and (m := re.match(r"^(\d{4}-\d{2}-\d{2})\s+(.+)$", self.fact.strip())):
            self.fact = m.group(2)
            self.day = self.day or date.fromisoformat(m.group(1))
        if self.day is not None and not self.fact:
            raise ValueError("day only makes sense together with a fact")
        return self


class FactPayload(BaseModel):
    text: str
    day: date | None = None


class RememberPayload(BaseModel):
    """The rpc.memory.remember request as Main fills it (memory validates it again as RememberRequest)."""

    note: str
    source: str
    type: NoteType | None = None
    aliases: list[str] | None = None
    fact: FactPayload | None = None
    summary: str | None = None


KINDS = {"people": "person", "places": "place"}  # a vault folder, as the refusal names it


def opened_in(pack: Mapping[str, Any] | None) -> dict[str, str]:
    """The notes a recall opened, for whatever reason, each with its folder: {"jason": "people", "hansen": ""}."""
    out: dict[str, str] = {}
    for item in (pack or {}).get("items") or []:
        path = PurePosixPath(str(item.get("note") or ""))
        if path.stem:
            out[path.stem] = str(path.parent).strip(".")
    return out


def named_in(pack: Mapping[str, Any] | None) -> dict[str, str]:
    """The notes a recall found by name (its `used.names`), each with its folder: {"jason": "people"}. A note the
    pack opened for another reason (a date, a link, near in meaning) is not named."""
    names = set(((pack or {}).get("used") or {}).get("names") or [])
    return {n: f for n, f in opened_in(pack).items() if n in names}


async def _named_before(ctx: ToolContext) -> dict[str, str]:
    """What memory finds named in the last few messages, asked once a turn. A memory that does not answer names
    nothing, and the write goes on as it went before."""
    heard = ctx.heard
    if heard.named_before is None:
        pack = None
        if heard.before:
            try:
                payload = RecallPayload(query=heard.before, budget=ctx.recall_budget)
                pack = await ctx.bus.request("rpc.memory.recall", payload, timeout=5.0)
            except Exception:
                pack = None
        heard.named_before = named_in(pack if pack and pack.get("ok", True) else None)
    return heard.named_before


def _guess(note: str, folder: str, same: list[str], where: str) -> str:
    names = f"{', '.join(same[:-1])} and {same[-1]}"
    return (
        f"not saved: Hansen's message does not name the {KINDS.get(folder, 'note')} it is about, and {names} {where}, "
        f"so {note} is a guess. Call `ask` with them as the choices, and remember it once Hansen picks."
    )


async def unclear(note: str, ctx: ToolContext) -> str:
    """Why writing to `note` is a guess, or "". Hansen's message names no note of its kind, and the note is one of
    two or more of that kind named just before ("remember he got promoted", after lunch with Jason and Kevin), or,
    with none of them named before, one of two or more people or places memory opened for the message ("she got the
    job", with Mei and Lin in memory). The one note of its kind named just before is who a "he" means. Hansen's own
    note is never a guess, and memory is asked about the thread only for a note the message does not name."""
    heard = ctx.heard
    if note == ctx.source or note in heard.named:
        return ""
    spoken = set(heard.named.values())  # the message names one of that kind: the note is that one, or another
    before = await _named_before(ctx)
    if (folder := before.get(note)) is not None:
        same, where = [n for n, f in before.items() if f == folder], "were all named just before"
    elif (folder := heard.opened.get(note)) in KINDS:
        same, where = [n for n, f in heard.opened.items() if f == folder], "all came up in memory"
    else:
        return ""
    return _guess(note, folder, same, where) if len(same) > 1 and folder not in spoken else ""


WORD = re.compile(r"[^\W\d_]+|\d+")  # a run of letters or of digits (in CJK, which has no spaces: each character)
CJK = re.compile(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]")
ISO_DAY = re.compile(r"\d{4}-\d{2}-\d{2}")
SAME = 0.75  # the share of words two wordings of one fact have in common, at least


def _words(fact: str) -> set[str]:
    out: set[str] = set()
    for w in WORD.findall(ISO_DAY.sub(" ", fact.lower())):
        out.update(CJK.findall(w), CJK.sub(" ", w).split())
    return out


def same_fact(a: str, b: str) -> bool:
    """Two wordings of one fact: the same numbers, and three in four of their words shared, a date in them aside
    ("finished reading Project Hail Mary and loved it (2026-11-02)", "finished reading Project Hail Mary last night
    and loved it"). "ran 5 km" and "ran 10 km" are two facts; so are "likes the shoyu ramen" and "likes the miso
    ramen"."""
    wa, wb = _words(a), _words(b)
    if not wa or not wb:
        return a.strip().lower() == b.strip().lower()
    if {w for w in wa if w.isdigit()} != {w for w in wb if w.isdigit()}:
        return False
    return len(wa & wb) / len(wa | wb) >= SAME


def _saved_before(args: RememberArgs, ctx: ToolContext) -> Saved | None:
    """The fact this turn already wrote to the note that `args.fact` says again (a day left out matches any)."""
    if not args.fact:
        return None
    for s in ctx.saved:
        if (
            s.note == args.note
            and (s.day is None or args.day is None or s.day == args.day)
            and same_fact(s.fact, args.fact)
        ):
            return s
    return None


async def remember(args: RememberArgs, ctx: ToolContext) -> dict[str, Any]:
    if why := await unclear(args.note, ctx):
        return {"ok": False, "error": why}
    if before := _saved_before(args, ctx):  # said twice: write only what else the call carries (aliases, a summary)
        if not args.aliases and args.summary is None:
            return {"ok": True, "path": before.result.get("path"), "already_saved": before.fact}
        args = args.model_copy(update={"fact": None, "day": None})
    payload = RememberPayload(
        note=args.note,
        source=ctx.source,
        type=args.type,
        aliases=args.aliases or None,
        fact=FactPayload(text=args.fact, day=args.day) if args.fact else None,
        summary=args.summary,
    )
    result = await ctx.bus.request(
        "rpc.memory.remember", payload.model_dump(mode="json", exclude_none=True), timeout=5.0
    )
    if args.fact and result.get("ok"):
        ctx.saved.append(Saved(note=args.note, fact=args.fact, day=args.day, result=result))
    return result


REMEMBER = Tool(
    name="remember",
    description=(
        "Write to long-term memory. Use when Hansen states a durable fact about a person, place, project, "
        "routine, thing or himself, or asks you to remember something. The note is the entity "
        "(lowercase slug: mei, ramen-place-xinyi, hansen); the fact is one dated line about it. Money spent that no "
        "module takes goes in expense-log, another log in its own <kind>-log. "
        "Put [[other-note]] around names of other notes. Only about the one Hansen's words name or can only mean: "
        "when a she, he or that place could be more than one, call `ask` first instead of picking one."
    ),
    args=RememberArgs,
    handler=remember,
)


# ---- recall ----------------------------------------------------------------------------------------


class RecallArgs(BaseModel):
    query: str = Field(min_length=1, description="a name, place, project or date to open")
    budget: int | None = Field(default=None, ge=1, le=20, description="max notes to open; default 8")


class RecallPayload(BaseModel):
    """The rpc.memory.recall request."""

    query: str
    budget: int = Field(ge=1)


async def recall(args: RecallArgs, ctx: ToolContext) -> dict[str, Any]:
    payload = RecallPayload(query=args.query, budget=args.budget or ctx.recall_budget)
    return await ctx.bus.request("rpc.memory.recall", payload, timeout=5.0)


RECALL = Tool(
    name="recall",
    description="Open more memory when the pack below is not enough: another name, place, project or date.",
    args=RecallArgs,
    handler=recall,
)


# ---- correct ---------------------------------------------------------------------------------------

LISTED = 12  # the facts a refused call is shown, newest first
FOUND = 0.6  # the share of `wrong`'s words a fact must have to be the one meant
CLEAR = 0.2  # and how far ahead of the next fact it must be
DATE_LEAD = re.compile(r"^(?:[-*]\s+)?(\d{4}-\d{2}-\d{2})[\s:]*")  # "- 2026-10-14 " before a copied line


# what a message that corrects memory or asks it to forget says, somewhere: news ("mei moved to tainan last week",
# "I switched my climbing days") has none of it, and the model still rewrote the old line with it one run in three
SAYS_WRONG = re.compile(
    r"\b(?:no|not|never|wrong|wrongly|incorrect|mistake|mistaken|mixed up|actually|correction|correct|fix|instead"
    r"|forget|remove|delete|erase|drop|take\b.{0,40}\bout|get rid|you have|you had|you(?:['’]ve| have)? got"
    r"|memory has)\b"
    r"|n['’]t\b"  # isn't, wasn't, hasn't, can't, with either apostrophe
    r"|[不沒没非錯错誤误忘刪删別别]|更正|修正|改成|改為|改为|拿掉|去掉|ではな|じゃな|違|間違|忘れ|消し|削除",
    re.I,
)
NEWS = (
    "not changed: Hansen's message does not say memory is wrong or ask to forget anything, so this is news, not a "
    "correction. The old line was true when it was written and stays: `remember` the new fact."
)


class CorrectArgs(BaseModel):
    note: str = Field(min_length=1, description="the note that has it wrong: its slug (mei) or its path in the pack")
    wrong: str = Field(
        min_length=1,
        description=(
            "the fact as memory has it now, copied from the note's line: "
            "'dinner at [[ramen-place]], moving to Tainan in December'"
        ),
    )
    right: str | None = Field(
        default=None,
        description=(
            "the whole fact as it should read now, one line, without the date: keep the parts that were right "
            "('dinner at [[ramen-place]], moving to Tainan in January')"
        ),
    )
    day: date | None = Field(default=None, description="YYYY-MM-DD the fact is under now, as its line shows")
    new_day: date | None = Field(default=None, description="YYYY-MM-DD, when the fact is under the wrong day")
    remove: bool = Field(default=False, description="true to take the fact out of memory instead of rewriting it")

    @field_validator("note")
    @classmethod
    def _slug(cls, v: str) -> str:
        return note_slug(v)

    @model_validator(mode="before")
    @classmethod
    def _day_in_the_line(cls, data: Any) -> Any:
        """A line copied from the pack comes with its dash and date: '- 2026-10-14 dinner ...' is the fact 'dinner
        ...' of that `day` (which of two lines saying the same is meant). A `right` that comes back with another date
        says the day was the mistake: that date is `new_day`."""
        if not isinstance(data, dict):
            return data
        data = dict(data)
        for key, goes_in in (("wrong", "day"), ("right", "new_day")):
            if not isinstance(data.get(key), str):
                continue
            line = " ".join(data[key].split())
            if m := DATE_LEAD.match(line):
                line = line[m.end() :]
                if not data.get(goes_in):
                    data[goes_in] = m.group(1)
            data[key] = line or None
        return data

    @model_validator(mode="after")
    def _one_change(self) -> CorrectArgs:
        if self.remove and (self.right or self.new_day):
            raise ValueError("remove takes the fact out: leave `right` and `new_day` empty, or set remove to false")
        if not self.remove and not self.right and self.new_day is None:
            raise ValueError("give `right` (the fact as it should read), `new_day`, or remove: true")
        return self


class FixPayload(BaseModel):
    """The rpc.memory.fix request (new_text or new_day), and without them the rpc.memory.forget one."""

    name: str
    day: date
    text: str
    new_text: str | None = None
    new_day: date | None = None


def _flat(text: str) -> str:
    return " ".join(text.split()).lower()


SMALL = frozenset("a an the of to in on at for and or with is was it that this my her his she he i".split())


def _digits(words: set[str]) -> set[str]:
    return {w for w in words if w.isdigit()}


def _meant(wrong: str, facts: list[dict[str, Any]], day: date | None = None) -> tuple[dict[str, Any] | None, bool]:
    """The fact `wrong` means and whether it was copied exactly. The same words on two days is the one on `day`, and
    nobody when no day says which. Said in other words, it is the one fact that has most of its words (the small
    ones aside, and no number the fact lacks), clearly ahead of the next; none or two alike is nobody (None)."""
    on_day = [f for f in facts if day is not None and str(f.get("day")) == day.isoformat()]
    same = [f for f in on_day or facts if _flat(str(f.get("text") or "")) == _flat(wrong)]
    if same:
        return (same[0], True) if len(same) == 1 else (None, False)
    said = _words(wrong) - SMALL
    if not said:
        return None, False
    scored = []
    for i, f in enumerate(on_day or facts):
        has = _words(str(f.get("text") or ""))
        if _digits(said) <= _digits(has):
            scored.append((len(said & has) / len(said), i))
    scored.sort(reverse=True)
    if not scored or scored[0][0] < FOUND or (len(scored) > 1 and scored[0][0] - scored[1][0] < CLEAR):
        return None, False
    return (on_day or facts)[scored[0][1]], False


async def _elsewhere(args: CorrectArgs, ctx: ToolContext) -> str:
    """The one other note memory opened for the message that has the fact `wrong` means, or "": the model read the
    line in one note's excerpt and named the note it mentions (dinner with [[mei]], in the ramen place's note)."""
    found = []
    for name in ctx.heard.opened:
        if name == args.note:
            continue
        try:
            note = await ctx.bus.request("rpc.memory.note", {"name": name}, timeout=5.0)
        except Exception:
            continue
        if note.get("ok", True) and _meant(args.wrong, list(note.get("facts") or []), args.day)[0] is not None:
            found.append(name)
    return found[0] if len(found) == 1 else ""


async def _alike(args: CorrectArgs, fact: dict[str, Any], facts: list[dict[str, Any]], ctx: ToolContext) -> list[str]:
    """The other facts Hansen's words fit as well as the one the planner chose, as `note: day text`: "the dinner
    was 600", with two dinners in what memory opened. What Hansen said of the fact is the words his message shares
    with it (numbers aside: the new one is not in memory); a fact that has them all is as much the one he means.
    None when the message shares no word with the fact (an answer to a question, "the second one")."""
    said = _words(f"{ctx.heard.said} {ctx.heard.said_before}") - SMALL
    keys = (said - _digits(said)) & _words(str(fact.get("text") or ""))
    if not keys:
        return []
    found = [
        f"{args.note}: {f.get('day')} {f.get('text')}"
        for f in facts
        if f is not fact and keys <= _words(str(f.get("text") or ""))
    ]
    for name in ctx.heard.opened:
        if name == args.note:
            continue
        try:
            note = await ctx.bus.request("rpc.memory.note", {"name": name}, timeout=5.0)
        except Exception:
            continue
        if note.get("ok", True):
            found += [
                f"{name}: {f.get('day')} {f.get('text')}"
                for f in note.get("facts") or []
                if keys <= _words(str(f.get("text") or ""))
            ]
    return found[:LISTED]


def _lines(facts: list[dict[str, Any]]) -> list[str]:
    return [f"{f.get('day')} {f.get('text')}" for f in facts[:LISTED]]


async def correct(args: CorrectArgs, ctx: ToolContext) -> dict[str, Any]:
    """Find the fact Hansen says is wrong in the note as it is now, then fix or remove it the way the Memory page
    does. A fact is rewritten only from its own words: said roughly, the call is answered with the fact as it reads
    and made again, so the parts that were right are not lost.
    A message that says nothing is wrong (nor did the turns just before it) is news, and is sent to `remember`."""
    # only a rewrite of the words: a fact moved to another day ("that lunch was on Tuesday") or taken out is not news
    if args.right and ctx.heard.said and not SAYS_WRONG.search(f"{ctx.heard.said}\n{ctx.heard.said_before}"):
        return {"ok": False, "error": NEWS}
    if why := await unclear(args.note, ctx):
        return {"ok": False, "error": why.replace("not saved", "not changed").replace("remember it", "correct it")}
    note = await ctx.bus.request("rpc.memory.note", {"name": args.note}, timeout=5.0)
    if not note.get("ok", True):
        return note
    facts = list(note.get("facts") or [])
    fact, exact = _meant(args.wrong, facts, args.day)
    if fact is None:
        if there := await _elsewhere(args, ctx):
            return {
                "ok": False,
                "error": f"nothing changed: that fact is in the note {there}, not {args.note}. Call again with note {there}.",
            }
        return {
            "ok": False,
            "error": (
                f"nothing changed: no one fact of {args.note} says that. Its facts are under `facts`: call again with "
                "`wrong` copied from the one Hansen means, or `ask` when it could be two. If memory does not have it at "
                "all, there is nothing to correct: `remember` the right fact."
            ),
            "facts": _lines(facts),
        }
    # a removal too: the fact nearest to a rough wording may not be the one Hansen means (a day moved loses nothing)
    if not exact and (args.right or args.remove):
        how = "`remove: true`" if args.remove else "`right` as that whole line with only what Hansen corrected changed"
        return {
            "ok": False,
            "error": (
                "nothing changed yet: the nearest fact reads as under `fact`. If it is the one Hansen means, call "
                f"again with `wrong` copied from it and {how}. If it is not, memory does not have what Hansen said: "
                "tell Hansen so and change nothing."
            ),
            "fact": f"{fact.get('day')} {fact.get('text')}",
        }
    if alike := await _alike(args, fact, facts, ctx):  # never a guess between two: the wrong one would be rewritten
        return {
            "ok": False,
            "error": (
                "nothing changed: what Hansen said fits more than one fact in memory, and Hansen did not say which. "
                "Call `ask` with the facts under `could_be` as the choices, and change the one Hansen picks."
            ),
            "could_be": [f"{args.note}: {fact.get('day')} {fact.get('text')}", *alike],
        }
    if not args.remove:  # what the call changes: a `right` that says the same, or the day it is already under, is not
        same_text = not args.right or " ".join(args.right.split()) == " ".join(str(fact["text"]).split())
        same_day = args.new_day is None or args.new_day.isoformat() == str(fact["day"])
        if same_text and same_day:
            return {
                "ok": False,
                "error": "nothing changed: `right` says what the fact already says. Change the part Hansen corrected, "
                "or give `new_day` when it is the day that is wrong.",
                "fact": f"{fact.get('day')} {fact.get('text')}",
            }
        args = args.model_copy(
            update={"right": None if same_text else args.right, "new_day": None if same_day else args.new_day}
        )
    payload = FixPayload(
        name=args.note, day=fact["day"], text=str(fact["text"]), new_text=args.right, new_day=args.new_day
    )
    subject = "rpc.memory.forget" if args.remove else "rpc.memory.fix"
    result = await ctx.bus.request(subject, payload.model_dump(mode="json", exclude_none=True), timeout=5.0)
    if not result.get("ok", True):
        return result
    done = {"ok": True, "note": args.note, "path": result.get("path"), "was": f"{fact.get('day')} {fact.get('text')}"}
    if args.remove:
        return {**done, "removed": True}
    now, day = args.right or str(fact["text"]), args.new_day or date.fromisoformat(str(fact["day"]))
    ctx.saved.append(Saved(note=args.note, fact=now, day=day, result=result))  # a `remember` of it now is a repeat
    return {**done, "now": f"{day} {now}"}


CORRECT = Tool(
    name="correct",
    description=(
        "Put memory right, only when Hansen says memory has something wrong (no, not December: January; that is "
        "wrong; it was Tuesday; that never happened) or asks to forget, remove or delete a fact. `note` is the note "
        "that has it, `wrong` the fact as it reads there, `right` the whole fact as it should read, or `remove: true` "
        "to take it out. It changes the line in place: do not also `remember` the right version. Never for news: "
        "when something happened or changed since (moved last week, switched days, now closed on Mondays), the old "
        "line was true when it was written and stays; `remember` the new fact."
    ),
    args=CorrectArgs,
    handler=correct,
)
