"""What the Views page shows: each view Hansen kept (Main's: rpc.main.views), drawn from what its module answers
now, as a module's page draws its own (modules/views.py). One whose module is gone or no longer fits says why, and
the others still show. One over a range (this week) can be asked for over another: a week that has only begun
shows little, and what is wanted is then the month."""

from __future__ import annotations

import asyncio
from typing import Any

from mycelium_sdk import Bus, Manifest
from mycelium_sdk.blocks import Formatter, Kind
from mycelium_sdk.views import Range

from ..modules.schemas import Kept
from ..modules.views import asker, kept_views, view_out
from .schemas import KeptView, KeptViews


class NoView(LookupError):
    pass


async def one_kept(
    bus: Bus, module: str, view_id: str, fmt: Formatter, timeout: float, over: Range | None = None
) -> KeptView:
    """One kept view, over the range asked for (its own when none is): what a row's Week / Month / Year / All
    draws. NoView: nothing by that name is kept."""
    found = [v for v in (await all_kept(bus, fmt, timeout, only=(module, view_id), over=over)).views]
    if not found:
        raise NoView(f"no kept view {module}.{view_id}")
    return found[0]


async def all_kept(
    bus: Bus, fmt: Formatter, timeout: float, only: tuple[str, str] | None = None, over: Range | None = None
) -> KeptViews:
    kept, listed = await asyncio.gather(
        kept_views(bus, strict=True), bus.request("rpc.sys.list", {}, timeout=5.0), return_exceptions=True
    )
    if isinstance(kept, BaseException):
        raise TimeoutError("Main did not answer: no list of views") from kept
    rows = {r.get("name"): r for r in (listed.get("modules") or [])} if isinstance(listed, dict) else {}
    askers: dict[str, Any] = {}

    async def one(k: Kept) -> KeptView:
        view = k.view.over(over)
        out = KeptView(
            id=k.id,
            name=k.name,
            module=k.module,
            look="page" if k.view.html else k.view.chart.value if k.view.kind == Kind.CHART else k.view.kind.value,
            compare=view.compares,  # of the range drawn: all time has none before it
            range=view.range if view.ranged else None,
            created=k.created,
            title=view.title,
        )
        row = rows.get(k.module)
        if row is None or row.get("status") != "running":
            return out.model_copy(update={"error": f"{k.module} is not running: there is no one to ask"})
        try:
            manifest = Manifest.model_validate({**(row.get("manifest") or {}), "name": k.module})
        except ValueError as e:
            return out.model_copy(update={"error": f"the manifest of {k.module} does not read: {e}"})
        ask = askers.setdefault(k.module, asker(bus, k.module, timeout))
        drawn = await view_out(manifest, k.id, k.view, fmt, ask, over, kept=True)
        return out.model_copy(update={"block": drawn.block, "error": drawn.error})

    wanted = [k for k in kept if only is None or (k.module, k.id) == only]
    return KeptViews(views=list(await asyncio.gather(*(one(k) for k in wanted))))


async def delete_kept(bus: Bus, module: str, view_id: str) -> None:
    reply = await bus.request("rpc.main.view.delete", {"module": module, "id": view_id}, timeout=5.0)
    if reply.get("ok") is False:
        raise NoView(str(reply.get("error") or f"no kept view {module}.{view_id}"))
