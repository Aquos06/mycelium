"""rpc.sys.* requests and replies, and the records behind them.

    rpc.sys.deploy   ModuleRef        -> Deployed
    rpc.sys.verify   VerifyRequest    -> VerifyResult (with `trial`: a change, tried on a copy of the module's data)
    rpc.sys.snapshot SnapshotRequest  -> Snapshot (a copy of a module's data, before a change deploys)
    rpc.sys.agent    AgentRequest     -> AgentRun
    rpc.sys.agents   {}               -> AgentList
    rpc.sys.stop     ModuleRef        -> Stopped
    rpc.sys.remove   RemoveRequest    -> Removed (a module gone for good: its data copied first, then dropped)
    rpc.sys.logs     LogsRequest      -> Logs
    rpc.sys.list     {}               -> ModuleList
    rpc.sys.health   {}               -> HealthReport

The handler adds ok=true; errors are {"ok": false, "error": "<field>: <message>"}.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Annotated, Any

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, field_validator

from mycelium_sdk.manifest import NAME_RE
from mycelium_sdk.trial import TrialOutcome


def _module_name(v: str) -> str:
    if not NAME_RE.match(v):
        raise ValueError(f"invalid module name: {v!r}")
    return v


ModuleName = Annotated[str, AfterValidator(_module_name)]  # also keeps `.staging` and `../x` out of every path


class ModuleStatus(StrEnum):
    """A registry row's status: what the supervisor last did with the module."""

    BUILDING = "building"
    RUNNING = "running"
    FAILED = "failed"
    STOPPED = "stopped"
    RETIRED = "retired"  # its folder is gone; reconcile no longer brings it back (a removed module has no row)


class VerifyStage(StrEnum):
    """Where a verify stopped: the image did not build, the tests ran, or a change was tried on a copy of the
    module's data (trial.py)."""

    BUILD = "build"
    TESTS = "tests"
    TRIAL = "trial"


# ---- requests ------------------------------------------------------------------------------------


class ModuleRef(BaseModel):
    """rpc.sys.deploy, rpc.sys.stop: one module, by name."""

    name: ModuleName


class VerifyRequest(BaseModel):
    name: ModuleName
    staging: bool = False  # the build in GROWN_DIR/.staging/<name>, not the deployed folder
    # a staged change: once its tests pass, try it and the version that runs now on copies of the module's data
    trial: bool = False


class SnapshotRequest(BaseModel):
    name: ModuleName
    label: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,80}$")  # in the copy's volume name: v0.1.0-<build id>


class RemoveRequest(BaseModel):
    name: ModuleName
    label: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,80}$")  # in its data copy's name: v0.1.0-removed-<when>


class AgentRequest(BaseModel):
    agent: str
    name: ModuleName  # a staged build: the agent works on a copy of it
    prompt: str
    timeout: float | None = Field(default=None, gt=0)  # None: AGENT_TIMEOUT; kept between 10s and it

    @field_validator("prompt")
    @classmethod
    def _prompt(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("prompt is required")
        return v


class LogsRequest(BaseModel):
    name: ModuleName
    tail: int = 100  # kept between 1 and 2000


# ---- replies -------------------------------------------------------------------------------------


class Deployed(BaseModel):
    name: str
    image: str
    status: str  # the container's


class Snapshot(BaseModel):
    name: str
    volume: str | None = None  # the copy; None: the module had no data volume yet, so nothing to keep


class Stopped(BaseModel):
    name: str
    stopped: bool  # False: there was no container to stop


class Removed(BaseModel):
    name: str
    stopped: bool  # False: there was no container
    data: str | None = None  # the copy of its data volume; None: it had none, so nothing was dropped
    listed: bool  # False: the registry had no row for it


class Logs(BaseModel):
    name: str
    logs: str


class VerifyResult(BaseModel):
    """rpc.sys.verify: a module's tests, run in a throwaway container of the image that would ship."""

    name: str
    passed: bool
    stage: VerifyStage
    exit_code: int | None = None  # pytest's, when the tests ran
    timed_out: bool = False
    output: str  # the tail of the build log or of pytest's output, or what failed in the trial: what a coder fixes from
    seconds: float
    trial: TrialOutcome | None = None  # a change's trial, when it ran (the tests passed)


class AgentRecipe(BaseModel):
    """One coding agent in agent_images/agents.yaml: how its container is set up (its image: agent_images/<name>/)."""

    description: str
    label: str = ""  # its name in a sentence ("Claude Code"); the recipe's key when empty
    # the wires it can talk to a model on (anthropic, openai). Its model is then the gateway's coder slot, the one
    # Settings → Models chooses: MODEL_PROTOCOL, MODEL_NAME, MODEL_ENDPOINT and MODEL_KEY. Empty: it takes none.
    speaks: list[str] = Field(default_factory=list)
    kinds: list[str] = Field(
        default_factory=list
    )  # the only provider kinds it runs on (kinds.py); empty: any it speaks
    not_kinds: list[str] = Field(default_factory=list)  # kinds it speaks the wire of and still fails on
    claude_proxy: bool = True  # False: it cannot reach Claude through a proxy (the claude provider's `endpoint`)
    env: dict[str, str] = Field(default_factory=dict)  # the agent's variable -> the supervisor's variable
    needs: list[str] = Field(default_factory=list)  # supervisor variables that must be set for it to run
    memory_mb: int = Field(default=2048, ge=256, le=16384)
    cpus: float = Field(default=2.0, gt=0, le=16)


class CoderProvider(BaseModel):
    """One provider of the gateway's coder slot, as rpc.llm.config describes it. The key itself is never in it."""

    kind: str
    protocol: str  # anthropic | openai
    model: str
    endpoint: str | None = None
    key_env: str | None = None
    key_state: str = "not-needed"  # ok | missing | not-needed
    extras: bool = False  # needs headers or request fields only the gateway sends


class CoderSlot(BaseModel):
    active: str
    providers: dict[str, CoderProvider] = Field(default_factory=dict)


class GatewaySlots(BaseModel):
    """rpc.llm.config, as far as the supervisor reads it."""

    slots: dict[str, CoderSlot] = Field(default_factory=dict)


class AgentModel(BaseModel):
    """The model one agent run talks to: the coder slot's active provider, with its key from the supervisor's own
    environment or the keys file. Built for one run and never sent anywhere."""

    provider: str
    protocol: str
    model: str
    endpoint: str | None = None
    key: str | None = None


class AgentInfo(BaseModel):
    """rpc.sys.agents, one per agent: can it take a build now, and if not, why."""

    name: str
    description: str
    ready: bool
    reason: str | None = None


class AgentList(BaseModel):
    agents: list[AgentInfo] = Field(default_factory=list)


class AgentRun(BaseModel):
    """rpc.sys.agent: one agent run on a staged build. `files` is the folder as the agent left it."""

    agent: str
    name: str
    exit_code: int
    timed_out: bool = False
    output: str  # the tail of what the agent printed, keys redacted
    files: dict[str, str] = Field(default_factory=dict)  # path -> text, only small text files
    skipped: list[str] = Field(default_factory=list)  # text files it left that were too big or too many to bring
    skipped_more: int = 0  # more of those than were listed: the builder must not take a missing file for deleted
    seconds: float


class Unpacked(BaseModel):
    """The folder as an agent left it (agents.unpack): small text files, and the ones there that did not come back."""

    files: dict[str, str] = Field(default_factory=dict)  # path -> text
    skipped: list[str] = Field(default_factory=list)  # the first SKIPPED_MAX left out, top of the folder first
    skipped_more: int = 0  # left out and not listed (a venv, a node_modules by another name)


class ModuleRecord(BaseModel):
    """One row of the registry: a module the supervisor deployed, and the manifest it was deployed with."""

    name: str
    version: str
    status: ModuleStatus
    image: str | None = None
    manifest: dict[str, Any] = Field(default_factory=dict)  # as it was then: an old row may not fit today's Manifest


class ModuleRow(ModuleRecord):
    container: str | None = None  # the container's status now; None: there is none


class ModuleList(BaseModel):
    """rpc.sys.list: the registry, and every module folder on disk in either root (names a build may not take)."""

    modules: list[ModuleRow] = Field(default_factory=list)
    folders: list[str] = Field(default_factory=list)
    grown: list[str] = Field(default_factory=list)  # the folders in GROWN_DIR: the modules the builder can change


class ModuleHealth(BaseModel):
    """What a module answered to rpc.mod.<name>.health, kept as it came (its name, version, ...); or
    {ok: false, status} for a container that is not running, {ok: false, error} for one that did not answer."""

    model_config = ConfigDict(extra="allow")

    ok: bool


class HealthReport(BaseModel):
    modules: dict[str, ModuleHealth] = Field(default_factory=dict)
