"""Connectors as the web gateway handles them: the file it writes, and the sign-in it runs.

A token typed in the browser is written to the connectors file (mycelium_sdk.connectors) and the connectors
service is told to read it again: the token is never in a bus message, and never sent back to the browser.

An OAuth sign-in is three steps, because a browser going to another site cannot carry the app's login:

    POST …/{name}/oauth        (the app, logged in)  -> a ticket: an address good once, for two minutes
    GET  …/oauth/go/{ticket}   (the browser, a new tab) -> a cookie naming this browser, then on to the service
    GET  …/oauth/{issuer}/callback  (the service sends the browser back) -> the tokens, into the shared store

The MCP SDK does the protocol (discovery, registration, PKCE, the exchange) and keeps the tokens in its store,
which the connectors service reads and refreshes. The last two steps are outside the token gate (api/server.py):
the ticket and the cookie are what let them through, and the SDK refuses a callback from another browser.
"""

from __future__ import annotations

import asyncio
import logging
import secrets
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from mycelium_sdk import Bus, now_iso
from mycelium_sdk.connector_adapters import adapter
from mycelium_sdk.connector_catalog import known_at
from mycelium_sdk.connectors import (
    OWNER,
    TOOL_RE,
    Auth,
    Connector,
    ConnectorFile,
    ConnectorInfo,
    ConnectorList,
    clean_name,
    clean_url,
    oauth_app,
    sign_in_facts,
    stored,
)

log = logging.getLogger("mycelium.web")

OAUTH_PATH = "/api/v1/connectors/oauth"  # under it: go/{ticket} and {issuer_hash}/callback, both outside the token gate
COOKIE = "mycelium_signin"
TICKET_S = 120
SIGNIN_S = 600
REREAD_S = 120.0  # how long the service is given to read a file that was put back
RELOAD_S = 45.0  # the connectors service asks every server again: longer than one of them may take
MAX_CONNECTORS = 20


class ConnectorsOff(RuntimeError):
    """This gateway has no connectors file (WEB_CONNECTORS_FILE), or cannot run a sign-in (WEB_PUBLIC_URL)."""


class NoConnector(LookupError):
    """No connector of that name."""


class SignInFailed(RuntimeError):
    """The sign-in could not start or did not finish. The words are for the page."""


class Connectors:
    def __init__(
        self,
        bus: Bus,
        file: ConnectorFile,
        *,
        oauth_dir: Path | None = None,
        secret: str = "",
        public_url: str | None = None,
        app: Any = None,
    ) -> None:
        self.bus = bus
        self.file = file
        self.public_url = (public_url or "").rstrip("/")
        self.app = app  # the MCP SDK's OAuthApp; built on first use, so a gateway without OAuth never imports it
        self._oauth_dir, self._secret = oauth_dir, secret
        self._tickets: dict[str, tuple[str, float]] = {}
        self._leaving: dict[str, Connector] = {}  # by address: one whose sign-in is being forgotten right now
        self._tasks: set[asyncio.Task[None]] = set()

    @property
    def can_sign_in(self) -> bool:
        return self.app is not None or bool(self.public_url and self._oauth_dir)

    # ---- the list, and changes to it ------------------------------------------------------------------

    async def listed(self) -> ConnectorList:
        return ConnectorList.model_validate(await self._ask("rpc.conn.list", 10.0))

    async def put(
        self, name: str, url: str, auth: Auth, token: str, client_id: str = "", client_secret: str = ""
    ) -> ConnectorInfo:
        name = clean_name(name)
        defs = self.file.load()
        if name not in defs and len(defs) >= MAX_CONNECTORS:
            raise ValueError(f"{MAX_CONNECTORS} connectors is all there is room for: remove one first")
        if auth == Auth.OAUTH and not self.can_sign_in:
            raise ConnectorsOff("this gateway cannot run a sign-in: set WEB_PUBLIC_URL to the address you open it at")
        was = defs.get(name)
        new = stored(url, auth, token, was=was, added=now_iso(), client_id=client_id, client_secret=client_secret)
        listed = known_at(new.url)
        if auth == Auth.OAUTH and listed is not None and not listed.ready and not new.client_id:
            raise ValueError(
                f"{listed.title} lets no app register itself: register one with {listed.title} "
                "and give its client id and secret here"
            )
        info = await self._saved(name, {**defs, name: new}, defs)
        if was is not None and was.auth == Auth.OAUTH and same_sign_in(was) != same_sign_in(new):
            # the sign-in was for the address and the app it had: nothing uses it now. Only once the change is
            # taken: one that failed leaves it signed in
            await self._forget(name, was)
        return info

    async def change(self, name: str, paused: bool | None, allow: dict[str, bool]) -> ConnectorInfo:
        defs = self.file.load()
        c = self._one(defs, name)
        if bad := [t for t in allow if not TOOL_RE.match(t)]:
            raise ValueError(f"not a tool's name: {bad[0]!r}")
        allowed = sorted(
            (set(c.allowed) | {t for t, yes in allow.items() if yes}) - {t for t, yes in allow.items() if not yes}
        )
        new = c.model_copy(update={"allowed": allowed, "paused": c.paused if paused is None else paused})
        return await self._saved(name, {**defs, name: new}, defs)

    async def remove(self, name: str) -> None:
        defs = self.file.load()
        c = self._one(defs, name)
        rest = {n: d for n, d in defs.items() if n != name}
        self.file.write(rest)
        try:
            await self._ask("rpc.conn.reload", RELOAD_S)
        except TimeoutError:
            self._put_back(defs)
            raise
        if c.auth == Auth.OAUTH:  # only once it is gone: a removal that failed leaves it signed in
            await self._forget(name, c)

    async def _forget(self, name: str, c: Connector) -> None:
        """Delete a sign-in's tokens, and tell the service they are done with. Ours go either way. The file no
        longer has this connector (or has it changed), so the app it signed in as is handed over here: the tokens
        are found, and taken back at the service, as that app."""
        if not self.can_sign_in:
            return
        self._leaving[c.url] = c
        try:
            await self._app().auth(c.url, user_id=OWNER).delete_tokens()
        except Exception as e:
            log.info("connector %s: its tokens were not revoked there (%s)", name, type(e).__name__)
        finally:
            self._leaving.pop(c.url, None)

    def _put_back(self, before: dict[str, Connector]) -> None:
        """The service did not answer a change: the file goes back, and the service is asked once more, without
        waiting, to read it. It may have read the new one after we stopped waiting, and must not keep it."""
        self.file.write(before)
        task = asyncio.create_task(self._reread())
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _reread(self) -> None:
        try:
            await self.bus.request("rpc.conn.reload", {}, timeout=REREAD_S)
        except Exception as e:
            log.warning("connectors: the file was put back but the service has not read it (%s)", type(e).__name__)

    async def _saved(self, name: str, defs: dict[str, Connector], before: dict[str, Connector]) -> ConnectorInfo:
        """Write, and have the connectors service read it. If it does not answer the file goes back and the service
        is asked to read that, so the refusal the page shows comes true: nothing changed."""
        self.file.write(defs)
        try:
            listed = ConnectorList.model_validate(await self._ask("rpc.conn.reload", RELOAD_S))
        except TimeoutError:
            self._put_back(before)
            raise
        found = next((c for c in listed.connectors if c.name == name), None)
        if found is None:  # it answered without what was just written: it did not read this file
            self._put_back(before)
            raise TimeoutError("the connectors service did not take the change")
        return found

    async def _ask(self, subject: str, timeout: float) -> dict[str, Any]:
        try:
            return await self.bus.request(subject, {}, timeout=timeout)
        except Exception as e:
            raise TimeoutError("the connectors service is not answering") from e

    @staticmethod
    def _one(defs: dict[str, Connector], name: str) -> Connector:
        if name not in defs:
            raise NoConnector(f"no connector {name!r}")
        return defs[name]

    # ---- signing in ------------------------------------------------------------------------------------

    def _app(self) -> Any:
        if self.app is None:
            if not self.can_sign_in:
                raise ConnectorsOff(
                    "this gateway cannot run a sign-in: set WEB_PUBLIC_URL to the address you open it at"
                )
            self.app = oauth_app(
                self._oauth_dir,
                f"{self.public_url}{OAUTH_PATH}/{{issuer_hash}}/callback",
                self._secret,
                self.file,
                self._leaving.get,
            )
        return self.app

    async def returns_to(self, url: str) -> str:
        """The exact address a sign-in for this server comes back to: what an app registered by hand is given as
        its callback (redirect URI), where the service wants more than a domain."""
        from mcp.client.oauth import issuer_hash

        if not self.public_url:
            raise ConnectorsOff("this gateway cannot run a sign-in: set WEB_PUBLIC_URL to the address you open it at")
        url = clean_url(url)
        listed = known_at(url)
        through = adapter(listed.adapter) if listed else None
        at = urlsplit(url)
        issuer = through.issuer if through else (await sign_in_facts(url)).issuer or f"{at.scheme}://{at.netloc}"
        return f"{self.public_url}{OAUTH_PATH}/{issuer_hash(issuer)}/callback"

    def ticket(self, name: str) -> str:
        """An address the browser can open without the app's login: good once, for two minutes."""
        c = self._one(self.file.load(), name)
        if c.auth != Auth.OAUTH:
            raise ValueError(f"{name} does not sign in: it uses {'a token' if c.auth == Auth.TOKEN else 'no sign-in'}")
        self._app()
        now = time.monotonic()
        self._tickets = {t: v for t, v in self._tickets.items() if v[1] > now}
        ticket = secrets.token_urlsafe(32)
        self._tickets[ticket] = (name, now + TICKET_S)
        return f"{self.public_url}{OAUTH_PATH}/go/{ticket}"

    async def go(self, ticket: str) -> tuple[str, str]:
        """(this browser's id for the sign-in, the service's sign-in address). The ticket is spent."""
        name, expires = self._tickets.pop(ticket, ("", 0.0))
        if not name or expires < time.monotonic():
            raise SignInFailed("this sign-in link was used already or is too old: start again from mycelium")
        c = self._one(self.file.load(), name)
        session = secrets.token_urlsafe(32)
        try:
            request = (
                await self._app()
                .auth(c.url, user_id=OWNER)
                .start_authorization(session_id=session, data={"name": name})
            )
        except Exception as e:
            log.info("connector %s: sign-in could not start: %s: %s", name, type(e).__name__, e)
            raise SignInFailed(f"{name} could not start a sign-in: {why(e)}") from None
        return session, request.url

    async def finish(self, path_and_query: str, session: str | None) -> str:
        """The name of the connector that is now signed in. The tokens are in the store; the service is told to look."""
        if not session:
            raise SignInFailed("this browser did not start the sign-in: start again from mycelium")
        try:
            done = await self._app().finish_authorization(
                f"{self.public_url}{path_and_query}", user_id=OWNER, session_id=session
            )
        except Exception as e:
            log.info("a sign-in did not finish: %s: %s", type(e).__name__, e)
            raise SignInFailed(f"the sign-in did not finish: {why(e)}") from None
        try:
            await self._ask("rpc.conn.reload", RELOAD_S)
        except TimeoutError:
            pass  # signed in all the same: the service reads the store on its next call
        return str(done.data.get("name") or "the connector")


def same_sign_in(c: Connector) -> tuple[str, Auth, str]:
    """What a sign-in is for: when any of it changes, the tokens it left are no use."""
    return c.url, c.auth, c.client_id


def why(e: BaseException) -> str:
    """An OAuth failure in a line for the page. The SDK's messages name endpoints and codes, never a token."""
    from mcp.client.oauth import PreRegistrationRequiredError

    if isinstance(e, PreRegistrationRequiredError):
        return "it needs a client registered by hand with the service, which mycelium cannot do yet"
    text = " ".join(str(e).split())[:200]
    return text or type(e).__name__
