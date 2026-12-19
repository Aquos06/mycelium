"""Model keys from the settings page: the file (mycelium_sdk.keys), the gateway that reads it, the web
gateway that writes it. A key is never on the bus and never in a reply."""

import json
import stat

import pytest
from fastapi.testclient import TestClient

from gateway.schemas import GatewayConfig
from gateway.service import GatewayService
from mycelium_sdk import InMemoryBus, InMemoryKV
from mycelium_sdk.keys import KeyFile, KeyFileError, clean_key
from web.api.server import create_app
from web.service import WebGateway
from web.settings import WebSettings

API = "/api/v1"
SECRET = "sk-ant-test-0123456789"

CONFIG = {
    "planner": {
        "active": "claude",
        "claude": {"kind": "claude", "model": "claude-sonnet-5-5"},
        "openai": {"kind": "openai", "model": "gpt-5-mini"},
        "local": {"kind": "ollama", "model": "qwen2.5:14b"},
    }
}

# ---- the file --------------------------------------------------------------------------------------


def test_the_file_keeps_keys_by_name_and_only_its_owner_can_read_it(tmp_path):
    keys = KeyFile(tmp_path / "deep" / "keys.json")
    assert keys.read() == {}  # no file yet is no keys
    keys.set("ANTHROPIC_API_KEY", f"  {SECRET}\n")  # a paste with a line break
    keys.set("OPENAI_API_KEY", "sk-o")
    assert keys.read() == {"ANTHROPIC_API_KEY": SECRET, "OPENAI_API_KEY": "sk-o"}
    assert stat.S_IMODE(keys.path.stat().st_mode) == 0o600
    assert keys.remove("OPENAI_API_KEY") is True and keys.remove("OPENAI_API_KEY") is False
    assert keys.read() == {"ANTHROPIC_API_KEY": SECRET}
    assert not list(tmp_path.glob("deep/*.tmp"))


@pytest.mark.parametrize("content", [b"{not json", b'{"keys": {"A": 1}}', b"\xff\xfe\x00"])
def test_a_file_that_is_not_ours_reads_as_no_keys_and_is_never_written_over(tmp_path, content):
    path = tmp_path / "keys.json"
    path.write_bytes(content)
    keys = KeyFile(path)
    assert keys.read() == {}  # the gateway keeps running on the environment's keys
    for change in (lambda: keys.set("OPENAI_API_KEY", "k"), lambda: keys.remove("A"), keys.load):
        with pytest.raises(KeyFileError) as e:
            change()
        assert "not json" not in str(e.value)
    assert path.read_bytes() == content  # saving one key must not erase what the file held


def test_a_keys_path_that_cannot_be_read_does_not_stop_the_gateway(tmp_path):
    (tmp_path / "keys.json").mkdir()  # a directory where the file should be
    svc = _gateway(InMemoryBus(), KeyFile(tmp_path / "keys.json"), env={"ANTHROPIC_API_KEY": "from-env"})
    assert svc.providers[("planner", "claude")].api_key == "from-env"


@pytest.mark.parametrize("value", ["", "   ", "two words", "line\nbreak", "ключ", "x" * 513])
def test_a_value_that_cannot_be_a_key_is_refused_without_repeating_it(value):
    with pytest.raises(ValueError) as e:
        clean_key(value)
    assert not value.strip() or value not in str(e.value)


@pytest.mark.parametrize("name", ["PATH=x", "1KEY", "", "A" * 65, "MY KEY", "a.b"])
def test_the_file_takes_only_an_environment_variable_name(tmp_path, name):
    with pytest.raises(ValueError):
        KeyFile(tmp_path / "keys.json").set(name, "k")


# ---- the gateway reads it ---------------------------------------------------------------------------


def _gateway(bus, keys, env=None):
    return GatewayService(bus, GatewayConfig.model_validate(CONFIG), InMemoryKV(), env=env or {}, keys=keys)


async def test_the_gateway_uses_a_stored_key_over_the_environments_and_says_where_each_came_from(tmp_path):
    keys = KeyFile(tmp_path / "keys.json")
    keys.set("ANTHROPIC_API_KEY", SECRET)
    svc = _gateway(InMemoryBus(), keys, env={"ANTHROPIC_API_KEY": "from-env", "OPENAI_API_KEY": "env-o"})
    assert svc.providers[("planner", "claude")].api_key == SECRET
    reply = await svc.describe({})
    p = reply.slots["planner"].providers
    assert (p["claude"].key_state, p["claude"].key_source) == ("ok", "settings")
    assert (p["openai"].key_state, p["openai"].key_source) == ("ok", "env")
    assert (p["local"].key_state, p["local"].key_source) == ("not-needed", None)
    assert SECRET not in reply.model_dump_json() and "from-env" not in reply.model_dump_json()


async def test_reload_reads_the_file_again_and_rebuilds_the_providers(tmp_path):
    bus, keys = InMemoryBus(), KeyFile(tmp_path / "keys.json")
    svc = _gateway(bus, keys)
    await svc.start()
    assert svc.providers[("planner", "claude")].api_key is None
    keys.set("ANTHROPIC_API_KEY", SECRET)
    reply = await bus.request("rpc.llm.keys.reload", {})
    assert reply["ok"] and reply["slots"]["planner"]["providers"]["claude"]["key_source"] == "settings"
    assert svc.providers[("planner", "claude")].api_key == SECRET
    assert SECRET not in json.dumps(reply)
    keys.remove("ANTHROPIC_API_KEY")
    reply = await bus.request("rpc.llm.keys.reload", {})
    claude = reply["slots"]["planner"]["providers"]["claude"]
    assert claude["key_state"] == "missing" and claude["key_source"] is None
    assert svc.providers[("planner", "claude")].api_key is None


async def test_reload_rebuilds_only_the_provider_whose_key_changed(tmp_path):
    keys = KeyFile(tmp_path / "keys.json")
    svc = _gateway(InMemoryBus(), keys, env={"OPENAI_API_KEY": "env-o"})
    claude, openai, local = (svc.providers[("planner", n)] for n in ("claude", "openai", "local"))
    keys.set("ANTHROPIC_API_KEY", SECRET)
    await svc.reload({})
    assert svc.providers[("planner", "claude")] is not claude
    assert svc.providers[("planner", "openai")] is openai and svc.providers[("planner", "local")] is local
    await svc.reload({})  # nothing changed: nothing rebuilt
    assert svc.providers[("planner", "claude")].api_key == SECRET
    assert svc.providers[("planner", "openai")] is openai


async def test_a_local_kind_that_names_a_key_reports_where_it_came_from(tmp_path):
    keys = KeyFile(tmp_path / "keys.json")
    keys.set("my_proxy_key", "k")  # providers.yaml may name any environment variable
    cfg = GatewayConfig.model_validate(
        {"planner": {"active": "v", "v": {"kind": "vllm", "model": "m", "key_env": "my_proxy_key"}}}
    )
    svc = GatewayService(InMemoryBus(), cfg, InMemoryKV(), env={}, keys=keys)
    p = (await svc.describe({})).slots["planner"].providers["v"]
    assert (p.key_state, p.key_source) == ("not-needed", "settings")


async def test_a_provider_handed_in_is_never_rebuilt(tmp_path):
    fake = object()
    svc = GatewayService(
        InMemoryBus(),
        GatewayConfig.model_validate(CONFIG),
        InMemoryKV(),
        providers={("planner", "claude"): fake},
        env={},
        keys=KeyFile(tmp_path / "keys.json"),
    )
    await svc.reload({})
    assert svc.providers[("planner", "claude")] is fake


# ---- the web gateway writes it ------------------------------------------------------------------------


class RecordingBus(InMemoryBus):
    """Keeps every request and its reply too, which InMemoryBus does not."""

    def __init__(self) -> None:
        super().__init__()
        self.seen: list[tuple[str, dict, dict]] = []

    async def request(self, subject, data, timeout=2.0):
        reply = await super().request(subject, data, timeout)
        self.seen.append((subject, dict(data), reply))
        return reply


class Stack:
    """The app over an in-memory bus with a real model gateway on it, sharing one keys file."""

    def __init__(self, tmp_path, with_file=True, with_gateway=True, env=None):
        self.bus = RecordingBus()
        self.keys = KeyFile(tmp_path / "keys.json")
        self.llm = _gateway(self.bus, self.keys, env)
        self.with_gateway = with_gateway
        self.web = WebGateway(self.bus, rpc_timeout=0.2, keys=self.keys if with_file else None)

    def __enter__(self):
        self.client = TestClient(create_app(self.web, WebSettings.model_validate({}))).__enter__()
        if self.with_gateway:
            self.client.portal.call(self.llm.start)
        return self

    def __exit__(self, *exc):
        return self.client.__exit__(*exc)


def test_put_keys_stores_the_key_and_the_gateway_uses_it_at_once(tmp_path):
    with Stack(tmp_path) as s:
        r = s.client.put(f"{API}/keys/ANTHROPIC_API_KEY", json={"value": SECRET})
        assert r.status_code == 200
        assert r.json() == {"ok": True, "env": "ANTHROPIC_API_KEY", "state": "ok", "source": "settings"}
        assert s.keys.read() == {"ANTHROPIC_API_KEY": SECRET}
        assert s.llm.providers[("planner", "claude")].api_key == SECRET
        assert [subject for subject, _, _ in s.bus.seen] == ["rpc.llm.config", "rpc.llm.keys.reload"]
        assert SECRET not in json.dumps(s.bus.seen) + json.dumps(s.bus.published)  # the bus never carried it


def test_delete_keys_forgets_it_and_the_environments_key_is_used_again(tmp_path):
    with Stack(tmp_path, env={"ANTHROPIC_API_KEY": "from-env"}) as s:
        s.client.put(f"{API}/keys/ANTHROPIC_API_KEY", json={"value": SECRET})
        r = s.client.delete(f"{API}/keys/ANTHROPIC_API_KEY")
        assert r.status_code == 200 and r.json()["state"] == "ok" and r.json()["source"] == "env"
        assert s.keys.read() == {} and s.llm.providers[("planner", "claude")].api_key == "from-env"
        r = s.client.delete(f"{API}/keys/ANTHROPIC_API_KEY")
        assert r.status_code == 404 and "was not set from the settings page" in r.json()["error"]


def test_put_keys_refuses_a_name_no_provider_reads(tmp_path):
    with Stack(tmp_path) as s:
        for name in ("PATH", "NATS_URL", "GROQ_API_KEY"):  # groq is a kind, but not in this providers.yaml
            r = s.client.put(f"{API}/keys/{name}", json={"value": "x"})
            assert r.status_code == 404 and name in r.json()["error"]
        assert s.keys.read() == {}


def test_put_keys_refuses_a_bad_value_and_never_echoes_it(tmp_path):
    with Stack(tmp_path) as s:
        for body in ({"value": ""}, {"value": "two words here"}, {"value": "x" * 600}, {}, {"value": "k", "extra": 1}):
            r = s.client.put(f"{API}/keys/ANTHROPIC_API_KEY", json=body)
            assert r.status_code == 422 and r.json()["ok"] is False
            assert "two words here" not in r.text
        assert s.keys.read() == {}


def test_without_a_keys_file_the_endpoints_say_to_use_the_env_file(tmp_path):
    with Stack(tmp_path, with_file=False) as s:
        r = s.client.put(f"{API}/keys/ANTHROPIC_API_KEY", json={"value": SECRET})
        assert r.status_code == 400 and "WEB_KEYS_FILE" in r.json()["error"]
        assert s.client.delete(f"{API}/keys/ANTHROPIC_API_KEY").status_code == 400


def test_when_the_model_gateway_is_silent_nothing_is_stored(tmp_path):
    with Stack(tmp_path, with_gateway=False) as s:
        r = s.client.put(f"{API}/keys/ANTHROPIC_API_KEY", json={"value": SECRET})
        assert r.status_code == 504 and SECRET not in r.text
        assert s.keys.read() == {}


def test_when_the_reload_goes_unanswered_the_file_is_put_back_and_the_same_thing_can_be_tried_again(tmp_path):
    with Stack(tmp_path, env={"OPENAI_API_KEY": "env-o"}) as s:
        s.client.put(f"{API}/keys/OPENAI_API_KEY", json={"value": "first"})

        async def describe_only(msg):  # a gateway that answers rpc.llm.config and then goes away
            await msg.respond({"ok": True, **(await s.llm.describe({})).model_dump(mode="json")})

        s.bus._subs.clear()
        s.client.portal.call(s.bus.subscribe, "rpc.llm.config", describe_only)
        r = s.client.put(f"{API}/keys/ANTHROPIC_API_KEY", json={"value": SECRET})
        assert r.status_code == 504 and s.keys.read() == {"OPENAI_API_KEY": "first"}
        r = s.client.delete(f"{API}/keys/OPENAI_API_KEY")
        assert r.status_code == 504 and s.keys.read() == {"OPENAI_API_KEY": "first"}  # still there to remove later


def test_a_keys_file_that_cannot_be_used_is_a_clean_refusal(tmp_path):
    with Stack(tmp_path) as s:
        s.keys.path.write_text("{not json")
        r = s.client.put(f"{API}/keys/ANTHROPIC_API_KEY", json={"value": SECRET})
        assert r.status_code == 500 and "keys file" in r.json()["error"] and SECRET not in r.text
        assert s.client.delete(f"{API}/keys/ANTHROPIC_API_KEY").status_code == 500
        assert s.keys.path.read_text() == "{not json"


def test_the_keys_endpoints_are_behind_the_token(tmp_path):
    bus = InMemoryBus()
    web = WebGateway(bus, keys=KeyFile(tmp_path / "keys.json"))
    with TestClient(create_app(web, WebSettings.model_validate({"WEB_TOKEN": "t0ken"}))) as client:
        assert client.put(f"{API}/keys/ANTHROPIC_API_KEY", json={"value": SECRET}).status_code == 401
        assert client.delete(f"{API}/keys/ANTHROPIC_API_KEY").status_code == 401


def test_settings_take_the_keys_file_and_empty_means_none():
    assert WebSettings.model_validate({"WEB_KEYS_FILE": ""}).keys_file is None
    assert str(WebSettings.model_validate({"WEB_KEYS_FILE": "/srv/keys/keys.json"}).keys_file) == "/srv/keys/keys.json"
