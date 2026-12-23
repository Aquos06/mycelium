"""Coding agents in the supervisor: the recipes, what goes into an agent's container and what comes back out,
keys redacted, and the container's settings."""

import io
import json
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

from mycelium_sdk import InMemoryBus
from mycelium_sdk.keys import KeyFile
from supervisor.agents import SKIPPED_MAX, TOTAL_MAX, load_recipes, pack, redact, secrets, unpack
from supervisor.docker_ops import AgentResult
from supervisor.registry import MemoryRegistry
from supervisor.service import Supervisor
from tests.unit.test_supervisor import FakeDocker, RecordingClient, RecordingContainer, real_ops

AGENTS_DIR = Path(__file__).resolve().parents[2] / "services" / "supervisor" / "agent_images"
KEY = "sk-ant-api03-very-secret"


def tar_of(files: dict[str, str | bytes], links: dict[str, str] | None = None) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        for name, text in files.items():
            data = text.encode() if isinstance(text, str) else text
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
        for name, target in (links or {}).items():
            info = tarfile.TarInfo(name)
            info.type, info.linkname = tarfile.SYMTYPE, target
            tar.addfile(info)
    return buf.getvalue()


LEFT = tar_of(
    {
        "module/app/main.py": f"KEY = '{KEY}'\n",
        "module/tests/test_notes.py": "def test_x(): pass\n",
        "module/manifest.yaml": "purpose: x\n",
        "module/node_modules/x/index.js": "x",
        "module/.opencode/state.md": "x",
        "module/app/__pycache__/main.cpython-312.pyc": b"\x00",
        "module/app/big.py": "x" * 70_000,
        "module/app/blob.bin": b"\x00\x01",
        "PROMPT.md": "not the module",
    },
    links={"module/app/link.py": "/etc/hosts"},
)


class AgentDocker(FakeDocker):
    def __init__(self, result: AgentResult | None = None):
        super().__init__()
        self.result = result or AgentResult(exit_code=0, output=f"done; key was {KEY}", archive=LEFT)
        self.agent_runs: list[dict] = []

    def build_agent_image(self, name, context):
        self.calls.append(f"agent-image:{name}")
        self.built_from.append(context)
        return f"mycelium/coder-{name}:latest"

    def run_agent(self, image, work, env, timeout, memory_mb, cpus):
        self.agent_runs.append(
            {"image": image, "work": work, "env": env, "timeout": timeout, "memory_mb": memory_mb, "cpus": cpus}
        )
        return self.result


ENV = {
    "ANTHROPIC_API_KEY": KEY,
    "MODULE_TZ": "Asia/Taipei",
    "NATS_URL": "nats://nats:4222",
    "DATABASE_URL": "postgresql://mycelium:secret@postgres/mycelium",
}

VLLM = {"kind": "vllm", "protocol": "openai", "model": "/model", "endpoint": "http://192.168.0.107:8000/v1"}
CLAUDE = {
    "kind": "claude",
    "protocol": "anthropic",
    "model": "claude-sonnet-5-5",
    "key_env": "ANTHROPIC_API_KEY",
    "key_state": "ok",
}


def coder_slot(active="vllm", **providers):
    """rpc.llm.config as the gateway answers it, as far as the supervisor reads it."""
    return {
        "ok": True,
        "slots": {"coder": {"active": active, "providers": {"vllm": VLLM, "claude": CLAUDE, **providers}}},
    }


class GatewayBus(InMemoryBus):
    """A bus with a gateway on it: `gateway` is what rpc.llm.config answers now (None: nothing answers)."""

    def __init__(self, gateway: dict | None) -> None:
        super().__init__()
        self.gateway = gateway

    async def request(self, subject, data, timeout=2.0):
        if subject != "rpc.llm.config":
            return await super().request(subject, data, timeout)
        if self.gateway is None:
            raise TimeoutError("no responders for rpc.llm.config")
        return self.gateway


def make(tmp_path, env=None, docker=None, timeout=3600.0, gateway=..., keys=None):
    """A supervisor with a staged `notes`, and a gateway whose coder slot is on vLLM unless `gateway` says
    otherwise (None: no gateway answers)."""
    grown = tmp_path / "grown"
    (grown / ".git").mkdir(parents=True)
    staged = grown / ".staging" / "notes"
    (staged / "app").mkdir(parents=True)
    (staged / "app" / "main.py").write_text("print('hi')\n")
    (staged / "manifest.yaml").write_text("name: notes\n")
    (staged / "app" / "__pycache__").mkdir()
    (staged / "app" / "__pycache__" / "x.pyc").write_bytes(b"\x00")
    (tmp_path / "modules").mkdir()
    docker = docker or AgentDocker()
    sup = Supervisor(
        bus=GatewayBus(coder_slot() if gateway is ... else gateway),
        docker=docker,
        registry=MemoryRegistry(),
        modules_dir=tmp_path / "modules",
        sdk_dir=tmp_path,
        grown_dir=grown,
        agents=load_recipes(AGENTS_DIR / "agents.yaml"),
        agents_dir=AGENTS_DIR,
        agent_timeout=timeout,
        env=ENV if env is None else env,
        keys=keys,
    )
    return sup, docker


def test_every_agent_has_an_image_folder_and_a_start_script():
    recipes = load_recipes(AGENTS_DIR / "agents.yaml")
    assert set(recipes) == {"opencode", "codex", "aider", "claude_code"}
    for name in recipes:
        dockerfile = (AGENTS_DIR / name / "Dockerfile").read_text()
        assert "FROM ${BASE_IMAGE}" in dockerfile and "USER module" in dockerfile
        assert (AGENTS_DIR / name / "run.sh").read_text().startswith("#!/bin/sh")


def opencode_config(tmp_path: Path, **env: str) -> dict:
    """Run opencode's start script with a stand-in `opencode` on PATH; return the config it wrote."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "opencode").write_text("#!/bin/sh\nexit 0\n")
    (bin_dir / "opencode").chmod(0o755)
    home = tmp_path / "home"
    base = {"PATH": f"{bin_dir}:/usr/bin:/bin", "HOME": str(home), "MODEL_NAME": "/model", "MODEL_PROTOCOL": "openai"}
    base["PATH"] += ":" + str(Path(sys.executable).parent)  # python3 for the window lookup
    done = subprocess.run(
        ["sh", str(AGENTS_DIR / "opencode" / "run.sh")], env={**base, **env}, capture_output=True, text=True, timeout=30
    )
    assert done.returncode == 0, done.stderr
    return json.loads((home / ".config" / "opencode" / "opencode.json").read_text())


def test_opencode_gets_the_models_window_so_it_does_not_ask_for_32000_tokens(tmp_path):
    """Without a limit OpenCode asks for 32000 output tokens, which a 32k vLLM refuses (the first grown build)."""
    cfg = opencode_config(tmp_path, MODEL_ENDPOINT="http://127.0.0.1:9/v1")  # nothing answers: the default window
    assert cfg["provider"]["local"]["models"]["/model"]["limit"] == {"context": 32768, "output": 8192}
    assert cfg["permission"]["external_directory"] == "allow"  # a refused permission ends an `opencode run`


def test_opencode_window_and_output_can_be_set(tmp_path):
    cfg = opencode_config(
        tmp_path, MODEL_ENDPOINT="http://127.0.0.1:9/v1", MODEL_CONTEXT="131072", MODEL_MAX_OUTPUT="16000"
    )
    assert cfg["provider"]["local"]["models"]["/model"]["limit"] == {"context": 131072, "output": 16000}


def test_opencode_on_claude_uses_its_own_anthropic_provider(tmp_path):
    cfg = opencode_config(tmp_path, MODEL_PROTOCOL="anthropic", MODEL_NAME="claude-sonnet-5-5", MODEL_KEY=KEY)
    assert cfg["model"] == "anthropic/claude-sonnet-5-5"
    assert cfg["provider"] == {"anthropic": {"options": {"apiKey": KEY}, "models": {"claude-sonnet-5-5": {}}}}
    assert cfg["permission"]["external_directory"] == "allow"


@pytest.mark.parametrize(
    "agent, env, expected",
    [
        (
            "claude_code",
            {"MODEL_PROTOCOL": "anthropic", "MODEL_NAME": "claude-opus-5-5", "MODEL_KEY": KEY},
            ["--model claude-opus-5-5", f"key={KEY}"],
        ),
        (
            "aider",
            {"MODEL_PROTOCOL": "anthropic", "MODEL_NAME": "claude-opus-5-5", "MODEL_KEY": KEY},
            ["--model anthropic/claude-opus-5-5", f"--anthropic-api-key {KEY}"],
        ),
        (
            "aider",
            {"MODEL_PROTOCOL": "openai", "MODEL_NAME": "/model", "MODEL_ENDPOINT": "http://10.0.0.2:8000/v1"},
            ["--model openai//model", "--openai-api-base http://10.0.0.2:8000/v1", "--openai-api-key none"],
        ),
    ],
)
def test_a_start_script_runs_its_agent_on_the_model_it_was_given(tmp_path, agent, env, expected):
    """Each start script with a stand-in for its CLI on PATH, which prints what it was started with."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    cli = bin_dir / {"claude_code": "claude"}.get(agent, agent)
    cli.write_text('#!/bin/sh\necho "$@" "key=${ANTHROPIC_API_KEY:-}"\n')
    cli.chmod(0o755)
    (tmp_path / "PROMPT.md").write_text("the task")
    script = (AGENTS_DIR / agent / "run.sh").read_text().replace("/work/PROMPT.md", str(tmp_path / "PROMPT.md"))
    done = subprocess.run(
        ["sh", "-c", script],
        env={"PATH": f"{bin_dir}:/usr/bin:/bin", "HOME": str(tmp_path), "MODULE_NAME": "notes", **env},
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert done.returncode == 0, done.stderr
    for part in expected:
        assert part in done.stdout


async def test_an_agent_works_on_a_copy_with_only_its_own_variables(tmp_path):
    sup, docker = make(tmp_path, gateway=coder_slot("claude"))
    out = await sup.agent({"agent": "claude_code", "name": "notes", "prompt": "write the module", "timeout": 600})

    run = docker.agent_runs[0]
    assert docker.built_from == [AGENTS_DIR / "claude_code"]
    assert run["env"] == {
        "MODEL_PROTOCOL": "anthropic",
        "MODEL_NAME": "claude-sonnet-5-5",
        "MODEL_KEY": KEY,
        "MODULE_NAME": "notes",
        "TZ": "Asia/Taipei",
        "HOME": "/home/module",
    }
    assert run["timeout"] == 600 and run["memory_mb"] == 2048
    with tarfile.open(fileobj=io.BytesIO(run["work"])) as tar:
        names = {m.name: m for m in tar.getmembers()}
        assert tar.extractfile(names["PROMPT.md"]).read() == b"write the module"
        assert tar.extractfile(names["module/app/main.py"]).read() == b"print('hi')\n"
        assert names["module/app/main.py"].uid == 10001
        assert not any("__pycache__" in n for n in names)

    assert out.exit_code == 0 and KEY not in out.output and "[redacted]" in out.output
    assert out.skipped == ["app/big.py"]
    assert out.files == {
        "app/main.py": "KEY = '[redacted]'\n",
        "tests/test_notes.py": "def test_x(): pass\n",
        "manifest.yaml": "purpose: x\n",
    }


async def test_an_agent_on_your_own_model_gets_the_address_and_never_the_rest(tmp_path):
    sup, docker = make(tmp_path)
    await sup.agent({"agent": "opencode", "name": "notes", "prompt": "go"})
    env = docker.agent_runs[0]["env"]
    assert env["MODEL_ENDPOINT"] == "http://192.168.0.107:8000/v1" and env["MODEL_NAME"] == "/model"
    assert env["MODEL_PROTOCOL"] == "openai"
    assert "MODEL_KEY" not in env  # a local model with no key: left out
    assert not {"ANTHROPIC_API_KEY", "NATS_URL", "DATABASE_URL"} & set(env)
    assert docker.agent_runs[0]["timeout"] == 3600  # no timeout asked: the supervisor's ceiling


async def test_the_model_chosen_in_settings_is_the_next_runs_model(tmp_path):
    """The point of it: the coder slot is asked before every run, so a change in Settings → Models is the
    agent's model at once, with no restart and no variable of the supervisor's own."""
    sup, docker = make(tmp_path)
    await sup.agent({"agent": "opencode", "name": "notes", "prompt": "go"})
    sup.bus.gateway = coder_slot("claude", claude={**CLAUDE, "model": "claude-opus-5-5"})
    await sup.agent({"agent": "opencode", "name": "notes", "prompt": "go"})
    first, second = (r["env"] for r in docker.agent_runs)
    assert (first["MODEL_PROTOCOL"], first["MODEL_NAME"]) == ("openai", "/model")
    assert (second["MODEL_PROTOCOL"], second["MODEL_NAME"]) == ("anthropic", "claude-opus-5-5")
    assert second["MODEL_KEY"] == KEY and "MODEL_ENDPOINT" not in second


async def test_a_key_typed_on_the_settings_page_wins_over_the_environments(tmp_path):
    keys = KeyFile(tmp_path / "keys.json")
    keys.set("ANTHROPIC_API_KEY", "sk-ant-typed-on-the-page")
    sup, docker = make(tmp_path, gateway=coder_slot("claude"), keys=keys)
    out = await sup.agent({"agent": "claude_code", "name": "notes", "prompt": "go"})
    assert docker.agent_runs[0]["env"]["MODEL_KEY"] == "sk-ant-typed-on-the-page"
    assert "sk-ant-typed-on-the-page" not in out.model_dump_json()


@pytest.mark.parametrize(
    "data, env, error",
    [
        ({"agent": "goose", "name": "notes", "prompt": "go"}, ENV, "no agent 'goose'"),
        ({"agent": "opencode", "name": "notes", "prompt": " "}, ENV, "prompt is required"),
        ({"agent": "opencode", "name": "other", "prompt": "go"}, ENV, "nothing staged for other"),
        ({"agent": "opencode", "name": "../x", "prompt": "go"}, ENV, "invalid module name"),
    ],
)
async def test_agent_refusals(tmp_path, data, env, error):
    sup, docker = make(tmp_path, env=env)
    with pytest.raises((ValueError, FileNotFoundError), match=error.replace("(", r"\(")):
        await sup.agent(data)
    assert docker.agent_runs == []


async def test_timeouts_are_kept_within_bounds(tmp_path):
    sup, docker = make(tmp_path, timeout=900)
    await sup.agent({"agent": "opencode", "name": "notes", "prompt": "go", "timeout": 99999})
    await sup.agent({"agent": "opencode", "name": "notes", "prompt": "go", "timeout": 1})
    assert [r["timeout"] for r in docker.agent_runs] == [900, 10]
    assert docker.calls.count("agent-image:opencode") == 1  # built once per start, not every round


OLLAMA = {"kind": "ollama", "protocol": "openai", "model": "qwen2.5-coder:14b", "endpoint": "http://ollama:11434/v1"}
NO_KEY = {**CLAUDE, "key_state": "missing"}
PROXIED = {**CLAUDE, "endpoint": "http://10.0.0.5:4000"}
OPENAI = {
    "kind": "openai",
    "protocol": "openai",
    "model": "gpt-5-mini",
    "endpoint": "https://api.openai.com/v1",
    "key_env": "OPENAI_API_KEY",
    "key_state": "ok",
}
GROQ = {**OPENAI, "kind": "groq", "endpoint": "https://api.groq.com/openai/v1"}
LOOP = {**VLLM, "endpoint": "http://127.0.0.1:8000/v1"}
HEADERS = {**VLLM, "extras": True}
KEYS = {**ENV, "OPENAI_API_KEY": "sk-openai-0123456789"}


@pytest.mark.parametrize(
    "agent, gateway, env, error",
    [
        (
            "claude_code",
            coder_slot("vllm"),
            ENV,
            "Claude Code runs on Claude only, and the coder model is vllm (/model)",
        ),
        ("codex", coder_slot("claude"), ENV, "Codex runs on an OpenAI-compatible model only"),
        ("codex", coder_slot("groq", groq=GROQ), KEYS, "Codex does not run on groq providers (only on openai, vllm"),
        ("opencode", coder_slot("openai", openai=OPENAI), KEYS, "OpenCode does not run on openai providers, and"),
        ("opencode", coder_slot("claude", claude=PROXIED), ENV, "OpenCode cannot reach Claude through the proxy at"),
        ("aider", coder_slot("vllm", vllm=HEADERS), ENV, "needs extra headers or request fields"),
        ("opencode", coder_slot("claude", claude=NO_KEY), {}, "no ANTHROPIC_API_KEY for the coder model claude"),
        ("opencode", coder_slot("claude"), {}, "no ANTHROPIC_API_KEY for the coder model claude"),  # ours has none
        ("opencode", coder_slot("ollama", ollama=OLLAMA), ENV, "http://ollama:11434/v1, which an agent's container"),
        ("opencode", coder_slot("ollama", ollama=OLLAMA), ENV, "set AGENT_ENDPOINT_OLLAMA to that server's address"),
        ("opencode", coder_slot("vllm", vllm=LOOP), ENV, "http://127.0.0.1:8000/v1, which an agent's container"),
        ("opencode", None, ENV, "the gateway is not answering"),
        ("opencode", {"ok": False, "error": "starting"}, ENV, "the gateway did not say what the coder model is"),
        ("opencode", {"ok": True, "slots": {}}, ENV, "the gateway has no 'coder' slot"),
    ],
)
async def test_an_agent_that_cannot_use_the_coder_model_does_not_run_and_says_why(tmp_path, agent, gateway, env, error):
    sup, docker = make(tmp_path, env=env, gateway=gateway)
    with pytest.raises(ValueError, match=f"{agent} cannot run: .*" + error.replace("(", r"\(").replace(")", r"\)")):
        await sup.agent({"agent": agent, "name": "notes", "prompt": "go"})
    assert docker.agent_runs == []
    listed = {a.name: a for a in (await sup.list_agents({})).agents}[agent]
    assert not listed.ready and error in listed.reason


@pytest.mark.parametrize(
    "agent, gateway, env, endpoint",
    [
        # a compose name the gateway keeps: the agent goes to the same server by the address it is given
        (
            "opencode",
            coder_slot("ollama", ollama=OLLAMA),
            {**ENV, "AGENT_ENDPOINT_OLLAMA": "http://10.0.0.9:11434/v1"},
            "http://10.0.0.9:11434/v1",
        ),
        # a LAN name with no dot is the host's DNS's to resolve, not ours to refuse
        ("aider", coder_slot("vllm", vllm={**VLLM, "endpoint": "http://gpubox:8000/v1"}), ENV, "http://gpubox:8000/v1"),
        ("claude_code", coder_slot("claude", claude=PROXIED), ENV, "http://10.0.0.5:4000"),
        ("codex", coder_slot("openai", openai=OPENAI), KEYS, "https://api.openai.com/v1"),
    ],
)
async def test_where_an_agent_reaches_the_coder_model(tmp_path, agent, gateway, env, endpoint):
    sup, docker = make(tmp_path, env=env, gateway=gateway)
    await sup.agent({"agent": agent, "name": "notes", "prompt": "go"})
    run = docker.agent_runs[0]["env"]
    assert run["MODEL_ENDPOINT"] == endpoint
    assert run["MODEL_NAME"] == gateway["slots"]["coder"]["providers"][gateway["slots"]["coder"]["active"]]["model"]


async def test_list_agents_says_which_model_each_would_run_on(tmp_path):
    sup, _ = make(tmp_path)
    agents = {a.name: a for a in (await sup.list_agents({})).agents}
    assert agents["opencode"].ready and agents["opencode"].description.endswith(", now vllm (/model)")
    assert agents["codex"].ready and agents["aider"].ready
    assert not agents["claude_code"].ready and "change it in Settings → Models" in agents["claude_code"].reason

    sup.bus.gateway = coder_slot("claude")
    agents = {a.name: a for a in (await sup.list_agents({})).agents}
    assert agents["claude_code"].ready and agents["claude_code"].reason is None
    assert agents["claude_code"].description.endswith(", now claude (claude-sonnet-5-5)")
    assert agents["opencode"].ready and not agents["codex"].ready


async def test_the_rpc_answers_on_the_bus(tmp_path):
    sup, _ = make(tmp_path)
    await sup.start(build_base=False)
    reply = await sup.bus.request("rpc.sys.agents", {})
    assert reply["ok"] and len(reply["agents"]) == 4
    reply = await sup.bus.request("rpc.sys.agent", {"agent": "nobody", "name": "notes", "prompt": "x"})
    assert reply == {"ok": False, "error": "no agent 'nobody'; one of opencode, codex, aider, claude_code"}


def test_unpack_takes_small_text_files_only_and_says_what_it_left_out():
    out = unpack(LEFT)
    assert set(out.files) == {"app/main.py", "tests/test_notes.py", "manifest.yaml"}
    assert out.skipped == ["app/big.py"] and out.skipped_more == 0  # text, but too big: there, not deleted
    empty = unpack(tar_of({"module/../escape.py": "x", "other/app.py": "x"}))
    assert empty.files == {} and empty.skipped == []


def test_unpack_keeps_the_reply_under_one_nats_message():
    many = {f"module/app/m{i:02}.py": "x" * 60_000 for i in range(12)}
    out = unpack(tar_of({"module/manifest.yaml": "purpose: x\n", **many}))
    assert "manifest.yaml" in out.files  # the top of the folder first
    assert len(json.dumps(out.files)) <= TOTAL_MAX and len(out.files) + len(out.skipped) == 13


def test_unpack_counts_chinese_text_as_the_bus_sends_it():
    # each file is 54 KB of UTF-8 but 104 KB of JSON (\uXXXX): six pass a byte count (324 KB) and do not fit (624 KB)
    chinese = {f"module/app/m{i}.py": "# 小美推薦的拉麵店\n" * 2_000 for i in range(6)}
    out = unpack(tar_of(chinese))
    assert len(json.dumps(out.files)) <= TOTAL_MAX and out.skipped  # some left out, listed, not lost


def test_unpack_lists_only_so_many_left_out_files_and_counts_the_rest():
    venv = {f"module/venv/lib/m{i:04}.py": "x" * 70_000 for i in range(SKIPPED_MAX + 50)}
    out = unpack(tar_of({"module/app/main.py": "x = 1\n", **venv}))
    assert out.files == {"app/main.py": "x = 1\n"}
    assert len(out.skipped) == SKIPPED_MAX and out.skipped_more == 50


def test_pack_skips_links_and_caches(tmp_path):
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "main.py").write_text("x")
    (tmp_path / "app" / "link.py").symlink_to("/etc/hosts")
    (tmp_path / ".pytest_cache").mkdir()
    (tmp_path / ".pytest_cache" / "v").write_text("x")
    with tarfile.open(fileobj=io.BytesIO(pack(tmp_path, "task"))) as tar:
        assert sorted(tar.getnames()) == ["PROMPT.md", "module", "module/app", "module/app/main.py"]


def test_secrets_are_key_and_token_values():
    env = {"MODEL_KEY": "none", "ANTHROPIC_API_KEY": KEY, "GH_TOKEN": "ghp_1234567890", "MODEL_NAME": "/model-long"}
    assert secrets(env) == [KEY, "ghp_1234567890"]
    assert redact(f"a {KEY} b", [KEY]) == "a [redacted] b"


def test_real_docker_runs_an_agent_without_the_mesh(monkeypatch):
    class AgentContainer(RecordingContainer):
        def __init__(self):
            super().__init__()
            self.put = self.started = None

        def put_archive(self, path, data):
            self.put = (path, data)

        def start(self):
            self.started = True

        def get_archive(self, path):
            return [LEFT[:100], LEFT[100:]], {"name": "module"}

    class AgentClient(RecordingClient):
        def create(self, image, **kwargs):  # containers.create
            self.runs.append({"image": image, **kwargs})
            return self.container

    container = AgentContainer()
    ops, _ = real_ops(monkeypatch, container)
    client = AgentClient(container)
    ops.client = client
    result = ops.run_agent("img", b"tar", {"MODEL_NAME": "m"}, 60, 2048, 2.0)

    kw = client.runs[0]
    assert kw["network_mode"] == "bridge" and kw["environment"] == {"MODEL_NAME": "m"}
    assert kw["cap_drop"] == ["ALL"] and kw["security_opt"] == ["no-new-privileges"]
    assert kw["mem_limit"] == "2048m" and kw["nano_cpus"] == 2_000_000_000 and kw["pids_limit"] == 512
    assert kw["labels"] == {"mycelium.agent": "mycelium-dev"}  # the stack, so only this stack sweeps it
    assert container.put == ("/work", b"tar") and container.started and container.removed
    assert result.archive == LEFT and result.exit_code == 0


async def test_start_sweeps_what_a_restart_left_behind(tmp_path):
    sup, docker = make(tmp_path)
    await sup.start()
    assert docker.calls[:2] == ["base", "sweep"]


def test_verify_and_agent_images_never_look_like_modules(monkeypatch):
    from mycelium_sdk import validate_manifest

    built = []

    class BuildClient(RecordingClient):
        def build(self, **kwargs):  # images.build
            built.append(kwargs)

    ops, _ = real_ops(monkeypatch, RecordingContainer())
    ops.client = BuildClient(RecordingContainer())
    manifest = validate_manifest({"name": "notes", "purpose": "Keeps the last note from chat."})
    ops.build_module(Path("/x"), manifest, verify=True)
    ops.build_agent_image("opencode", Path("/y"))
    ops.build_module(Path("/x"), manifest)
    assert built[0]["labels"] == {"mycelium.verify": "notes"} and built[0]["tag"].endswith(":verify")
    assert built[1]["labels"] == {"mycelium.agent": "opencode"}
    assert built[2]["labels"] == {"mycelium.module": "notes", "mycelium.stack": "mycelium-dev"}


def test_sweep_removes_only_this_stacks_leftovers_and_never_stops_the_start(monkeypatch):
    class Leftover:
        def __init__(self, name, labels, fails=False):
            self.name, self.labels, self.fails, self.removed = name, labels, fails, False

        def remove(self, force=False):
            if self.fails:
                raise RuntimeError("removal of container already in progress")
            self.removed = force

    leftovers = [
        Leftover("ours", {"mycelium.verify": "mycelium-dev"}),
        Leftover("ours-before", {"mycelium.agent": "mycelium-dev/coder-opencode:latest"}),  # the label of old
        Leftover("ours-stuck", {"mycelium.verify": "mycelium-dev"}, fails=True),
        Leftover("production", {"mycelium.verify": "mycelium"}),
        Leftover("production-agent", {"mycelium.agent": "mycelium/coder-opencode:latest"}),
        # a trial's copies of a module's data (volumes), which a restart cut short: this stack's only
        Leftover("mycelium-dev-data-water-trial-ab12-old", {"mycelium.trial": "mycelium-dev"}),
        Leftover("mycelium-data-water-trial-cd34-old", {"mycelium.trial": "mycelium"}),
    ]

    class SweepClient(RecordingClient):
        def __init__(self, container):
            super().__init__(container)
            self.volumes = self

        def list(self, all=False, filters=None):  # containers.list by label key; volumes.list by key=value
            key, _, value = filters["label"].partition("=")
            return [c for c in leftovers if key in c.labels and (not value or c.labels[key] == value)]

    ops, _ = real_ops(monkeypatch, RecordingContainer())
    ops.client = SweepClient(RecordingContainer())
    assert ops.sweep() == 3  # the stuck one is logged and left; the supervisor still starts
    assert [c.name for c in leftovers if c.removed] == ["ours", "ours-before", "mycelium-dev-data-water-trial-ab12-old"]


async def test_a_reply_too_big_to_send_is_answered_with_an_error(tmp_path):
    sup, _ = make(tmp_path)
    sent = []

    async def responder(payload):
        if payload.get("ok"):
            raise RuntimeError("maximum payload exceeded")
        sent.append(payload)

    from mycelium_sdk import Message

    msg = Message(subject="rpc.sys.agents", data={}, reply="_INBOX.x", responder=responder)
    await sup._wrap(sup.list_agents)(msg)
    assert sent == [{"ok": False, "error": "the reply could not be sent: RuntimeError: maximum payload exceeded"}]
