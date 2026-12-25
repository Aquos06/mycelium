"""`open_module`: a module's page beside the chat, in the web app. The page is the module's views of its own data
(mycelium_sdk.views), kept fresh by the app, so Hansen can look at all of it while he keeps talking.

Nothing is read here: Main only names the module on its reply (`Say.open`), and the app opens the panel when the
reply arrives. `show` is for one answer under a reply; this is for the whole module, left open.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field, field_validator

from .base import Tool, ToolContext

WEB = "web"  # the only channel with a page to open


class OpenModuleArgs(BaseModel):
    module: str = Field(min_length=1, max_length=60, description="module name, as listed under Modules")

    @field_validator("module", mode="before")
    @classmethod
    def _the_name_alone(cls, v: Any) -> Any:
        """`spending`, also when it came as `rpc.mod.spending`, `spending.week` (a view) or `Spending`."""
        if not isinstance(v, str):
            return v
        return v.strip().lower().removeprefix("rpc.mod.").partition(".")[0]


async def open_module(args: OpenModuleArgs, ctx: ToolContext) -> dict[str, Any]:
    if ctx.channel != WEB:
        return {
            "ok": False,
            "error": "a module's page opens only in the web app, and Hansen is not writing from it: use `show`",
        }
    if ctx.modules is None:  # unlike a request, a page that is not there cannot say so: nothing is opened on a guess
        return {
            "ok": False,
            "error": "the supervisor did not say which modules are running, so no page can be opened now: tell Hansen",
        }
    if args.module not in ctx.modules:
        running = ", ".join(sorted(ctx.modules)) or "none"
        return {
            "ok": False,
            "error": f"no module {args.module!r} is running (running: {running}). Tell Hansen; do not retry it.",
        }
    ctx.turn.open = args.module
    views = ", ".join(v.title or k for k, v in (ctx.turn.views.get(args.module) or {}).items())
    return {
        "ok": True,
        "opened": args.module,
        "shows": views or "what its requests answer",
        "note": "its page opens beside the chat with your reply: say so in a line, and do not write its data out",
    }


OPEN_MODULE = Tool(
    name="open_module",
    description=(
        "Open a module's page beside the chat: all its views of its data (tables, charts, totals), kept up to date "
        "while Hansen keeps talking. For when he asks to open, pull up or see a module itself, its page, panel or "
        "dashboard. One question about its data is `show` or `ask_module`, not this; a page that should show "
        "another chart or table of data the module already gives is `offer_view`, one that needs data it does not "
        "keep (another column) is `change_module`, and opening it changes nothing."
    ),
    args=OpenModuleArgs,
    handler=open_module,
)
