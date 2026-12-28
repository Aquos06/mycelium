"""`change_view`: a view Hansen kept, drawn again with what he asked to change, and offered in place of the old one.

The planner names the view (`module.id`, as it is listed) and sends only what changes: the chart's type, its
fields, its period, its title, the request it asks. Everything it leaves out stays as kept. A page (a view with a
document, `offer_page`) is changed in words: the writer is handed the page as it is and what to change.

As with a new view, nothing is kept here: the changed view is drawn under the reply with a card (Replace it / Keep
the old one), and only a tap replaces the old one, in code (service.py `_keep_view`). Only a view Hansen kept can
be changed this way; one a module declares is the module's (`change_module`).
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field, field_validator

from mycelium_sdk.blocks import BlockError, ChartType, FieldArg, Kind, summary
from mycelium_sdk.views import Range, View, draw

from ..blocks import MAX_BLOCKS
from ..views import SavedView, ViewOffer, view_id
from .base import Tool, ToolContext
from .page import written
from .view import asker, days_written_out, fits

RECIPE = ("title", "kind", "chart", "fields", "path", "request", "args", "range", "compare", "goal")


class ChangeViewArgs(BaseModel):
    view: str = Field(
        min_length=3,
        max_length=110,
        description="the kept view to change, as listed under its module's Views: spending.spending_pie",
    )
    change: str = Field(
        min_length=3,
        max_length=600,
        description=(
            "what Hansen asked to change, in a sentence: make it bars, add the average line. For a page this is "
            "what its writer is told, so say all of it here"
        ),
    )
    title: str | None = Field(default=None, max_length=80, description="a new title; leave out to keep it")
    kind: Kind | None = Field(
        default=None, description="only to change what it is: table, chart, stats, details or meter"
    )
    chart: ChartType | None = Field(
        default=None,
        description="only to change a chart's type: bar, line, area, share, pie or stacked",
    )
    fields: list[FieldArg] | None = Field(
        default=None,
        max_length=8,
        description=(
            "only to change what is shown: every field it should have now, in order (table: its columns · chart: "
            "the name or date field first, then 1 to 4 number fields)"
        ),
    )
    path: str | None = Field(
        default=None, max_length=120, description="only to change where the data is in the request's reply"
    )
    request: str | None = Field(
        default=None, max_length=40, description="only to ask another of the module's requests (one that only reads)"
    )
    args: dict[str, Any] | None = Field(
        default=None,
        description=(
            "only to change what the request is sent: all of it, as it should be now. A date is a $ word ($today, "
            "$month_start, $7_days_ago, or $range_start / $range_end), never a day written out"
        ),
    )
    range: Range | None = Field(
        default=None, description="only to change the period shown first: week, month, year or all"
    )
    compare: bool | None = Field(
        default=None, description="only to turn on or off showing the period beside the one before it"
    )
    goal: float | None = Field(default=None, description="only to change a meter's goal")

    @field_validator("view", mode="before")
    @classmethod
    def _the_ref_alone(cls, v: Any) -> Any:
        return v.strip().removeprefix("rpc.mod.") if isinstance(v, str) else v

    @field_validator("request", mode="before")
    @classmethod
    def _the_action_alone(cls, v: Any) -> Any:
        return v.strip().removeprefix("rpc.mod.").rpartition(".")[2] if isinstance(v, str) else v

    def given(self) -> dict[str, Any]:
        """What was sent to change, by the view's own field names, as it would be stored."""
        return self.model_dump(mode="json", include={k for k in RECIPE if getattr(self, k) is not None})


async def kept_view(ref: str, ctx: ToolContext) -> tuple[SavedView | None, str]:
    """The kept view `module.id` names (its name as Hansen says it works too), or why there is none to change."""
    module, _, rest = ref.partition(".")
    module, vid = module.strip().lower(), view_id(rest) or rest.strip()
    if ctx.kept is None:
        return None, "views are not kept here, so there is none to change"
    if ctx.modules is None:
        return None, "the supervisor did not say which modules are running: tell Hansen, try later"
    if module not in ctx.modules:
        return None, f"no module {module!r} is running (running: {', '.join(sorted(ctx.modules)) or 'none'})"
    saved = await ctx.kept.get(module, vid)
    if saved is not None:
        return saved, ""
    kept = ", ".join(v.ref for v in await ctx.kept.of(module)) or "none"
    if vid in (ctx.turn.views.get(module) or {}):
        return None, (
            f"{module}.{vid} is the module's own view, not one Hansen kept, so it cannot be changed here: offer a "
            f"new view under another name with `offer_view` (kept views of {module}: {kept})"
        )
    return None, f"{module} has no kept view {vid!r} (kept views of {module}: {kept})"


async def change_view(args: ChangeViewArgs, ctx: ToolContext) -> dict[str, Any]:
    turn = ctx.turn
    if turn.offer is not None:
        return {"ok": False, "error": "one view is offered already in this reply: its card comes first"}
    saved, error = await kept_view(args.view, ctx)
    if saved is None:
        return {"ok": False, "error": error}
    given = args.given()
    if why := days_written_out(given.get("args") or {}):
        return {"ok": False, "error": why}
    old = saved.view
    try:
        new = View.model_validate({**old.model_dump(mode="json"), **given})
    except ValueError as e:
        return {"ok": False, "error": str(e)}
    if not old.html and new == old:
        return {
            "ok": False,
            "error": (
                f"that changes nothing: {saved.ref} is a {saved.look()} of {saved.module}.{old.request} already. "
                f"Send what should be different ({', '.join(RECIPE)})"
            ),
        }
    if why := fits(saved.id, new, saved.module, ctx):
        return {"ok": False, "error": why}
    if len(turn.blocks) >= MAX_BLOCKS:
        return {"ok": False, "error": f"{MAX_BLOCKS} blocks are shown already: that is enough for one reply"}
    if old.html:
        made = await written(new.model_copy(update={"html": ""}), saved.module, args.change, ctx, was=old.html)
        if isinstance(made, str):
            return {"ok": False, "error": made}
        new, block = made
    else:
        try:
            block = await draw(new.over(), saved.module, asker(saved.module, ctx), turn.formatter)
        except BlockError as e:
            return {"ok": False, "error": f"the view cannot be drawn that way: {e}"}
    turn.blocks.append(block.model_copy(update={"module": saved.module}))
    turn.offer = ViewOffer(options=[saved.model_copy(update={"view": new})], replaces=True)
    return {
        "ok": True,
        "offered": saved.name,
        "shown": summary(block),
        "note": (
            "the changed view is on screen with a card asking Hansen whether to replace the old one: say in a line "
            "what is different. It is not replaced yet, so do not say it is"
            + ("; you have not seen the page itself, so do not describe how it looks" if old.html else "")
        ),
    }


CHANGE_VIEW = Tool(
    name="change_view",
    description=(
        "Change a view Hansen kept (one listed under a module's Views that he saved): when he asks to edit, change, "
        "update or fix a saved view, chart or page (make my spending pie a bar chart, show the last year in it, "
        "rename it, add the count column, make the calendar start on Monday). Name the view and send only what "
        "changes; for a page, `change` says what its writer should do. Main draws the changed view under your "
        "reply with a card (Replace it / Keep the old one), which ends your turn; the old one stays until he taps. "
        "For a new view beside the old one use `offer_view`; to see a view as it is, `show`."
    ),
    args=ChangeViewArgs,
    handler=change_view,
)
