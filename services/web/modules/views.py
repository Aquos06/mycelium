"""What a module's page shows: each of its views, built from what the module answers now.

The supervisor's registry has the manifest (rpc.sys.list). A module that declares views gets each one: its request
asked with its arguments (dates worked out today), the reply made into the view's block. A view over a range
($range_start / $range_end in its arguments) is shown for the range the page asks for, or its own; the view says
which it was. One that declares none is
shown from the replies of its readable requests (no argument needed, nothing written), each made into blocks by the
reply's own shape. A request is asked once however many views read it; a view that cannot be shown says why, and
the others still show. Nothing here writes: a view of a request that writes is refused before it is asked.

After a module's own views come the ones Hansen kept for it in chat (Main's: rpc.main.views, `kept`), held to the
same check and drawn the same way; when Main does not answer the page shows without them.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

from mycelium_sdk import Bus, Manifest
from mycelium_sdk.blocks import BlockError, Formatter, auto
from mycelium_sdk.views import Range, View, check, draw, is_write, readable

from .schemas import Kept, ModuleViews, ViewOut

MAX_AUTO_VIEWS = 8  # blocks for a module without views: a page, not a dump


class NoModule(LookupError):
    pass


async def module_views(bus: Bus, name: str, fmt: Formatter, timeout: float, over: Range | None = None) -> ModuleViews:
    listed = await bus.request("rpc.sys.list", {}, timeout=5.0)
    row = next((r for r in listed.get("modules") or [] if r.get("name") == name), None)
    if row is None:
        raise NoModule(f"no module {name!r}")
    try:
        manifest = Manifest.model_validate({**(row.get("manifest") or {}), "name": name})
    except ValueError as e:
        return ModuleViews(
            name=name,
            running=False,
            declared=False,
            views=[ViewOut(id="manifest", title="Manifest", request="", error=f"its manifest does not read: {e}")],
        )
    running = row.get("status") == "running"
    if not running:
        return ModuleViews(name=name, running=False, declared=bool(manifest.views), views=[])
    ask = asker(bus, name, timeout)
    mine = [k for k in await kept_views(bus) if k.module == name]
    kept = _drawn(manifest, {k.id: k.view for k in mine if k.id not in manifest.views}, fmt, ask, over, kept=True)
    if manifest.views:
        own, more = await asyncio.gather(_drawn(manifest, manifest.views, fmt, ask, over), kept)
        return ModuleViews(name=name, running=True, declared=True, views=[*own, *more])
    own, more = await asyncio.gather(_auto(manifest, fmt, ask), kept)
    return ModuleViews(name=name, running=True, declared=False, views=[*own, *more])


async def kept_views(bus: Bus, timeout: float = 3.0, strict: bool = False) -> list[Kept]:
    """The views Hansen kept, as Main has them (rpc.main.views), the oldest first. When Main does not answer: none,
    or with `strict` the error (the Views page says so; a module's page shows without them)."""
    try:
        reply = await bus.request("rpc.main.views", {}, timeout=timeout)
    except Exception:
        if strict:
            raise
        return []
    out = []
    for raw in reply.get("views") or []:
        try:
            out.append(Kept.model_validate(raw))
        except ValueError:
            continue  # one this gateway cannot read is left out, never the page with it
    return out


def asker(bus: Bus, module: str, timeout: float) -> Any:
    """`ask(action, args)` for one page: a request is asked once however many views read it."""
    asked: dict[str, asyncio.Task[dict[str, Any]]] = {}

    def ask(action: str, args: dict[str, Any]) -> asyncio.Task[dict[str, Any]]:
        key = f"{action} {json.dumps(args, sort_keys=True, default=str)}"
        if key not in asked:
            asked[key] = asyncio.ensure_future(_ask(bus, module, action, args, timeout))
        return asked[key]

    return ask


async def _ask(bus: Bus, module: str, action: str, args: dict[str, Any], timeout: float) -> dict[str, Any]:
    if is_write(action):  # never, whatever asked for it
        raise BlockError(f"{action} changes data; a page only reads")
    try:
        reply = await bus.request(f"rpc.mod.{module}.{action}", args, timeout=timeout)
    except Exception as e:  # down, slow: the view says so, the others still show
        raise BlockError(f"{module}.{action} did not answer ({type(e).__name__})") from e
    if reply.get("ok") is False:
        raise BlockError(f"{module}.{action}: {reply.get('error') or 'refused'}")
    return reply


async def _drawn(
    manifest: Manifest, views: dict[str, View], fmt: Formatter, ask: Any, over: Range | None = None, kept: bool = False
) -> list[ViewOut]:
    """Each view with its block, or why it cannot be shown: the module's own, or the ones kept for it."""
    return list(await asyncio.gather(*(view_out(manifest, vid, v, fmt, ask, over, kept) for vid, v in views.items())))


async def view_out(
    manifest: Manifest, vid: str, view: View, fmt: Formatter, ask: Any, over: Range | None = None, kept: bool = False
) -> ViewOut:
    view = view.over(over)  # for the range asked, when it shows one
    out = ViewOut(
        id=vid, title=view.title or vid, request=view.request, range=view.range if view.ranged else None, kept=kept
    )
    if view.html and not kept:  # a document runs in Hansen's browser only if he asked for it and kept it
        return out.model_copy(update={"error": f"view {vid!r}: a manifest's view is a block, never a page of its own"})
    if why := check(vid, view, manifest.requests, manifest.request_specs):
        return out.model_copy(update={"error": why})
    try:
        return out.model_copy(update={"block": await draw(view, manifest.name, ask, fmt)})
    except BlockError as e:
        return out.model_copy(update={"error": str(e)})


async def _auto(manifest: Manifest, fmt: Formatter, ask: Any) -> list[ViewOut]:
    actions = readable(manifest)

    async def one(action: str) -> list[ViewOut]:
        try:
            reply = await ask(action, {})
        except BlockError as e:
            return [ViewOut(id=action, title=action, request=action, error=str(e))]
        blocks = auto(reply, fmt, action)
        return [
            ViewOut(id=f"{action}.{i}", title=b.title or action, request=action, block=b) for i, b in enumerate(blocks)
        ]

    found = await asyncio.gather(*(one(a) for a in actions))
    return [v for vs in found for v in vs][:MAX_AUTO_VIEWS]
