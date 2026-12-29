"""scripts/gen_env.py: .env.example -> .env with every secret generated, and the stack's refusals that go with it."""

import stat

import gen_env
import pytest

from mycelium_sdk import ServiceSettings

EXAMPLE = """# a comment
STACK=mycelium
POSTGRES_PASSWORD=change-me
NATS_CORE_PASSWORD=change-me
NATS_MODULE_PASSWORD=module
NATS_PAGES_PASSWORD=pages
ANTHROPIC_API_KEY=
HOST_UID=1000
HOST_GID=1000
WEB_TOKEN=
WEB_ALLOW_OPEN=false
CONNECTORS_SECRET=
"""


def _env(text: str) -> dict[str, str]:
    return dict(line.split("=", 1) for line in text.splitlines() if "=" in line and not line.startswith("#"))


def test_fill_generates_every_secret_and_touches_nothing_else():
    text, made = gen_env.fill(EXAMPLE, uid=501, gid=20)
    env = _env(text)
    assert sorted(made) == sorted(gen_env.SECRETS)
    assert text.startswith("# a comment\nSTACK=mycelium\n")
    assert env["ANTHROPIC_API_KEY"] == "" and env["WEB_ALLOW_OPEN"] == "false"
    assert (env["HOST_UID"], env["HOST_GID"]) == ("501", "20")
    for name in gen_env.SECRETS:
        assert len(env[name]) >= 48 and env[name] != "change-me"
    assert len(env["CONNECTORS_SECRET"].encode()) >= 32  # what the web gateway and the connectors service ask for
    assert len({env[name] for name in gen_env.SECRETS}) == len(gen_env.SECRETS)  # no two alike
    assert _env(gen_env.fill(EXAMPLE)[0])["WEB_TOKEN"] != env["WEB_TOKEN"]  # and a new one every time


def test_the_repos_own_example_has_a_line_for_every_secret():
    text, made = gen_env.fill((gen_env.ROOT / ".env.example").read_text())
    assert sorted(made) == sorted(gen_env.SECRETS)
    assert "change-me" not in "".join(v for v in _env(text).values())


def test_main_writes_a_private_file_and_never_overwrites_one(tmp_path, capsys):
    example, out = tmp_path / ".env.example", tmp_path / ".env"
    example.write_text(EXAMPLE)
    assert gen_env.main(["--example", str(example), "--out", str(out)]) == 0
    assert stat.S_IMODE(out.stat().st_mode) == 0o600
    first = out.read_text()
    token = _env(first)["WEB_TOKEN"]
    assert token not in capsys.readouterr().out  # the names are printed, never a value
    assert gen_env.main(["--example", str(example), "--out", str(out)]) == 1 and out.read_text() == first
    assert gen_env.main(["--example", str(example), "--out", str(out), "--force"]) == 0 and out.read_text() != first


def test_main_refuses_an_example_that_lost_a_secret(tmp_path):
    example, out = tmp_path / ".env.example", tmp_path / ".env"
    example.write_text(EXAMPLE.replace("WEB_TOKEN=\n", ""))
    assert gen_env.main(["--example", str(example), "--out", str(out)]) == 1 and not out.exists()


def test_a_service_does_not_start_on_the_placeholder_bus_password():
    with pytest.raises(ValueError, match="placeholder"):
        ServiceSettings.model_validate({"NATS_URL": "nats://core:change-me@nats:4222"})
    assert ServiceSettings.model_validate({"NATS_URL": "nats://core:s3cret@nats:4222"}).nats_url.endswith("@nats:4222")
    assert (
        ServiceSettings.model_validate({}).nats_url == "nats://nats:4222"
    )  # no login in the URL: not this check's business
