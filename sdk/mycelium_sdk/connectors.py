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
from collections.abc import Callable
from enum import StrEnum
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, Field, ValidationError

from .keys import KEY_MAX, clean_key

NAME_RE = re.compile(r"^[a-z][a-z0-9_]{1,30}$")  # also a subject token and a word Main says: github, work_calendar
TOOL_RE = re.compile(r"^[A-Za-z0-9_.\-/]{1,128}$")
URL_MAX = 500
CLIENT_ID_RE = re.compile(r"^[\x21-\x7e]{1,200}$")  # an app's id as its service gave it: printable, no spaces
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
    """One connector as it is stored. `token` and `client_secret` are the secrets here; neither is ever put in a
    bus message."""

    url: str = Field(min_length=1, max_length=URL_MAX)
    auth: Auth = Auth.NONE
    token: str = Field(default="", max_length=KEY_MAX, repr=False)
    # an app Hansen registered with the service by hand, for one that lets no app register itself (Strava, Google):
    # the sign-in is made as that app. Empty: mycelium registers itself, where the service lets it
    client_id: str = Field(default="", max_length=200)
    client_secret: str = Field(default="", max_length=KEY_MAX, repr=False)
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


def stored(
    url: str,
    auth: Auth,
    token: str = "",
    was: Connector | None = None,
    added: str = "",
    client_id: str = "",
    client_secret: str = "",
) -> Connector:
    """A connector to store, checked. A token is kept from `was` when none is given for the same address (the page
    never has the old one to send back); a new address always needs its own. The same goes for a registered app's
    secret, kept for the same address and the same app id."""
    url = clean_url(url)
    same = was is not None and was.url == url and was.auth == auth
    client_id = client_id.strip() if auth == Auth.OAUTH else ""
    if client_id and not CLIENT_ID_RE.match(client_id):
        raise ValueError("not an app's client id: it has no spaces and is at most 200 characters")
    if client_id:
        kept = was.client_secret if same and was and was.client_id == client_id else ""
        client_secret = clean_key(client_secret) if client_secret.strip() else kept
    else:
        client_secret = ""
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
        client_id=client_id,
        client_secret=client_secret,
        paused=was.paused if same and was else False,
        allowed=list(was.allowed) if same and was else [],
        added=(was.added if was else "") or added,
    )


REFUSAL_MAX = 8192  # bytes of a sign-in's refusal that are read to log why
ISSUER_KEEP = 24 * 3600.0  # how long what a server's sign-in was found to call itself is believed
ISSUER_RETRY = 300.0  # and how long "could not find out" is, before asking again
_issuer_seen: dict[str, tuple[float, SignInFacts]] = {}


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


class SignInFacts(BaseModel):
    """What a server says about its sign-in, asked without signing in."""

    issuer: str = ""  # the address the server points to for signing in; empty: it did not say
    described: bool = False  # that sign-in's own description was read: what is below is known, not assumed
    # the sign-in names itself by another address *on the same host* as that one (Strava: pointed to at
    # www.strava.com/mcp-issuer, calls itself www.strava.com)
    misnamed: bool = False


async def _sign_in_facts(server_url: str) -> SignInFacts:
    """Asked the way the SDK's own discovery asks. Anything it cannot find out stays at its default."""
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
            return SignInFacts()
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
                misnamed = same_host and str(described["issuer"]).rstrip("/") != expected.rstrip("/")
                return SignInFacts(issuer=expected, described=True, misnamed=misnamed)
        return SignInFacts(issuer=expected)  # its description did not answer: asked again soon


async def sign_in_facts(server_url: str) -> SignInFacts:
    """The check above, remembered: a day for an answer, five minutes for a failure to get one."""
    import time

    now = time.monotonic()
    seen = _issuer_seen.get(server_url)
    if seen and seen[0] > now:
        return seen[1]
    try:
        found = await _sign_in_facts(server_url)
        keep = ISSUER_KEEP if found.described else ISSUER_RETRY
    except Exception:  # noqa: BLE001  a check that breaks must not break the sign-in: the SDK then decides alone
        log.warning("could not check how %s names its sign-in", server_url, exc_info=True)
        found, keep = SignInFacts(), ISSUER_RETRY
    _issuer_seen[server_url] = (now + keep, found)
    return found


def oauth_app(
    directory: str | Path,
    redirect_uri: str | None = None,
    secret: str | None = None,
    file: ConnectorFile | None = None,
    leaving: Callable[[str], Connector | None] | None = None,
) -> Any:
    """The MCP SDK's OAuth client over the store both services share. The web gateway gives the address the browser
    comes back to; the connectors service gives none, since it only uses and refreshes what is stored. `file` is
    where a connector's own registered app is read from, each time it is needed; `leaving` is asked first, for a
    connector the file no longer has, whose sign-in is being taken back with the app it was made as. Imported here, not at the top: a
    module's image has the SDK without `mcp`."""
    from mcp.client.oauth import (
        AuthorizationServerMetadata,
        FileOAuthStore,
        OAuthApp,
        RegisteredClient,
        ServerSettings,
    )

    from .connector_adapters import adapter
    from .connector_catalog import known_at

    def own_app(server_url: str) -> Connector | None:
        if leaving is not None and (gone := leaving(server_url)) is not None:
            return gone if gone.client_id else None
        if file is None:
            return None
        return next((c for c in file.read().values() if c.url == server_url and c.client_id), None)

    async def settings(ctx: Any) -> Any:
        """Three things about a real service's sign-in that the SDK has to be told:

        it does not say it takes PKCE: signed in with PKCE anyway, for every server. One that lists its methods
        and leaves S256 out is still refused.

        it names itself by another address than the one its server points to: let through when both are on the
        same host (whoever answers there wrote both), or when the catalog says so for that service. A sign-in that
        names itself on a different host is still refused: that is what the check is for.

        it lets no app register itself: the sign-in is made as the app Hansen registered there by hand, when the
        connector has one. The SDK sends that app's secret only to the sign-in the server points to."""
        listed = known_at(ctx.server_url)
        app = own_app(ctx.server_url)
        if (through := adapter(listed.adapter) if listed else None) is not None:
            # reached by its ordinary API: there is nothing to discover, so the SDK is told where it signs in
            if app is None:
                return ServerSettings(issuer=through.issuer)
            described = AuthorizationServerMetadata(
                issuer=through.issuer,
                authorization_endpoint=through.authorize,
                token_endpoint=through.token,
                code_challenge_methods_supported=("S256",),
                token_endpoint_auth_methods_supported=(through.secret_in,),
            )
            return ServerSettings(
                client=RegisteredClient(
                    issuer=through.issuer,
                    client_id=app.client_id,
                    client_secret=app.client_secret or None,
                    token_endpoint_auth_method=through.secret_in,
                    metadata=described,
                ),
                scopes=(through.scope,),
                authorization_params={"resource": None, **through.params},
            )
        facts = await sign_in_facts(ctx.server_url)
        client = None
        if app is not None:
            at = urlsplit(ctx.server_url)
            client = RegisteredClient(
                issuer=facts.issuer or f"{at.scheme}://{at.netloc}",
                client_id=app.client_id,
                client_secret=app.client_secret or None,
            )
        return ServerSettings(
            client=client,
            skip_issuer_metadata_validation=bool(listed and listed.lenient_issuer) or facts.misnamed,
            assume_pkce_support=True,
        )

    def http() -> Any:
        """The client the SDK asks with, plus one thing: what a sign-in said when it refused. The SDK reports only
        the status, and a service that does not answer in OAuth's own words (Strava) says why nowhere else. A
        refusal's body names a field, never a token."""
        import httpx2

        async def refused(response: Any) -> None:
            if response.status_code < 400 or response.request.method != "POST":
                return
            try:
                size = int(response.headers.get("content-length", ""))
            except ValueError:
                size = -1
            said = "(an answer of no stated length, not read)"
            if 0 <= size <= REFUSAL_MAX:  # a server chose this address: only a short answer is read here
                await response.aread()
                said = " ".join(response.text.split())[:300]
            log.info("sign-in: %s answered %s: %s", response.request.url.host, response.status_code, said)

        return httpx2.AsyncClient(event_hooks={"response": [refused]})

    return OAuthApp(
        "mycelium",
        store=FileOAuthStore(directory, encryption_key=secret or None),
        redirect_uri=redirect_uri,
        server_settings=settings,
        http_client_factory=http,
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
    own_app: bool = False  # it signs in as an app Hansen registered by hand (never its id or secret here)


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
