"""`offer_page`: a view no block can draw, as a page written for it once, shown under the reply and offered to keep.

The planner says which request has the data and what the page should show (`brief`); code checks the request as
`offer_view` does (it only reads, it takes those arguments), asks the module, and has the coder model write one
self-contained HTML document for data of that shape. The document is kept with the view (its `html`); the data is
never kept: each time the view is shown the module is asked again and the page is handed what it answers.

The page is run by the web app in a locked frame: its scripts run, but it has no network, no way to the app around
it or to Hansen's session (frontend/src/lib/page.ts). So a page that is wrong draws nonsense in its own box and
nothing more. What the writer is told below is what makes a page work there, not what keeps it safe. One thing the
browser does not close for every page is a peer connection (WebRTC); the frame takes it away, and a document that
names it, or a frame of its own to get a fresh one from, is refused here (NOT_IN_A_PAGE): no page needs either,
and the writer has read the module's data, which is not ours.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any

from pydantic import BaseModel, Field, field_validator

from mycelium_sdk import ChatMessage, CompletionReply, CompletionRequest, NoAnswer, Refused, Role, ask
from mycelium_sdk.blocks import MAX_HTML, BlockError, Kind, carried, summary
from mycelium_sdk.pages import CHECK, CHECK_TIMEOUT_S, PageCheck, PageChecked
from mycelium_sdk.views import Range, View, draw, resolve_args

from ..blocks import MAX_BLOCKS
from ..views import SavedView, ViewOffer
from .base import Tool, ToolContext
from .view import asker, fits, new_view

log = logging.getLogger("mycelium.main.page")

MENDS = 1  # times a page that does not run goes back to its writer
WRITER_SLOT = "coder"  # the model that writes code: the planner's is chosen for calling tools
WRITER_TIMEOUT_S = 75.0
WRITER_TOKENS = 8000
NOT_IN_A_PAGE = re.compile(
    r"RTCPeerConnection|RTCDataChannel|<\s*i?frame\b|<\s*(object|embed)\b|createElement\(\s*[\"'`]i?frame", re.I
)
MAX_PAGES = 12  # kept at once: the web app is sent them all in one reply, each with its document
SAMPLE = 6000  # characters of the data the writer sees: its shape, not all of it
FENCE = re.compile(r"```[a-zA-Z]*[ \t]*\n(.*?)\n?```", re.S)  # wherever it is in the reply

WRITER = """You write one small web page that shows a person their own data. Reply with the HTML document only: no
explanation, no code fence.

How the page runs:
- It is one self-contained document: its CSS in a <style> element and its JavaScript in a <script> element, inline.
- It has no network. Nothing from outside loads: no CDN, no library, no web font, no image by URL, no fetch. Draw
  with HTML, CSS, inline SVG or a <canvas>, in plain JavaScript.
- The data is already there when your script runs, as the global `DATA`: exactly the JSON shown below, but with
  today's values. Read everything from `DATA`; never write a value from the sample into the page. The amounts, the
  names and how many rows there are will differ each time, so build the page from `DATA` in a loop.
- The data is often empty or nearly so: a week that began today, a month with nothing logged yet. Draw the whole
  page anyway, with its totals at 0 and its bars, cells and figures at their empty state, and say in one short
  line what is missing ("No sets logged yet"). Never replace the page with a bare "Nothing yet": the person must
  see what it will show. What the page always has is what is the page's own and not data: the days of a week, the
  hours of a day, groups your own script sorts rows into. A name that comes from `DATA` (a category, a person) is
  never written into the page to keep its row: with no rows there are none, and the line says so.
- The same page is shown over other spans of time than the sample's: a week, a month, a year, everything. Do not
  build it for one length (seven cells, thirty-one), and do not write the span into the page ("this week"): the
  title above the frame says which it is.
- These CSS variables are set for you and follow the app's light or dark theme; use them, and no colours of your
  own for text and grounds: --bg (the page), --raised (a card on it), --line (borders), --ink (text), --ink2
  (quieter text), --ink3 (labels), --accent (the one emphasis colour), --good, --warn, --bad, and --series-1 to
  --series-6 for data that needs several colours. The font is set on <body>; keep it.
- It sits in a frame about 480px wide that can be wider, as tall as its content: lay it out to fit any width from
  320px up, with no fixed pixel widths and no horizontal scrolling. No page title or heading at the top: the app
  shows the title above the frame.
- Format numbers with toLocaleString. Keep it calm and legible: generous spacing, 13-14px text, no shadows, no
  gradients, no animation that loops. Give nothing a height from the frame (no vh units, no height: 100%): the
  frame takes the height of the page, so a page sized by the frame never settles."""


class OfferPageArgs(BaseModel):
    name: str = Field(
        min_length=2, max_length=40, description="what Hansen will call it when he asks again: spending calendar"
    )
    module: str = Field(min_length=1, max_length=60, description="the module whose data it is, as listed under Modules")
    request: str = Field(
        min_length=1,
        max_length=40,
        description="that module's request that has the data (one that only reads): history",
    )
    args: dict[str, Any] = Field(
        default_factory=dict,
        description=(
            "what to send the request. A date is a $ word, so the page moves with the day: $today, $yesterday, "
            "$week_start, $month_start, $year_start, $7_days_ago; or $range_start and $range_end for a period "
            "Hansen can switch later (then `range` is the one shown first). Never a day written out"
        ),
    )
    range: Range | None = Field(
        default=None,
        description="with $range_start / $range_end in args: the period shown first (week, month, year, all)",
    )
    path: str = Field(
        default="",
        max_length=120,
        description="where the data is in the request's reply, as dotted keys; empty for the whole reply (usually best)",
    )
    title: str = Field(default="", max_length=80, description="a short title; the name when empty")
    brief: str = Field(
        min_length=10,
        max_length=800,
        description=(
            "what the page should show and how it should look, in Hansen's own terms: a calendar of the month with "
            "each day shaded by what was spent, the three biggest days called out"
        ),
    )

    @field_validator("module", mode="before")
    @classmethod
    def _the_name_alone(cls, v: Any) -> Any:
        return v.strip().lower().removeprefix("rpc.mod.").partition(".")[0] if isinstance(v, str) else v

    @field_validator("request", mode="before")
    @classmethod
    def _the_action_alone(cls, v: Any) -> Any:
        return v.strip().removeprefix("rpc.mod.").rpartition(".")[2] if isinstance(v, str) else v

    def view(self, html: str = "") -> View:
        return View(
            kind=Kind.DETAILS,  # plays no part once the view has its document
            path=self.path,
            title=self.title.strip() or self.name.strip(),
            request=self.request,
            args=self.args,
            html=html,
            **({"range": self.range} if self.range is not None else {}),
        )


def document(text: str) -> str:
    """The HTML in a writer's reply: the fence taken off when it put one on, the words before the document dropped.
    "" when there is no document in it."""
    if m := FENCE.search(text):
        text = m.group(1)
    start, end = text.find("<"), text.rfind(">")  # from its first tag to its last: the words around it are not it
    return text[start : end + 1].strip() if 0 <= start < end and "</" in text else ""


async def written(view: View, module: str, brief: str, ctx: ToolContext, was: str = "") -> tuple[View, Any] | str:
    """`view` with a page written for it, and the block that shows it now; or why there is none, in words for the
    planner. `was`: the page it has already, when Hansen asked to change it: the writer starts from that."""
    turn = ctx.turn
    shown = view.over()
    today = turn.formatter.today
    if shown.ranged and today is None:
        return "a view over a range needs today's date, and Main has none"
    ask_module = asker(module, ctx)
    source = f"{module}.{view.request}"
    try:
        reply = await ask_module(view.request, resolve_args(shown.args, today, shown.range) if today else shown.args)
    except BlockError as e:
        return str(e)
    data = {k: v for k, v in reply.items() if k != "ok"}
    for part in [p for p in view.path.split(".") if p]:
        if not isinstance(data, dict) or part not in data:
            return f"no {part!r} in the reply of {source}; its fields: {', '.join(data) if isinstance(data, dict) else 'none'}"
        data = data[part]
    if not data:
        return f"{source} has nothing there yet, so there is no shape to write a page for"
    sample = json.dumps(data, ensure_ascii=False, default=str, indent=1)
    cut = "\n… (cut here: the rest has the same shape)" if len(sample) > SAMPLE else ""
    about = (
        f"Its title, shown by the app above it: {shown.title}\n\n"
        f"`DATA` as it is now (from {source}):\n{sample[:SAMPLE]}{cut}"
    )
    asked = (
        f"Change this page: {brief.strip()}\n\nChange only that, and keep the rest of the page as it is. Reply "
        f"with the whole document again.\n\nThe page as it is now:\n{was}\n\n"
        if was
        else f"The page: {brief.strip()}\n\n"
    )

    async def again(_action: str, _payload: dict[str, Any]) -> dict[str, Any]:
        return reply  # what the module just answered: the page on screen is of the data the writer saw

    async def shown_as(html: str) -> tuple[View, Any] | str:
        page = view.model_copy(update={"html": html})
        try:
            return page, await draw(page.over(), module, again, turn.formatter)
        except BlockError as e:
            return f"that page cannot be shown: {e}"

    html = await _write(asked + about, ctx)
    if isinstance(html, Refusal):
        return html.why
    good: tuple[View, Any] | None = None  # the last page that runs with today's data, whatever else is wrong
    for mend in range(MENDS + 1):
        drawn = await shown_as(html)
        if isinstance(drawn, str):
            return good or drawn
        seen = await looked_at(html, drawn[1].data, ctx)
        if seen is None or seen.sound:  # it runs; or nobody looked, and it goes out unseen as it always did
            return drawn
        if not seen.problems:
            good = drawn  # it works today and would not on an empty day: worth one mend, never worth losing
        if mend == MENDS:
            break
        wrong = "\n".join(f"- {p}" for p in [*seen.problems, *seen.later])
        html = await _write(
            f"This page was run and it does not work:\n{wrong}\n\nMend that, and keep the rest of the page as it "
            f"is. Reply with the whole document again.\n\nWhat was asked for: {brief.strip()}\n\n"
            f"The page as it is now:\n{html}\n\n" + about,
            ctx,
        )
        if isinstance(html, Refusal):
            return good or html.why
    if good is not None:
        log.info("a page goes out that will not run on an empty day: %s", seen.later[:1])
        return good
    return (
        f"the page that was written does not work when it is run ({seen.problems[0]}), and writing it again "
        "did not mend it: tell Hansen it did not work, and offer something simpler"
    )


class Refusal(BaseModel):
    """Why there is no page, in words for the planner."""

    why: str


async def _write(content: str, ctx: ToolContext) -> str | Refusal:
    """One page from the writer, as a document that may be shown; or why not."""
    request = CompletionRequest(
        slot=WRITER_SLOT,
        system=WRITER,
        messages=[ChatMessage(role=Role.USER, content=content)],
        max_tokens=WRITER_TOKENS,
        cause=ctx.cause,
        timeout=WRITER_TIMEOUT_S,
    )
    try:
        written = await ask(ctx.bus, "rpc.llm.complete", request, CompletionReply, WRITER_TIMEOUT_S + 5.0)
    except (NoAnswer, Refused) as e:
        return Refusal(why=f"the model that writes pages did not answer ({e}): tell Hansen, do not retry now")
    if written.stop_reason == "max_tokens":
        return Refusal(
            why="the page was cut off before it was finished: ask for something simpler, or say it did not work"
        )
    html = document(written.text)
    if not html:
        return Refusal(why="the model that writes pages answered without a page: tell Hansen it did not work")
    if found := NOT_IN_A_PAGE.search(html):
        return Refusal(
            why=f"the page that was written uses something a page may not ({found.group(0)!r}): tell Hansen it "
            "did not work"
        )
    if carried(html) > MAX_HTML:
        return Refusal(why=f"the page came out too long ({carried(html):,} of {MAX_HTML:,}): ask for something simpler")
    return html


async def looked_at(html: str, data: Any, ctx: ToolContext) -> PageChecked | None:
    """What a page does when it is run (services/pages). None when nobody looked: the check is a help, and a stack
    without the service writes pages as it always did. A service that is there and does not answer in time is not
    that: the page it was running is taken to be what kept it."""
    try:
        return await ask(ctx.bus, CHECK, PageCheck(html=html, data=data), PageChecked, CHECK_TIMEOUT_S)
    except NoAnswer as e:
        if "no responders" in str(e.__cause__):
            log.info("a page went out unseen: nobody serves %s", CHECK)
            return None
        return PageChecked(problems=["the page could not be run to its end in time: a loop that never ends"])
    except Refused as e:
        log.warning("a page went out unseen: %s", e)
        return None


async def offer_page(args: OfferPageArgs, ctx: ToolContext) -> dict[str, Any]:
    turn = ctx.turn
    vid, error = new_view(args.name, args.module, args.args, ctx)
    if error:
        return {"ok": False, "error": error}
    if sum(1 for views in turn.views.values() for v in views.values() if v.html) >= MAX_PAGES:
        return {
            "ok": False,
            "error": f"{MAX_PAGES} pages are kept already, which is all there is room for: Hansen can delete one on the Views page",
        }
    if len(turn.blocks) >= MAX_BLOCKS:
        return {"ok": False, "error": f"{MAX_BLOCKS} blocks are shown already: that is enough for one reply"}
    try:
        view = args.view()
    except ValueError as e:
        return {"ok": False, "error": str(e)}
    if why := fits(vid, view, args.module, ctx):
        return {"ok": False, "error": why}
    made = await written(view, args.module, args.brief, ctx)
    if isinstance(made, str):
        return {"ok": False, "error": made}
    view, block = made
    turn.blocks.append(block.model_copy(update={"module": args.module}))
    turn.offer = ViewOffer(options=[SavedView(id=vid, name=args.name.strip(), module=args.module, view=view)])
    return {
        "ok": True,
        "offered": args.name.strip(),
        "shown": summary(block),
        "note": (
            "the page is on screen with a card asking Hansen whether to keep it: say in a line what it shows. You "
            "have not seen the page itself, so do not describe how it looks; it is not saved yet, so do not say it is"
        ),
    }


OFFER_PAGE = Tool(
    name="offer_page",
    description=(
        "For a view of a module's data that no table, chart, stats, details or meter can draw (a calendar or heat "
        "map of days, cards laid out a certain way, a timeline, a custom dashboard of one request's data, anything "
        "Hansen describes by its layout): have a page written for it. You say which request has the data and what "
        "the page should show; Main has it written, shows it under your reply and asks whether to keep it, which "
        "ends your turn. It takes up to a minute and costs a model call, so use it only when `show` and "
        "`offer_view` cannot draw what he asked for: a pie, bars, a line, a comparison of two periods and a table "
        "are theirs."
    ),
    args=OfferPageArgs,
    handler=offer_page,
)
