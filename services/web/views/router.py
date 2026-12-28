"""Routing only: WebGateway.kept_views draws them, WebGateway.delete_view asks Main to take one away."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from mycelium_sdk.manifest import NAME_RE
from mycelium_sdk.views import VIEW_ID, Range

from ..api.deps import Gateway
from .kept import NoView
from .schemas import Deleted, KeptView, KeptViews

router = APIRouter()


@router.get(
    "",
    response_model=KeptViews,
    summary="every view kept in chat, each with its block from what its module answers now (or why it cannot be shown)",
)
async def views(gw: Gateway) -> KeptViews:
    try:
        return await gw.kept_views()
    except TimeoutError as e:
        raise HTTPException(504, str(e) or "Main did not answer: no list of views") from None


@router.get(
    "/{module}/{view_id}",
    response_model=KeptView,
    summary="one kept view; `range` (week, month, year, all) is the range it shows, its own when left out",
)
async def view(module: str, view_id: str, gw: Gateway, range: Range | None = None) -> KeptView:  # noqa: A002
    if not NAME_RE.match(module) or not VIEW_ID.match(view_id):
        raise HTTPException(400, f"not a kept view: {module}.{view_id}")
    try:
        return await gw.kept_view(module, view_id, range)
    except NoView as e:
        raise HTTPException(404, str(e)) from None
    except TimeoutError as e:
        raise HTTPException(504, str(e) or "Main did not answer: the view was not drawn") from None


@router.delete(
    "/{module}/{view_id}", response_model=Deleted, summary="take a kept view away (its module keeps its data)"
)
async def delete(module: str, view_id: str, gw: Gateway) -> Deleted:
    if not NAME_RE.match(module) or not VIEW_ID.match(view_id):
        raise HTTPException(400, f"not a kept view: {module}.{view_id}")
    try:
        await gw.delete_view(module, view_id)
    except NoView as e:
        raise HTTPException(404, str(e)) from None
    except TimeoutError:
        raise HTTPException(504, "Main did not answer: the view is still there") from None
    return Deleted(module=module, id=view_id)
