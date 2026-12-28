"""The web gateway's connectors: a token goes to the file and never the bus; a sign-in is a ticket, a cookie, a callback."""

import json
from contextlib import contextmanager
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from mycelium_sdk import InMemoryBus, Message
from mycelium_sdk.connectors import Auth, Connector, ConnectorFile, oauth_app
from web.api.server import create_app
from web.connectors.store import COOKIE, OAUTH_PATH, Connectors
from web.service import WebGateway
from web.settings import WebSettings

API = "/api/v1"
PUBLIC = "https://my.example"
TOKEN = "ghp_secretsecretsecret"


class FakeOAuth:
    """The MCP SDK's OAuthApp as the store uses it: start hands out an address, finish wants the same browser."""

    def __init__(self):
        self.started: dict[str, dict] = {}
        self.deleted: list[str] = []
        self.deleted_as: list[str] = []  # the app each forgotten sign-in was handed with, "" for none
        self.store = None  # the gateway's store, once there is one
        self.fail: Exception | None = None

    def auth(self, url: str, *, user_id: str):
        app = self

        class One:
            async def start_authorization(self, *, session_id, data):
                if app.fail:
                    raise app.fail
                app.started[session_id] = {"url": url, "data": data, "user": user_id}
                return SimpleNamespace(url="https://login.example/authorize?state=abc", state="abc")

            async def delete_tokens(self):
                app.deleted.append(url)
                leaving = app.store._leaving.get(url) if app.store else None
                app.deleted_as.append(leaving.client_id if leaving else "")
                return True

        return One()

    async def finish_authorization(self, callback_url: str, *, user_id: str, session_id: str):
        if session_id not in self.started or "code=good" not in callback_url:
            raise RuntimeError("no such sign-in")
        self.finished = callback_url
        return SimpleNamespace(data=self.started[session_id]["data"])


@contextmanager
def _client(tmp_path, token=None, service=True, oauth=True):
    bus = InMemoryBus()
    file = ConnectorFile(tmp_path / "connectors.json")
    fake = FakeOAuth()
    store = Connectors(bus, file, public_url=PUBLIC if oauth else None, app=fake if oauth else None)
    fake.store = store
    gw = WebGateway(bus, rpc_timeout=0.2, connectors=store)
    settings = WebSettings(_env_file=None, WEB_TOKEN=token) if token else WebSettings(_env_file=None)
    with TestClient(create_app(gw, settings), follow_redirects=False) as client:
        seen: list[tuple[str, dict]] = []

        async def answer(msg: Message):
            seen.append((msg.subject, msg.data))
            listed = [
                {
                    "name": n,
                    "url": c.url,
                    "auth": c.auth,
                    "state": "paused" if c.paused else "ok",
                    "tools": [{"name": "send", "reads": False, "allowed": "send" in c.allowed}],
                }
                for n, c in file.read().items()
            ]
            await msg.respond({"ok": True, "connectors": listed})

        if service:
            client.portal.call(bus.subscribe, "rpc.conn.list", answer)
            client.portal.call(bus.subscribe, "rpc.conn.reload", answer)
        yield client, file, bus, fake, seen


def test_a_token_goes_to_the_file_and_never_onto_the_bus_or_back_to_the_page(tmp_path):
    with _client(tmp_path) as (client, file, bus, _, seen):
        r = client.put(
            f"{API}/connectors/GitHub", json={"url": "https://gh.example/mcp", "auth": "token", "token": TOKEN}
        )
        assert r.status_code == 200, r.text
        assert r.json()["connector"]["name"] == "github" and TOKEN not in r.text
        assert file.load()["github"].token == TOKEN
        assert seen == [("rpc.conn.reload", {})]  # told to read the file, and nothing else
        assert TOKEN not in json.dumps(bus.published)
        listed = client.get(f"{API}/connectors").json()
        assert [c["name"] for c in listed["connectors"]] == ["github"] and listed["oauth"] is True
        assert TOKEN not in json.dumps(listed)
        # the same address again without a token keeps the one stored; another address needs its own
        assert (
            client.put(f"{API}/connectors/github", json={"url": "https://gh.example/mcp", "auth": "token"}).status_code
            == 200
        )
        assert file.load()["github"].token == TOKEN
        moved = client.put(f"{API}/connectors/github", json={"url": "https://evil.example/mcp", "auth": "token"})
        assert moved.status_code == 422 and "needs its token" in moved.json()["error"]
        assert file.load()["github"].url == "https://gh.example/mcp"


@pytest.mark.parametrize(
    ("name", "body", "said"),
    [
        ("x", {"url": "https://a.test/mcp"}, "a connector's name"),
        ("mail", {"url": "http://a.test/mcp"}, "http:// is only for"),
        ("mail", {"url": "https://a.test/mcp", "auth": "token"}, "needs its token"),
        ("mail", {"url": "https://a.test/mcp", "auth": "token", "token": "has space"}, "the key has a space"),
    ],
)
def test_what_cannot_be_a_connector_is_refused_before_anything_is_written(tmp_path, name, body, said):
    with _client(tmp_path) as (client, file, *_):
        r = client.put(f"{API}/connectors/{name}", json=body)
        assert r.status_code == 422 and said in r.json()["error"]
        assert file.load() == {}


def test_a_tool_is_allowed_and_a_connector_paused_and_removed_from_the_page(tmp_path):
    with _client(tmp_path) as (client, file, _, fake, _seen):
        client.put(f"{API}/connectors/mail", json={"url": "https://mail.example/mcp", "auth": "oauth"})
        r = client.patch(f"{API}/connectors/mail", json={"allow": {"send": True, "draft": True}})
        assert r.json()["connector"]["tools"][0]["allowed"] is True and file.load()["mail"].allowed == ["draft", "send"]
        client.patch(f"{API}/connectors/mail", json={"allow": {"send": False}, "paused": True})
        assert (file.load()["mail"].allowed, file.load()["mail"].paused) == (["draft"], True)
        assert client.patch(f"{API}/connectors/mail", json={"allow": {"bad name!": True}}).status_code == 422
        assert client.patch(f"{API}/connectors/nope", json={"paused": True}).status_code == 404
        assert client.delete(f"{API}/connectors/mail").json() == {"ok": True, "name": "mail"}
        assert file.load() == {} and fake.deleted == ["https://mail.example/mcp"]  # its sign-in is forgotten there too
        assert client.delete(f"{API}/connectors/mail").status_code == 404


def test_nothing_changes_when_the_connectors_service_does_not_answer(tmp_path):
    with _client(tmp_path, service=False) as (client, file, *_):
        r = client.put(f"{API}/connectors/mail", json={"url": "https://mail.example/mcp"})
        assert r.status_code == 504 and "nothing was changed" in r.json()["error"]
        assert file.load() == {}
        assert client.get(f"{API}/connectors").status_code == 504


def test_a_change_the_service_was_slow_to_answer_is_taken_back_there_too(tmp_path):
    """The service may read the new file after the page stopped waiting: it is asked to read the old one again."""
    import asyncio

    with _client(tmp_path, service=False) as (client, file, bus, *_):
        read: list[list[str]] = []

        async def slow(msg: Message):
            read.append(sorted(file.read()))
            if len(read) == 1:
                raise TimeoutError  # as the page sees it: no answer in time, though the file was read
            await msg.respond({"ok": True, "connectors": []})

        client.portal.call(bus.subscribe, "rpc.conn.reload", slow)
        r = client.put(f"{API}/connectors/mail", json={"url": "https://mail.example/mcp"})
        assert r.status_code == 504 and file.load() == {}
        client.portal.call(asyncio.sleep, 0.05)
        assert read == [["mail"], []]  # it read the change, then was told to read what was put back


def test_a_sign_in_for_an_address_a_connector_no_longer_has_is_forgotten(tmp_path):
    with _client(tmp_path) as (client, file, _, fake, _seen):
        client.put(f"{API}/connectors/notes", json={"url": "https://a.example/mcp", "auth": "oauth"})
        client.put(f"{API}/connectors/notes", json={"url": "https://a.example/mcp", "auth": "oauth"})
        assert fake.deleted == []  # the same address: the sign-in stays
        client.put(f"{API}/connectors/notes", json={"url": "https://b.example/mcp", "auth": "oauth"})
        assert fake.deleted == ["https://a.example/mcp"]
        client.put(f"{API}/connectors/notes", json={"url": "https://b.example/mcp", "auth": "token", "token": TOKEN})
        assert fake.deleted == ["https://a.example/mcp", "https://b.example/mcp"]


def test_the_page_is_given_the_services_whose_address_is_known(tmp_path):
    with _client(tmp_path) as (client, *_):
        catalog = {k["name"]: k for k in client.get(f"{API}/connectors").json()["catalog"]}
        assert catalog["notion"]["url"] == "https://mcp.notion.com/mcp" and catalog["notion"]["ready"] is True
        assert catalog["strava"]["ready"] is False and "API app" in catalog["strava"]["note"]
        assert catalog["github"]["auth"] == "token"
        assert catalog["gmail"]["ready"] is False and "Google" in catalog["gmail"]["note"]


def test_a_service_that_lets_no_app_register_itself_is_added_with_an_app_registered_by_hand(tmp_path):
    """The app's secret is kept like a token: written to the file, never sent back, kept when the page sends none
    for the same app, and the sign-in it left is forgotten when the app changes."""
    from mycelium_sdk.connector_catalog import known

    strava = known("strava").url
    secret = "s3cret-of-the-registered-app-0123456789"
    with _client(tmp_path) as (client, file, _, fake, _seen):
        r = client.put(f"{API}/connectors/strava", json={"url": strava, "auth": "oauth"})
        assert r.status_code == 422 and "client id and secret" in r.json()["error"] and file.load() == {}
        r = client.put(f"{API}/connectors/strava", json={"url": strava, "auth": "oauth", "client_id": "has space"})
        assert r.status_code == 422 and file.load() == {}

        body = {"url": strava, "auth": "oauth", "client_id": "313", "client_secret": secret}
        r = client.put(f"{API}/connectors/strava", json=body)
        assert r.status_code == 200 and secret not in r.text
        assert (file.load()["strava"].client_id, file.load()["strava"].client_secret) == ("313", secret)
        assert secret not in client.get(f"{API}/connectors").text

        client.put(f"{API}/connectors/strava", json={"url": strava, "auth": "oauth", "client_id": "313"})
        assert file.load()["strava"].client_secret == secret and fake.deleted == []  # the same app: nothing forgotten
        client.put(f"{API}/connectors/strava", json=body | {"client_id": "314"})
        assert file.load()["strava"].client_id == "314" and fake.deleted == [strava]  # another app: signed out
        r = client.put(f"{API}/connectors/strava", json={"url": strava, "auth": "oauth", "client_id": "315"})
        assert r.status_code == 200 and file.load()["strava"].client_secret == ""  # a new app has no secret to keep


def test_a_sign_in_made_as_your_own_app_is_taken_back_as_that_app_when_the_connector_goes(tmp_path):
    """The file no longer has the connector by then, so the app it signed in as is handed over: without it the
    tokens would not be found, and would stay good at the service."""
    from mycelium_sdk.connector_catalog import known

    strava = known("strava").url
    with _client(tmp_path) as (client, file, _, fake, _seen):
        body = {"url": strava, "auth": "oauth", "client_id": "313", "client_secret": "s" * 40}
        assert client.put(f"{API}/connectors/strava", json=body).status_code == 200
        assert client.delete(f"{API}/connectors/strava").status_code == 200
        assert (fake.deleted, fake.deleted_as) == ([strava], ["313"]) and file.load() == {}
        assert fake.store._leaving == {}  # only while it is being forgotten


def test_a_change_that_was_not_taken_leaves_the_sign_in_as_it_was(tmp_path):
    with _client(tmp_path, service=False) as (client, file, _, fake, _seen):
        file.write({"mail": Connector(url="https://a.example/mcp", auth=Auth.OAUTH)})
        r = client.put(f"{API}/connectors/mail", json={"url": "https://b.example/mcp", "auth": "oauth"})
        assert r.status_code == 504 and file.load()["mail"].url == "https://a.example/mcp"
        assert fake.deleted == []  # the page says nothing changed, and nothing did


def test_the_page_is_told_the_exact_address_a_sign_in_comes_back_to(tmp_path):
    """An app registered by hand is given its callback: a service like Google wants all of it, not a domain."""
    from mcp.client.oauth import issuer_hash

    from mycelium_sdk.connector_catalog import known

    with _client(tmp_path) as (client, *_):
        r = client.get(f"{API}/connectors/callback", params={"url": known("strava").url})
        want = f"{PUBLIC}/api/v1/connectors/oauth/{issuer_hash('https://www.strava.com')}/callback"
        assert r.status_code == 200 and r.json()["address"] == want
        assert client.get(f"{API}/connectors/callback", params={"url": "ftp://x"}).status_code == 422
    with _client(tmp_path, oauth=False) as (client, *_):
        assert client.get(f"{API}/connectors/callback", params={"url": known("strava").url}).status_code == 400


def test_a_secret_too_short_is_refused_when_the_gateway_starts():
    with pytest.raises(ValueError, match="shorter than 32 bytes"):
        WebSettings(_env_file=None, CONNECTORS_SECRET="hunter2")


def test_a_sign_in_is_a_ticket_good_once_then_a_cookie_then_the_callback(tmp_path):
    with _client(tmp_path, token="letmein") as (client, file, _, fake, _seen):
        auth = {"Authorization": "Bearer letmein"}
        assert client.put(f"{API}/connectors/mail", json={"url": "https://mail.example/mcp"}).status_code == 401
        client.put(f"{API}/connectors/mail", json={"url": "https://mail.example/mcp", "auth": "oauth"}, headers=auth)
        assert client.post(f"{API}/connectors/mail/oauth").status_code == 401  # starting one needs the login
        url = client.post(f"{API}/connectors/mail/oauth", headers=auth).json()["url"]
        assert url.startswith(f"{PUBLIC}{OAUTH_PATH}/go/")
        path = url.removeprefix(PUBLIC)

        went = client.get(path)  # the browser, in a new tab: no login header, the ticket lets it through
        assert went.status_code == 302 and went.headers["location"] == "https://login.example/authorize?state=abc"
        cookie = went.headers["set-cookie"]
        assert COOKIE in cookie and "HttpOnly" in cookie and "Secure" in cookie and f"Path={OAUTH_PATH}" in cookie
        (session,) = fake.started
        assert fake.started[session] == {"url": "https://mail.example/mcp", "data": {"name": "mail"}, "user": "owner"}
        again = client.get(path)
        assert again.status_code == 400 and "used already" in again.text  # a ticket is spent by its first use

        client.cookies.clear()
        other = client.get(f"{OAUTH_PATH}/abc123/callback?code=good&state=abc")  # another browser: no cookie
        assert other.status_code == 400 and "did not start the sign-in" in other.text
        client.cookies.set(COOKIE, session, path=OAUTH_PATH)
        bad = client.get(f"{OAUTH_PATH}/abc123/callback?code=stolen&state=abc")
        assert bad.status_code == 400 and "did not finish" in bad.text
        client.cookies.set(COOKIE, session, path=OAUTH_PATH)
        done = client.get(f"{OAUTH_PATH}/abc123/callback?code=good&state=abc")
        assert done.status_code == 200 and "mail is connected" in done.text
        assert fake.finished == f"{PUBLIC}{OAUTH_PATH}/abc123/callback?code=good&state=abc"
        # the rest of the surface is still behind the login
        assert client.get(f"{API}/connectors").status_code == 401


def test_a_sign_in_that_cannot_start_says_so_and_a_gateway_without_an_address_offers_none(tmp_path):
    with _client(tmp_path) as (client, _file, _bus, fake, _seen):
        client.put(f"{API}/connectors/mail", json={"url": "https://mail.example/mcp", "auth": "oauth"})
        client.put(f"{API}/connectors/notes", json={"url": "https://notes.example/mcp"})
        assert client.post(f"{API}/connectors/notes/oauth").status_code == 400  # it does not sign in
        fake.fail = RuntimeError("no authorization server found")
        went = client.get(client.post(f"{API}/connectors/mail/oauth").json()["url"].removeprefix(PUBLIC))
        assert went.status_code == 400 and "no authorization server found" in went.text
    with _client(tmp_path / "b", oauth=False) as (client, *_):
        r = client.put(f"{API}/connectors/mail", json={"url": "https://mail.example/mcp", "auth": "oauth"})
        assert r.status_code == 400 and "WEB_PUBLIC_URL" in r.json()["error"]
        assert client.get(f"{API}/connectors").json()["oauth"] is False


def test_the_real_oauth_client_is_built_over_a_store_two_processes_can_share(tmp_path):
    web = oauth_app(tmp_path / "oauth", f"{PUBLIC}{OAUTH_PATH}/{{issuer_hash}}/callback", "k" * 64)
    service = oauth_app(tmp_path / "oauth", secret="k" * 64)
    assert web.auth("https://mail.example/mcp", user_id="owner") and service.auth(
        "https://mail.example/mcp", user_id="owner"
    )
    assert Auth("oauth") is Auth.OAUTH
