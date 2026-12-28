"""Connectors: outside services Main can use, each one an MCP server reached by its URL.

Three services touch them, and what each may hold is the point of the split:

    web gateway        the only door for a credential. It writes the connectors file (a token typed in the browser)
                       and runs the OAuth sign-in (the browser comes back to it); it never calls a connector.
    connectors         the only one that calls out. It reads the file and the OAuth store, lists each connector's
                       tools and answers rpc.conn.* on the bus.
    Main               asks over the bus (rpc.conn.list, rpc.conn.call). It sees names, descriptions and results.

A token never travels on the bus, like a model key (keys.py): the web gateway writes the file and only tells the
connectors service to read it again (rpc.conn.reload, an empty message). OAuth tokens are in the MCP SDK's own
store, a folder the same two services mount, which the SDK keeps safe for two processes.

    {"connectors": {"github": {"url": "https://…/mcp", "auth": "token", "token": "…", "allowed": ["search"]}}}

What a connector may do is decided by Hansen, never by the model: a tool the server marks as only reading runs
freely; any other runs only once it is allowed by name on the settings page (`allowed`).
"""

from __future__ import annotations

import ipaddress
import logging
import os
import re
from enum import StrEnum
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, Field, ValidationError

from .keys import KEY_MAX, clean_key

NAME_RE = re.compile(r"^[a-z][a-z0-9_]{1,30}$")  # also a subject token and a word Main says: github, work_calendar
TOOL_RE = re.compile(r"^[A-Za-z0-9_.\-/]{1,128}$")
URL_MAX = 500
OWNER = "owner"  # whose tokens the OAuth store holds: one person lives here
LOCAL_HOSTS = {"localhost", "host.docker.internal"}  # where http:// is not a token sent in the clear across a network

log = logging.getLogger("mycelium.connectors")


class ConnectorFileError(RuntimeError):
    """The file is there and cannot be read as ours, or cannot be written. Never carries its contents."""


class Auth(StrEnum):
    NONE = "none"  # an open server (one of your own, on your network)
    TOKEN = "token"  # a token typed once, sent as a bearer
    OAUTH = "oauth"  # signed in on the service's own page


class Connector(BaseModel):
    """One connector as it is stored. `token` is the only secret here; it is never put in a bus message."""

    url: str = Field(min_length=1, max_length=URL_MAX)
    auth: Auth = Auth.NONE
    token: str = Field(default="", max_length=KEY_MAX, repr=False)
    paused: bool = False
    allowed: list[str] = Field(default_factory=list)  # tools that change something, which Hansen allowed by name
    added: str = ""


class StoredConnectors(BaseModel):
    connectors: dict[str, Connector] = Field(default_factory=dict)


def clean_name(name: str) -> str:
    name = name.strip().lower().replace("-", "_").replace(" ", "_")
    if not NAME_RE.match(name):
        raise ValueError("a connector's name is 2 to 31 small letters, digits or _, starting with a letter")
    return name


def clean_url(url: str) -> str:
    """The server's address as it will be called, or ValueError. https, or http to this machine or a private address
    (a server of your own): anything else would send a token in the clear."""
    url = url.strip()
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").lower()
    except ValueError:
        raise ValueError("not an address") from None
    if len(url) > URL_MAX or not host or parts.username or parts.password or parts.fragment:
        raise ValueError("not an address a connector can have (no user, password or # part)")
    if parts.scheme == "https":
        return url
    if parts.scheme != "http":
        raise ValueError("a connector's address starts with https://")
    try:
        local = host in LOCAL_HOSTS or (ip := ipaddress.ip_address(host)).is_loopback or ip.is_private
    except ValueError:
        local = False
    if not local:
        raise ValueError("http:// is only for a server on this machine or your own network; use https://")
    return url


class ConnectorFile:
    """The connectors file: written whole and renamed over the old one, mode 0600 (as keys.KeyFile)."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)

    def load(self) -> dict[str, Connector]:
        try:
            text = self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return {}
        except (OSError, UnicodeDecodeError) as e:
            raise ConnectorFileError(f"the connectors file cannot be read ({type(e).__name__})") from None
        try:
            return dict(StoredConnectors.model_validate_json(text).connectors)
        except ValidationError:
            raise ConnectorFileError("the connectors file is not in the shape this page writes") from None

    def read(self) -> dict[str, Connector]:
        """`load` for a reader that must keep running: a file it cannot use is no connectors, and a warning."""
        try:
            return self.load()
        except ConnectorFileError as e:
            log.warning("%s: %s; no connectors", self.path, e)
            return {}

    def write(self, connectors: dict[str, Connector]) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_name(self.path.name + ".tmp")
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(StoredConnectors(connectors=connectors).model_dump_json())
            os.chmod(tmp, 0o600)
            os.replace(tmp, self.path)
        except OSError as e:
            raise ConnectorFileError(f"the connectors file cannot be written ({type(e).__name__})") from None


def stored(url: str, auth: Auth, token: str = "", was: Connector | None = None, added: str = "") -> Connector:
    """A connector to store, checked. A token is kept from `was` when none is given for the same address (the page
    never has the old one to send back); a new address always needs its own."""
    url = clean_url(url)
    same = was is not None and was.url == url and was.auth == auth
    if auth == Auth.TOKEN:
        token = clean_key(token) if token.strip() else (was.token if same and was else "")
        if not token:
            raise ValueError("this connector needs its token")
    else:
        token = ""
    return Connector(
        url=url,
        auth=auth,
        token=token,
        paused=was.paused if same and was else False,
        allowed=list(was.allowed) if same and was else [],
        added=(was.added if was else "") or added,
    )


ISSUER_KEEP = 24 * 3600.0  # how long what a server's sign-in was found to call itself is believed
ISSUER_RETRY = 300.0  # and how long "could not find out" is, before asking again
_issuer_seen: dict[str, tuple[float, bool]] = {}


def _http() -> Any:
    """The client the check below asks with. Its own function so a test can put a fake one in its place."""
    import httpx2  # what the MCP SDK itself asks with, so it is there wherever `mcp` is

    return httpx2.AsyncClient(timeout=8, follow_redirects=False, headers={"User-Agent": "mycelium"})


async def _json(client: Any, url: str) -> dict[str, Any] | None:
    if not url.startswith("https://"):
        return None
    try:
        r = await client.get(url, headers={"Accept": "application/json"})
        body = r.json() if r.status_code == 200 else None
    except Exception:  # noqa: BLE001  unreachable, not JSON: all the same as "says nothing"
        return None
    return body if isinstance(body, dict) else None


async def _misnamed_on_its_own_host(server_url: str) -> bool:
    """Whether this server's sign-in names itself by another address *on the same host* as the one the server
    points to (Strava: pointed to at www.strava.com/mcp-issuer, calls itself www.strava.com). Asked without signing
    in, the way the SDK's own discovery asks. Anything it cannot find out is a no."""
    server = urlsplit(server_url)
    root = f"{server.scheme}://{server.netloc}/.well-known/oauth-protected-resource"
    places = [root + server.path.rstrip("/"), root]
    async with _http() as client:
        try:
            hello = {"jsonrpc": "2.0", "id": 0, "method": "ping"}
            r = await client.post(server_url, json=hello, headers={"Accept": "application/json, text/event-stream"})
            if m := re.search(r'resource_metadata="?([^",\s]+)', r.headers.get("www-authenticate", "")):
                places.insert(0, m.group(1))
        except Exception:  # noqa: BLE001  the well-known places are still worth asking
            pass
        resource = None
        for place in places:
            resource = await _json(client, place)
            if resource and resource.get("authorization_servers"):
                break
        servers = (resource or {}).get("authorization_servers") or []
        if not servers or not isinstance(servers[0], str):
            return False
        expected = servers[0]
        at = urlsplit(expected)
        base, path = f"{at.scheme}://{at.netloc}", at.path.rstrip("/")
        for place in (
            f"{base}/.well-known/oauth-authorization-server{path}",
            f"{base}/.well-known/openid-configuration{path}",
            f"{base}{path}/.well-known/openid-configuration",
        ):
            described = await _json(client, place)
            if described and "token_endpoint" in described:
                published = urlsplit(str(described.get("issuer", "")))
                same_host = (published.scheme, published.netloc.lower()) == (at.scheme, at.netloc.lower())
                return same_host and str(described["issuer"]).rstrip("/") != expected.rstrip("/")
    return False


async def misnamed_on_its_own_host(server_url: str) -> bool:
    """The check above, remembered: a day for an answer, five minutes for a failure to get one."""
    import time

    now = time.monotonic()
    seen = _issuer_seen.get(server_url)
    if seen and seen[0] > now:
        return seen[1]
    try:
        found, keep = await _misnamed_on_its_own_host(server_url), ISSUER_KEEP
    except Exception:  # noqa: BLE001  a check that breaks must not break the sign-in: the SDK then decides alone
        log.warning("could not check how %s names its sign-in", server_url, exc_info=True)
        found, keep = False, ISSUER_RETRY
    _issuer_seen[server_url] = (now + keep, found)
    return found


def oauth_app(directory: str | Path, redirect_uri: str | None = None, secret: str | None = None) -> Any:
    """The MCP SDK's OAuth client over the store both services share. The web gateway gives the address the browser
    comes back to; the connectors service gives none, since it only uses and refreshes what is stored. Imported
    here, not at the top: a module's image has the SDK without `mcp`."""
    from mcp.client.oauth import FileOAuthStore, OAuthApp, ServerSettings

    from .connector_catalog import known_at

    async def settings(ctx: Any) -> Any:
        """Two ways a real service's sign-in describes itself wrongly, which the SDK refuses unless told otherwise:

        it does not say it takes PKCE: signed in with PKCE anyway, for every server. One that lists its methods
        and leaves S256 out is still refused.

        it names itself by another address than the one its server points to: let through when both are on the
        same host (whoever answers there wrote both), or when the catalog says so for that service. A sign-in that
        names itself on a different host is still refused: that is what the check is for."""
        listed = known_at(ctx.server_url)
        lenient = bool(listed and listed.lenient_issuer) or await misnamed_on_its_own_host(ctx.server_url)
        return ServerSettings(skip_issuer_metadata_validation=lenient, assume_pkce_support=True)

    return OAuthApp(
        "mycelium",
        store=FileOAuthStore(directory, encryption_key=secret or None),
        redirect_uri=redirect_uri,
        server_settings=settings,
    )


# ---- what goes on the bus: never a token ------------------------------------------------------------------


class State(StrEnum):
    OK = "ok"
    SIGN_IN = "sign_in"  # it wants a sign-in (OAuth), or refused the token
    ERROR = "error"  # it did not answer, or not as an MCP server
    PAUSED = "paused"


class ToolInfo(BaseModel):
    name: str
    description: str = ""
    params: dict[str, Any] = Field(default_factory=dict)  # its JSON schema, as the server gave it
    reads: bool = False  # the server marks it as only reading
    allowed: bool = False  # it may run: it only reads, or Hansen allowed it


class ConnectorInfo(BaseModel):
    name: str
    url: str
    auth: Auth = Auth.NONE
    state: State = State.ERROR
    error: str = ""
    tools: list[ToolInfo] = Field(default_factory=list)
    added: str = ""
    checked: str = ""


class ConnectorList(BaseModel):
    ok: Literal[True] = True
    connectors: list[ConnectorInfo] = Field(default_factory=list)


class ConnectorCall(BaseModel):
    connector: str = Field(min_length=1, max_length=40)
    tool: str = Field(min_length=1, max_length=128)
    args: dict[str, Any] = Field(default_factory=dict)


class Connect(BaseModel):
    """A connector to add, as Main's `add_connector` named it on a reply: the web app shows a form for it there.
    Never a token: that goes from the browser to the web gateway."""

    name: str
    url: str
    auth: Auth = Auth.OAUTH


class ConnectorResult(BaseModel):
    ok: Literal[True] = True
    text: str = ""
    cut: bool = False  # the result was longer than a reply can carry
