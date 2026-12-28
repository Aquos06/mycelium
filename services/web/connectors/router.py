"""Routing only: web.connectors.store.Connectors does the work."""

from __future__ import annotations

import html

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from mycelium_sdk.connectors import ConnectorFileError

from ..api.deps import Gateway
from .schemas import ConnectorChange, ConnectorIn, ConnectorOut, ConnectorsOut, Removed, ReturnsTo, SignIn
from .store import COOKIE, OAUTH_PATH, SIGNIN_S, Connectors, ConnectorsOff, NoConnector, SignInFailed

router = APIRouter()

NO_SERVICE = "the connectors service is not answering; nothing was changed"


def _store(gw: Gateway) -> Connectors:
    if gw.connectors is None:
        raise HTTPException(400, "this gateway has no connectors file (WEB_CONNECTORS_FILE)")
    return gw.connectors


@router.get("", response_model=ConnectorsOut, summary="every connector with its state and tools; never a token")
async def listed(gw: Gateway) -> ConnectorsOut:
    store = _store(gw)
    try:
        return ConnectorsOut(
            connectors=(await store.listed()).connectors,
            oauth=store.can_sign_in,
            returns_to=f"{store.public_url}{OAUTH_PATH}/" if store.can_sign_in else "",
        )
    except TimeoutError:
        raise HTTPException(504, "the connectors service is not answering") from None


@router.get(
    "/callback", response_model=ReturnsTo, summary="the exact callback address to register an app of your own with"
)
async def returns_to(url: str, gw: Gateway) -> ReturnsTo:
    try:
        return ReturnsTo(address=await _store(gw).returns_to(url))
    except ConnectorsOff as e:
        raise HTTPException(400, str(e)) from None
    except ValueError as e:
        raise HTTPException(422, str(e)) from None


@router.put("/{name}", response_model=ConnectorOut, summary="add a connector, or change its address or token")
async def put(name: str, req: ConnectorIn, gw: Gateway) -> ConnectorOut:
    try:
        return ConnectorOut(
            connector=await _store(gw).put(
                name,
                req.url,
                req.auth,
                req.token.get_secret_value(),
                req.client_id,
                req.client_secret.get_secret_value(),
            )
        )
    except ConnectorsOff as e:
        raise HTTPException(400, str(e)) from None
    except ValueError as e:
        raise HTTPException(422, str(e)) from None
    except ConnectorFileError as e:
        raise HTTPException(500, str(e)) from None
    except TimeoutError:
        raise HTTPException(504, NO_SERVICE) from None


@router.patch(
    "/{name}", response_model=ConnectorOut, summary="pause or resume it; allow or stop a tool that changes things"
)
async def change(name: str, req: ConnectorChange, gw: Gateway) -> ConnectorOut:
    try:
        return ConnectorOut(connector=await _store(gw).change(name, req.paused, req.allow))
    except NoConnector as e:
        raise HTTPException(404, str(e)) from None
    except ValueError as e:
        raise HTTPException(422, str(e)) from None
    except ConnectorFileError as e:
        raise HTTPException(500, str(e)) from None
    except TimeoutError:
        raise HTTPException(504, NO_SERVICE) from None


@router.delete("/{name}", response_model=Removed, summary="remove a connector and forget its token or sign-in")
async def remove(name: str, gw: Gateway) -> Removed:
    try:
        await _store(gw).remove(name)
    except NoConnector as e:
        raise HTTPException(404, str(e)) from None
    except ConnectorFileError as e:
        raise HTTPException(500, str(e)) from None
    except TimeoutError:
        raise HTTPException(504, NO_SERVICE) from None
    return Removed(name=name)


@router.post("/{name}/oauth", response_model=SignIn, summary="an address to open in the browser to sign in there")
async def sign_in(name: str, gw: Gateway) -> SignIn:
    try:
        return SignIn(url=_store(gw).ticket(name))
    except NoConnector as e:
        raise HTTPException(404, str(e)) from None
    except (ConnectorsOff, ValueError) as e:
        raise HTTPException(400, str(e)) from None


def _page(title: str, text: str, status: int = 200) -> HTMLResponse:
    """What the sign-in tab shows at the end. Plain and self-contained: it is not the app."""
    body = (
        "<!doctype html><meta charset='utf-8'><meta name='viewport' content='width=device-width, initial-scale=1'>"
        f"<title>{html.escape(title)}</title>"
        "<body style='font:16px/1.5 system-ui,sans-serif;max-width:28rem;margin:18vh auto;padding:0 1.5rem'>"
        f"<h1 style='font-size:1.25rem;margin:0 0 .5rem'>{html.escape(title)}</h1>"
        f"<p style='margin:0;opacity:.75'>{html.escape(text)}</p></body>"
    )
    return HTMLResponse(
        body, status_code=status, headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}
    )


@router.get("/oauth/go/{ticket}", include_in_schema=False)
async def go(ticket: str, gw: Gateway):
    store = _store(gw)
    try:
        session, url = await store.go(ticket)
    except (SignInFailed, NoConnector, ConnectorsOff) as e:
        return _page("That did not work", str(e), 400)
    out = RedirectResponse(url, status_code=302, headers={"Cache-Control": "no-store"})
    out.set_cookie(
        COOKIE,
        session,
        max_age=SIGNIN_S,
        path=OAUTH_PATH,
        httponly=True,
        samesite="lax",
        secure=store.public_url.startswith("https://"),
    )
    return out


@router.get("/oauth/{issuer}/callback", include_in_schema=False)
async def callback(issuer: str, request: Request, gw: Gateway):
    store = _store(gw)
    query = f"?{request.url.query}" if request.url.query else ""
    try:
        name = await store.finish(f"{OAUTH_PATH}/{issuer}/callback{query}", request.cookies.get(COOKIE))
    except (SignInFailed, ConnectorsOff) as e:
        out = _page("That did not work", str(e), 400)
    else:
        out = _page(f"{name} is connected", "You can close this tab and go back to mycelium.")
    out.delete_cookie(COOKIE, path=OAUTH_PATH)
    return out
