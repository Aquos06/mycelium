"""`offer_view`: a new way of seeing a module's data, drawn under the reply and offered to keep.

The planner writes the recipe (the module's request, its arguments, the block: mycelium_sdk.views.View); code
checks it as a manifest's view is checked (a request that only reads, arguments it takes), asks the module and
draws it, so what Hansen is asked to keep is what he sees. `also` draws the same data in one or two more looks,
for him to pick. Nothing is kept here: a valid offer ends the turn with a card (Save it / Not now, or a button per
look), and only a tap keeps one, in code, without the model (service.py `_keep_view`, ../views.py).

A date in the arguments must be a $ word ($month_start), never a day written out: a kept view is opened again next
week, and a day written out would show the same days for ever.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field, field_validator

from mycelium_sdk.blocks import ISO_DATE, BlockError, ChartType, FieldArg, Kind, summary
from mycelium_sdk.views import Range, View, check, draw

from ..blocks import MAX_BLOCKS
from ..views import SavedView, ViewOffer, view_id
from .base import Tool, ToolContext

MAX_ALSO = 2  # more looks of the same data beside the one asked for


class OfferViewArgs(BaseModel):
    name: str = Field(
        min_length=2, max_length=40, description="what Hansen will call it when he asks again: spending pie"
    )
    module: str = Field(min_length=1, max_length=60, description="the module whose data it is, as listed under Modules")
    request: str = Field(
        min_length=1,
        max_length=40,
        description="that module's request that has the data (one that only reads): summary",
    )
    args: dict[str, Any] = Field(
        default_factory=dict,
        description=(
            "what to send the request. A date is a $ word, so the view moves with the day: $today, $yesterday, "
            "$week_start, $month_start, $year_start, $7_days_ago; or $range_start and $range_end for a period "
            "Hansen can switch later (then `range` is the one shown first). Never a day written out"
        ),
    )
    range: Range | None = Field(
        default=None,
        description="with $range_start / $range_end in args: the period shown first (week, month, year, all)",
    )
    compare: bool = Field(
        default=False,
        description=(
            "this period beside the one before it (this month vs last month), each name with how far it moved: "
            "needs $range_start and $range_end in args, kind chart, chart bar"
        ),
    )
    kind: Kind = Field(
        default=Kind.CHART,
        description=(
            "table (a list of entries) · chart (numbers by a name or over time) · stats (a few headline numbers) · "
            "details (one record) · meter (one number against a goal)"
        ),
    )
    path: str = Field(
        default="",
        max_length=120,
        description="where the data is in the request's reply, as dotted keys: by_category; empty for the whole reply",
    )
    title: str = Field(default="", max_length=80, description="a short title; the name when empty")
    fields: list[FieldArg] = Field(
        default_factory=list,
        max_length=8,
        description=(
            "table: its columns, in order · chart: the name or date field first, then 1 to 4 number fields · "
            "stats, details: the values to show · meter: the value, then the goal's field if the data has one. "
            "Empty: the data's own fields"
        ),
    )
    chart: ChartType = Field(
        default=ChartType.BAR,
        description=(
            "chart only: bar for amounts by name · line or area for over time · share or pie for how one total "
            "splits into its parts · stacked for two to four numbers per name in one bar"
        ),
    )
    goal: float | None = Field(default=None, description="meter only: the goal when the data has none")
    also: list[ChartType] = Field(
        default_factory=list,
        max_length=MAX_ALSO,
        description=(
            "chart only, when Hansen has not said which look he wants or asks to choose: one or two other chart "
            "types of the same data, drawn beside it for him to pick (pie with also [bar])"
        ),
    )

    @field_validator("module", mode="before")
    @classmethod
    def _the_name_alone(cls, v: Any) -> Any:
        return v.strip().lower().removeprefix("rpc.mod.").partition(".")[0] if isinstance(v, str) else v

    @field_validator("request", mode="before")
    @classmethod
    def _the_action_alone(cls, v: Any) -> Any:
        """`summary`, also when it came as `expenses.summary`."""
        return v.strip().removeprefix("rpc.mod.").rpartition(".")[2] if isinstance(v, str) else v

    def view(self) -> View:
        return View(
            kind=self.kind,
            path=self.path,
            title=self.title.strip() or self.name.strip(),
            fields=self.fields,
            chart=self.chart,
            goal=self.goal,
            request=self.request,
            args=self.args,
            compare=self.compare,
            **({"range": self.range} if self.range is not None else {}),
        )


def new_view(name: str, module: str, sent: dict[str, Any], ctx: ToolContext) -> tuple[str, str]:
    """The id a new view of `module` called `name` would have, or why there can be none now: a view is offered
    already, the module is not running, the name is taken or names nothing, a day is written out in what it sends."""
    turn = ctx.turn
    if turn.offer is not None:
        return "", "one view is offered already in this reply: its card comes first"
    if ctx.modules is None:
        return "", "the supervisor did not say which modules are running: tell Hansen, try later"
    if module not in ctx.modules:
        return "", f"no module {module!r} is running (running: {', '.join(sorted(ctx.modules)) or 'none'})"
    vid = view_id(name)
    if not vid:
        return "", f"{name!r} has no letters to name a view by: give it a name in words"
    if vid in (turn.views.get(module) or {}):
        return "", (
            f"{module} has a view {vid} already: `show` it by name ({module}.{vid}), or give this one another name"
        )
    if why := days_written_out(sent):
        return "", why
    return vid, ""


def days_written_out(sent: dict[str, Any]) -> str:
    """Why these arguments cannot be kept, or "": a kept view is opened again next week, and a day written out
    would show the same days for ever."""
    if fixed := [f"{k}: {v}" for k, v in sent.items() if isinstance(v, str) and ISO_DATE.match(v.strip())]:
        return (
            f"a day written out ({', '.join(fixed)}) would show the same days for ever: use a $ word "
            "($today, $week_start, $month_start, $year_start, $7_days_ago, or $range_start / $range_end)"
        )
    return ""


def fits(vid: str, view: View, module: str, ctx: ToolContext) -> str | None:
    """Why the module cannot show this view, or None: views.check against its requests as the supervisor lists them."""
    actions = (ctx.modules or {}).get(module) or []
    specs = {a: s for a in actions if (s := ctx.turn.specs.get(f"{module}.{a}")) is not None}
    return check(vid, view, actions, specs)


def asker(module: str, ctx: ToolContext) -> Any:
    """`ask(action, args)` of a module for `draw`: its reply, or BlockError saying it did not answer or refused."""

    async def ask(action: str, payload: dict[str, Any]) -> dict[str, Any]:
        source = f"{module}.{action}"
        try:
            reply = await ctx.bus.request(f"rpc.mod.{source}", payload, timeout=10.0)
        except Exception as e:
            raise BlockError(f"{source} did not answer: {type(e).__name__}: {e}") from e
        if reply.get("ok") is False:
            raise BlockError(f"{source}: {reply.get('error') or 'refused'}")
        return reply

    return ask


async def offer_view(args: OfferViewArgs, ctx: ToolContext) -> dict[str, Any]:
    turn = ctx.turn
    vid, error = new_view(args.name, args.module, args.args, ctx)
    if error:
        return {"ok": False, "error": error}
    try:
        view = args.view()
    except ValueError as e:
        return {"ok": False, "error": str(e)}
    if why := fits(vid, view, args.module, ctx):
        return {"ok": False, "error": why}
    looks = [view]
    if view.kind == Kind.CHART and not view.compare:
        looks += [view.model_copy(update={"chart": c}) for c in dict.fromkeys(args.also) if c != view.chart]
    if len(turn.blocks) + len(looks) > MAX_BLOCKS:
        return {"ok": False, "error": f"no room under this reply for {len(looks)} more blocks ({MAX_BLOCKS} at most)"}
    ask = asker(args.module, ctx)
    options, shown = [], []
    for i, look in enumerate(looks):
        try:
            block = await draw(look.over(), args.module, ask, turn.formatter)
        except BlockError as e:
            if i == 0:  # the look asked for: the planner can still mend it
                return {"ok": False, "error": f"that view cannot be drawn: {e}"}
            continue  # another look the data does not fit is simply not offered
        turn.blocks.append(block.model_copy(update={"module": args.module}))
        options.append(SavedView(id=vid, name=args.name.strip(), module=args.module, view=look))
        shown.append(summary(block))
    turn.offer = ViewOffer(options=options)
    return {
        "ok": True,
        "offered": args.name.strip(),
        "shown": shown,
        "note": (
            "it is on screen with a card asking Hansen whether to keep it: say in a line what it shows. It is not "
            "saved yet, so do not say it is"
        ),
    }


OFFER_VIEW = Tool(
    name="offer_view",
    description=(
        "Draw a new view of a module's data and offer to keep it, so Hansen can ask for it by name later and find "
        "it under Views: when he asks to save, keep, pin or add a chart, table or figure of a module's data (save "
        "this as my spending pie, add a pie of my spending, I want a chart I can come back to), when he asks which "
        "look is better, or for one period beside the one before (this month against last month: `compare`). You "
        "write what to ask the module and how to draw it; Main draws it under your reply with a card (Save it / "
        "Not now), which ends your turn. Nothing is kept unless he taps. For data shown once, use `show`."
    ),
    args=OfferViewArgs,
    handler=offer_view,
)
