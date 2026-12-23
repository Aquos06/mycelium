"""Coding agents as builders' coders: the recipes, and the files that go into and come out of their container.

An agent (OpenCode, Claude Code, Codex, Aider) is a loop that runs commands, so it never runs in the builder
(on the mesh, next to NATS and Postgres). The supervisor runs it in a container of its own: the staged module
copied in at /work/module, the task at /work/PROMPT.md, the variables its recipe maps and nothing else, on
Docker's default bridge network (its model, the internet), never the mesh. What comes back is the folder as the
agent left it, small text files only; the builder decides which of them a coder may write.

An agent's model is the gateway's `coder` slot: the provider and model Settings → Models chooses, the same one
our own coder writes through. The supervisor asks the gateway which that is (rpc.llm.config, no key in it) and
takes the key from its own environment or the settings page's keys file, so a key still never travels on the bus.

    agent_images/agents.yaml   the recipes (AgentRecipe)
    agent_images/<name>/       the agent's image: FROM module-base (Python, the SDK, pytest), plus the agent and run.sh
"""

from __future__ import annotations

import io
import json
import tarfile
from collections.abc import Mapping
from pathlib import Path, PurePosixPath
from urllib.parse import urlsplit

import yaml

from .schemas import AgentInfo, AgentModel, AgentRecipe, CoderSlot, Unpacked

AGENT_UID = 10001  # module-base's `module` user: the agent runs as it, never as root
TEXT_SUFFIXES = {".py", ".yaml", ".yml", ".txt", ".md", ".ini", ".cfg", ".toml"}
SKIP_DIRS = {"__pycache__", ".pytest_cache", "node_modules"}
FILE_MAX = 64_000  # bytes per file brought back
FILES_MAX = 80  # files brought back
# the files as they travel: JSON with non-ASCII escaped (\uXXXX), so Chinese text takes about twice its UTF-8
# size. The whole reply has to fit in one NATS message (1 MB), with the output and the skipped list beside it.
TOTAL_MAX = 512_000
SKIPPED_MAX = 200  # paths listed as left out; the rest are only counted
REDACTED = "[redacted]"


def load_recipes(path: Path) -> dict[str, AgentRecipe]:
    data = yaml.safe_load(path.read_text()) or {}
    return {name: AgentRecipe.model_validate(r) for name, r in data.items()}


def agent_env(recipe: AgentRecipe, env: Mapping[str, str]) -> dict[str, str]:
    """The agent's variables, from the supervisor's own environment; unset ones are left out."""
    return {inner: env[outer] for inner, outer in recipe.env.items() if env.get(outer)}


def not_ready(recipe: AgentRecipe, env: Mapping[str, str]) -> str | None:
    missing = [n for n in recipe.needs if not env.get(n)]
    return f"set {', '.join(missing)} for the supervisor" if missing else None


WIRES = {"anthropic": "Claude", "openai": "an OpenAI-compatible model"}


# the stack's own services (docker-compose.yml): names only its networks resolve, never Docker's default bridge
COMPOSE_NAMES = {"vllm", "vllm-embed", "ollama", "tei", "tei-rerank", "gateway", "nats", "postgres"}
LOOPBACK = ("localhost", "0.0.0.0", "::1", "::")


def from_a_container(endpoint: str) -> bool:
    """Can a container on Docker's default bridge reach it? Not by a compose name (http://vllm:8000/v1), and not
    on this machine's loopback, which is the container's own inside it. Any other name or address may be: a LAN
    name the host's DNS knows is as good as an IP."""
    host = (urlsplit(endpoint).hostname or "").lower()
    return bool(host) and host not in COMPOSE_NAMES and host not in LOOPBACK and not host.startswith("127.")


def endpoint_override(provider: str) -> str:
    """AGENT_ENDPOINT_VLLM for the provider `vllm`: where an agent's container reaches that provider, when the
    gateway reaches it by a name the container cannot use."""
    return "AGENT_ENDPOINT_" + "".join(c if c.isalnum() else "_" for c in provider).upper()


def agent_model(name: str, recipe: AgentRecipe, slot: CoderSlot | str, env: Mapping[str, str]) -> AgentModel | str:
    """The model this agent runs on now: the coder slot's active provider. Or, in words, why it cannot: the
    gateway did not say (`slot` is then that reason), the agent does not speak that provider's wire, its key is
    not set, or its address is one an agent's container cannot reach. `env` holds the keys by their names."""
    if isinstance(slot, str):
        return slot
    p = slot.providers.get(slot.active)
    if p is None:
        return f"the gateway did not describe the coder model's provider {slot.active!r}"
    label, now = recipe.label or name, f"{slot.active} ({p.model})"
    change = "change it in Settings → Models"
    if p.protocol not in recipe.speaks:
        can = " or ".join(WIRES.get(w, w) for w in recipe.speaks)
        return f"{label} runs on {can} only, and the coder model is {now}: {change}"
    if (recipe.kinds and p.kind not in recipe.kinds) or p.kind in recipe.not_kinds:
        only = f" (only on {', '.join(recipe.kinds)})" if recipe.kinds else ""
        return f"{label} does not run on {p.kind} providers{only}, and the coder model is {now}: {change}"
    if p.extras:
        return (
            f"the coder model {now} needs extra headers or request fields (providers.yaml) that only the gateway "
            f"sends, so {label} cannot use it: {change}"
        )
    key = env.get(p.key_env) if p.key_env else None
    if p.key_state != "not-needed" and not key:
        return f"no {p.key_env or 'key'} for the coder model {now}: set it in Settings → API keys"
    endpoint = p.endpoint
    if endpoint and p.protocol == "anthropic" and not recipe.claude_proxy:
        return f"{label} cannot reach Claude through the proxy at {endpoint}, and the coder model is {now}: {change}"
    if endpoint and p.protocol != "anthropic":
        override = endpoint_override(slot.active)
        endpoint = env.get(override) or endpoint  # where a container reaches the same server
        if not from_a_container(endpoint):
            return (
                f"the coder model {now} is at {endpoint}, which an agent's container cannot reach: "
                f"set {override} to that server's address (http://<ip>:<port>/v1) for the supervisor"
            )
    return AgentModel(provider=slot.active, protocol=p.protocol, model=p.model, endpoint=endpoint, key=key or None)


def model_env(model: AgentModel) -> dict[str, str]:
    """The model as an agent's start script reads it (agent_images/<name>/run.sh); what is not set is left out."""
    env = {"MODEL_PROTOCOL": model.protocol, "MODEL_NAME": model.model}
    if model.endpoint:
        env["MODEL_ENDPOINT"] = model.endpoint
    if model.key:
        env["MODEL_KEY"] = model.key
    return env


def describe(
    recipes: Mapping[str, AgentRecipe], env: Mapping[str, str], slot: CoderSlot | str | None = None
) -> list[AgentInfo]:
    """Every agent, the model it would run on now, and whether it can. `slot` is the coder slot, or why the
    gateway did not give it; it is only looked at for an agent that takes its model from it (`speaks`)."""
    out = []
    for name, r in recipes.items():
        reason, description = not_ready(r, env), r.description
        if r.speaks:
            model = agent_model(name, r, slot if slot is not None else "the gateway was not asked", env)
            if isinstance(model, AgentModel):
                description = f"{description}, now {model.provider} ({model.model})"
            else:
                reason = reason or model
        out.append(AgentInfo(name=name, description=description, ready=reason is None, reason=reason))
    return out


# Redaction takes a key out where an agent wrote it as is (a config line, a log). It is not a boundary: the
# container reaches the internet, so an agent told to send its key somewhere can. Who may write an agent's prompt
# (rpc.sys.agent, and the spec behind rpc.build.start) is the boundary: the services' bus login, never a module's
# (services/nats/nats.conf), and never the web app's passthrough.
def secrets(env: Mapping[str, str]) -> list[str]:
    """Values never to hand back: anything in a *KEY* / *TOKEN* variable."""
    return [v for k, v in env.items() if ("KEY" in k or "TOKEN" in k) and len(v) >= 8 and v != "none"]


def redact(text: str, hidden: list[str]) -> str:
    for value in hidden:
        text = text.replace(value, REDACTED)
    return text


def pack(module_dir: Path, prompt: str) -> bytes:
    """The tar put at /work: module/<the staged files> and PROMPT.md, owned by the agent's user."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        _add_dir(tar, "module")
        for p in sorted(module_dir.rglob("*")):
            rel = p.relative_to(module_dir)
            if p.is_symlink() or any(part in SKIP_DIRS for part in rel.parts):
                continue
            arc = f"module/{rel.as_posix()}"
            if p.is_dir():
                _add_dir(tar, arc)
            else:
                _add_file(tar, arc, p.read_bytes())
        _add_file(tar, "PROMPT.md", prompt.encode())
    return buf.getvalue()


def unpack(archive: bytes, root: str = "module") -> Unpacked:
    """The folder as the agent left it (the tar Docker gives for /work/module): small text files, no links,
    no hidden or dependency folders, paths relative to the module folder. Also the text files left out for
    their size or count or encoding: they are there, so the builder must not take them for deleted."""
    out = Unpacked()
    total = 0

    def leave(rel: PurePosixPath) -> None:
        if len(out.skipped) < SKIPPED_MAX:
            out.skipped.append(rel.as_posix())
        else:
            out.skipped_more += 1

    with tarfile.open(fileobj=io.BytesIO(archive), mode="r") as tar:
        members = sorted(tar.getmembers(), key=lambda m: (len(PurePosixPath(m.name).parts), m.name))  # top first
        for m in members:
            path = PurePosixPath(m.name)
            if not m.isreg() or path.parts[:1] != (root,) or len(path.parts) < 2:
                continue
            rel = PurePosixPath(*path.parts[1:])
            if any(p.startswith(".") or p in SKIP_DIRS for p in rel.parts) or ".." in rel.parts:
                continue
            if rel.suffix not in TEXT_SUFFIXES:
                continue
            if m.size > FILE_MAX or len(out.files) >= FILES_MAX:
                leave(rel)
                continue
            f = tar.extractfile(m)
            try:
                text = f.read().decode() if f else ""
            except UnicodeDecodeError:
                leave(rel)
                continue
            size = len(json.dumps(text)) + len(json.dumps(rel.as_posix()))  # as the bus will send it
            if total + size > TOTAL_MAX:
                leave(rel)
                continue
            out.files[rel.as_posix()] = text
            total += size
    return out


def _add_dir(tar: tarfile.TarFile, name: str) -> None:
    info = tarfile.TarInfo(name)
    info.type, info.mode, info.uid, info.gid = tarfile.DIRTYPE, 0o755, AGENT_UID, AGENT_UID
    tar.addfile(info)


def _add_file(tar: tarfile.TarFile, name: str, data: bytes) -> None:
    info = tarfile.TarInfo(name)
    info.size, info.mode, info.uid, info.gid = len(data), 0o644, AGENT_UID, AGENT_UID
    tar.addfile(info, io.BytesIO(data))
