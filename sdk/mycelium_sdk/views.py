"""A module's views: how its data is seen, on its page in the web app and when Main shows it by name.

A manifest may declare them, each a request that only reads, the arguments it takes, and the block it makes
(blocks.py):

    views:
      week:
        title: This week
        request: summary
        args: {from: $week_start}
        show: stats
      by_category: {title: By category, request: summary, args: {from: $range_start, to: $range_end}, path: by_category, show: chart}
      entries:
        title: Entries
        request: history
        path: expenses
        show: table
        fields: [day, description, {key: amount, format: money}]

An argument that is a `$` word is a date, worked out when the view is shown: $today, $yesterday, $week_start (the
Monday), $month_start, $year_start, $7_days_ago. Two words are not fixed: $range_start and $range_end are the
ends of the range the page is showing (this week, this month, this year, or all of it), which Hansen changes on the
page; the view says which it shows first (`range: week`, a month when it says nothing). For "all" both are left
out of the request, so the arguments that take them must be optional. A view over a range may `compare: true`: it
asks its request twice, for the range and for the one before it (last week, last month, last year), and shows the
two side by side with how far each name moved (blocks.compared); for all time there is no before, so it shows as it
would without. A module that declares none is shown from the replies of its
requests that need no argument and only read (`readable`, then blocks.auto). A view is never a request that writes
(add, delete, ...): a page that opens must not change anything.
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Awaitable, Callable, Mapping
from datetime import date, timedelta
from enum import StrEnum
from typing import TYPE_CHECKING, Any

from pydantic import Field, field_validator

from .blocks import (
    MAX_HTML,
    Block,
    BlockError,
    BlockSpec,
    ChartType,
    Formatter,
    Kind,
    build,
    carried,
    compared,
    page,
)

if TYPE_CHECKING:
    from .manifest import Manifest, RequestSpec

VIEW_ID = re.compile(r"^[a-z][a-z0-9_]{0,40}\Z")
DATE_WORD = re.compile(
    r"^\$(today|yesterday|week_start|month_start|year_start|range_start|range_end|(\d{1,3})_days_ago)\Z"
)
RANGE_WORDS = ("$range_start", "$range_end")


class Range(StrEnum):
    """What a view with $range_start / $range_end shows: up to today, from the Monday, the 1st, January 1st, or
    with no ends at all."""

    WEEK = "week"
    MONTH = "month"
    YEAR = "year"
    ALL = "all"

    @property
    def words(self) -> str:
        return "all time" if self is Range.ALL else f"this {self.value}"

    @property
    def before(self) -> str:
        """The range before this one, in words: last week. All time has none."""
        return "" if self is Range.ALL else f"last {self.value}"


WRITE_VERBS = {
    "add", "log", "record", "save", "store", "set", "update", "put", "track", "delete", "remove", "clear", "reset",
    "drop", "create", "insert", "edit", "undo", "import", "send", "start", "stop", "run", "trigger", "write", "mark",
    "complete", "finish", "cancel", "move", "rename", "archive", "restore", "toggle", "increment", "decrement",
    "append", "upsert", "patch", "post", "submit", "upload", "sync", "purge", "wipe", "replace",
}  # fmt: skip


def is_write(action: str, spec: RequestSpec | None = None) -> bool:
    """A request that changes something: as its description declares (`writes`), or else as its name says (`add`,
    `log_water`, `delete-entry`)."""
    if spec is not None and spec.writes is not None:
        return spec.writes
    return re.split(r"[-_]", action)[0] in WRITE_VERBS


class View(BlockSpec):
    """One way to see a module's data: a request that only reads, its arguments, and the block it makes."""

    request: str = Field(min_length=1, max_length=40, description="the module's request that has the data")
    args: dict[str, Any] = Field(
        default_factory=dict, description="what to send it; a $ word is a date: $today, $week_start, $7_days_ago"
    )

    range: Range = Field(
        default=Range.MONTH, description="with $range_start in args: the range shown first (week, month, year, all)"
    )

    compare: bool = Field(
        default=False,
        description=(
            "a bar chart over a range, beside the range before it: this month's amounts by name next to last "
            "month's, each with how far it moved"
        ),
    )

    html: str = Field(
        default="",
        description=(
            "only on a view Hansen kept: a document written for what no block can draw. The view is then that "
            "page, handed the request's reply (blocks.page), and `kind` plays no part"
        ),
    )

    @property
    def ranged(self) -> bool:
        """It shows the range the page is on: one of its arguments is $range_start or $range_end."""
        return any(v in RANGE_WORDS for v in self.args.values())

    @property
    def compares(self) -> bool:
        """It shows two ranges side by side: it compares, and its range has one before it (all time has none)."""
        return self.compare and self.ranged and self.range is not Range.ALL

    def over(self, chosen: Range | None = None) -> View:
        """The view as shown for a range (its own when none is chosen): its title says which. A view without a
        range is itself."""
        if not self.ranged:
            return self
        over = chosen or self.range
        words = f"{over.words} vs {over.before}" if self.compare and over.before else over.words
        title = f"{self.title} · {words}" if self.title else words.capitalize()
        return self.model_copy(update={"range": over, "title": title})

    @field_validator("args")
    @classmethod
    def _date_words(cls, v: dict[str, Any]) -> dict[str, Any]:
        for name, value in v.items():
            if isinstance(value, str) and value.startswith("$") and not DATE_WORD.match(value):
                raise ValueError(
                    f"{name}: {value!r} is not a date word; one of $today, $yesterday, $week_start, $month_start, "
                    "$year_start, $<n>_days_ago, $range_start, $range_end"
                )
        return v


def resolve_args(
    args: dict[str, Any], today: date, over: Range = Range.MONTH, previous: bool = False
) -> dict[str, Any]:
    """The view's arguments for today: each $ word as an ISO date. $range_start and $range_end are the ends of
    `over` (the end is today); for all of it they are left out. `previous`: the ends of the range before it
    instead, the whole of it (last month from its 1st to its last day)."""
    out = {}
    for name, value in args.items():
        m = DATE_WORD.match(value) if isinstance(value, str) else None
        if m is None:
            out[name] = value
        elif value in RANGE_WORDS:
            if over is Range.ALL:
                continue
            start = _day(f"{over.value}_start", None, today)
            if previous:
                end = start - timedelta(days=1)  # the day before this range began
                start = _day(f"{over.value}_start", None, end)
            else:
                end = today
            out[name] = (end if value == "$range_end" else start).isoformat()
        else:
            out[name] = _day(m.group(1), m.group(2), today).isoformat()
    return out


def _day(word: str, days: str | None, today: date) -> date:
    match word:
        case "today":
            return today
        case "yesterday":
            return today - timedelta(days=1)
        case "week_start":
            return today - timedelta(days=today.weekday())
        case "month_start":
            return today.replace(day=1)
        case "year_start":
            return today.replace(month=1, day=1)
        case _:
            return today - timedelta(days=int(days or 0))


def problem(manifest: Manifest, view_id: str, view: View) -> str | None:
    """Why this view cannot be shown, or None: a request the module does not have, one that writes, an argument
    it does not take, one it needs and is not given, a path its reply does not have."""
    if view.html:  # a document that runs in Hansen's browser is only ever one he asked for and chose to keep
        return f"view {view_id!r}: a manifest's view is a block (`show`), never a page of its own"
    return check(view_id, view, manifest.requests, manifest.request_specs)


def check(view_id: str, view: View, requests: list[str], specs: Mapping[str, RequestSpec]) -> str | None:
    """`problem`, of a module's requests and what describes them: a view Hansen keeps (Main's, not in any manifest)
    is held to the same."""
    if not VIEW_ID.match(view_id):
        return f"view {view_id!r}: name it in lowercase letters, digits and _"
    if view.request not in requests:
        return f"view {view_id!r}: no request {view.request!r}; its requests: {', '.join(requests) or 'none'}"
    # by its value, not by whether it was set: a manifest that went through the supervisor carries every field
    if view.range is not Range.MONTH and not view.ranged:
        return (
            f"view {view_id!r}: `range: {view.range.value}` does nothing without $range_start or $range_end in "
            "`args`: use them, or drop `range`"
        )
    if carried(view.html) > MAX_HTML:
        return f"view {view_id!r}: its page is too long ({carried(view.html):,} of {MAX_HTML:,})"
    if view.html and view.compare:
        return f"view {view_id!r}: a page is handed one reply; `compare` is for a bar chart"
    if view.compare and not view.ranged:
        return (
            f"view {view_id!r}: `compare` sets a range beside the one before it, so it needs $range_start and "
            "$range_end in `args`"
        )
    if view.compare and (view.kind != Kind.CHART or view.chart != ChartType.BAR):
        return f"view {view_id!r}: `compare` is a bar chart (`show: chart`, `chart: bar`)"
    spec = specs.get(view.request)
    if is_write(view.request, spec):
        return f"view {view_id!r}: {view.request!r} changes data; a view only reads (a page that opens changes nothing)"
    if spec is None:
        return None
    if unknown := sorted(set(view.args) - set(spec.params)):
        return f"view {view_id!r}: {view.request} takes no {', '.join(unknown)}; it takes {', '.join(spec.params) or 'nothing'}"
    fixed = [p for p, v in view.args.items() if v in RANGE_WORDS and not spec.params[p].startswith("optional")]
    if fixed:
        return (
            f"view {view_id!r}: {', '.join(fixed)} takes $range_start / $range_end, which are left out for all time: "
            f"make it optional in {view.request}'s params"
        )
    needed = [p for p, t in spec.params.items() if not t.startswith("optional") and p not in view.args]
    if needed:
        return f"view {view_id!r}: {view.request} needs {', '.join(needed)} in `args`"
    root = view.path.split(".")[0]
    if root and spec.returns and root not in spec.returns:
        return f"view {view_id!r}: {view.request} returns no {root!r}; it returns {', '.join(spec.returns)}"
    return None


def problems(manifest: Manifest) -> list[str]:
    """Every declared view that cannot be shown, and why: the builder's check."""
    return [p for vid, v in manifest.views.items() if (p := problem(manifest, vid, v))]


def views_of(manifest: Manifest) -> dict[str, View]:
    """The views a module declares that can be shown, in its order (one that cannot is left out: `problems`)."""
    return {vid: v for vid, v in manifest.views.items() if problem(manifest, vid, v) is None}


def readable(manifest: Manifest) -> list[str]:
    """The requests a page may call on its own: described, needing no argument, and not writing. What a module
    without views shows (blocks.auto, from each one's reply)."""
    out = []
    for action in manifest.requests:
        spec = manifest.request_specs.get(action)
        if spec is None or action == "health" or is_write(action, spec):
            continue
        if all(t.startswith("optional") for t in spec.params.values()):
            out.append(action)
    return out


Ask = Callable[[str, dict[str, Any]], Awaitable[Mapping[str, Any]]]


async def draw(view: View, module: str, ask: Ask, fmt: Formatter) -> Block:
    """The view's block from what its module answers now: `ask(request, args)` is the module's reply (it raises
    BlockError when there is none). `view` is as shown (`over`). A view that compares asks twice, for its range and
    for the one before. BlockError when it cannot be shown."""
    source = f"{module}.{view.request}"
    if view.ranged and fmt.today is None:
        raise BlockError("a view over a range needs today's date, and there is none")
    args = resolve_args(view.args, fmt.today, view.range) if fmt.today else view.args
    if view.html:
        return page(view.html, await ask(view.request, args), view.path, view.title, source)
    if not view.compares or fmt.today is None:
        return build(view, await ask(view.request, args), fmt, source)
    earlier = resolve_args(view.args, fmt.today, view.range, previous=True)
    now, before = await asyncio.gather(ask(view.request, args), ask(view.request, earlier))
    labels = (view.range.words.capitalize(), view.range.before.capitalize())
    return compared(view, now, before, fmt, labels, source)
