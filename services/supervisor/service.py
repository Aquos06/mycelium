"""Supervisor: owns Docker. Everyone else asks it over the bus.

RPC subjects (the requests and replies are in schemas.py):
    rpc.sys.deploy  ModuleRef        validate manifest, build, run
    rpc.sys.verify  VerifyRequest    run its tests in a locked-down throwaway container; a change, tried on a
                                     copy of the module's data against the version that runs now (trial.py)
    rpc.sys.agent   AgentRequest     a coding agent on a copy of a staged build; the folder comes back
    rpc.sys.agents  {}               the coding agents and whether each can run now
    rpc.sys.stop    ModuleRef
    rpc.sys.remove  RemoveRequest    a module gone for good: stopped, data copied then dropped, images, row
    rpc.sys.logs    LogsRequest
    rpc.sys.list    {}               the registry's modules, and every module folder on disk
    rpc.sys.health  {}               pings every running module
Events emitted:
    sys.module.deployed / sys.module.stopped / sys.module.failed / sys.module.removed

Modules live in two roots: MODULES_DIR holds the hand-written ones (hello), GROWN_DIR the grown ones, a git
repo of their own that the builder writes. A build is staged in GROWN_DIR/.staging/<name> until verify passes;
`.staging` can never be a module name, so nothing half-written is ever deployed.

Coding agents (agents.py) run here too, because only the supervisor holds Docker: each in its own container,
on a copy of the staged folder, with only the variables its recipe names and its model: the gateway's coder
slot, whichever provider and model Settings → Models chose, with that provider's key (agents.py).
"""

from __future__ import annotations

import asyncio
import logging
import os
import secrets
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ValidationError

from mycelium_sdk import (
    Bus,
    Manifest,
    ManifestError,
    Message,
    NoAnswer,
    Refused,
    ask,
    load_manifest,
    validation_message,
)
from mycelium_sdk.keys import KeyFile
from mycelium_sdk.manifest import NAME_RE
from mycelium_sdk.subjects import mod_rpc
from mycelium_sdk.text import one_line
from mycelium_sdk.trial import TrialOutcome, TrialReport, read_report

from . import agents as agent_files
from .docker_ops import DockerOps, TestRun
from .registry import Registry
from .schemas import (
    AgentList,
    AgentRecipe,
    AgentRequest,
    AgentRun,
    CoderSlot,
    Deployed,
    GatewaySlots,
    HealthReport,
    Logs,
    LogsRequest,
    ModuleHealth,
    ModuleList,
    ModuleRef,
    ModuleRow,
    ModuleStatus,
    Removed,
    RemoveRequest,
    Snapshot,
    SnapshotRequest,
    Stopped,
    VerifyRequest,
    VerifyResult,
    VerifyStage,
)
from .trial import LOOK_BACK, RUN_S, RequestLog, outcome_of, plan_for

log = logging.getLogger("mycelium.supervisor")

STAGING = ".staging"  # GROWN_DIR/.staging/<name>: a build before it passes verify
LOCK_WAIT_S = 30.0  # how long a removal waits for a deploy to end; the builder waits 120 s for the whole of it


class Supervisor:
    def __init__(
        self,
        bus: Bus,
        docker: DockerOps,
        registry: Registry,
        modules_dir: Path,
        sdk_dir: Path,
        approved_actuators: set[str] | None = None,
        grown_dir: Path | None = None,
        verify_timeout: float = 300.0,
        agents: dict[str, AgentRecipe] | None = None,
        agents_dir: Path | None = None,
        agent_timeout: float = 3600.0,
        env: Mapping[str, str] | None = None,
        requests: RequestLog | None = None,
        keys: KeyFile | None = None,
        coder_slot: str = "coder",
    ) -> None:
        self.bus = bus
        self.docker = docker
        self.registry = registry
        self.modules_dir = modules_dir
        self.grown_dir = grown_dir
        self.sdk_dir = sdk_dir
        self.approved_actuators = approved_actuators or set()
        self.verify_timeout = verify_timeout
        self.agents = agents or {}
        self.agents_dir = agents_dir
        self.agent_timeout = agent_timeout
        self.env = os.environ if env is None else env  # where an agent's own variables and a model's key come from
        self.keys = keys  # keys typed on the settings page: they win over the environment's, as in the gateway
        self.coder_slot = coder_slot  # the gateway slot whose model the agents run on
        self.requests = requests  # the requests each module was sent, for a change's trial; None: none are replayed
        self._lock = asyncio.Lock()  # one deploy at a time keeps Docker state sane
        self._verify_lock = asyncio.Lock()  # and one test run: each one builds an image
        self._agent_lock = asyncio.Lock()  # and one agent: the builder runs one build at a time anyway
        self._agent_images: dict[str, str] = {}  # built once per start: a round never waits for a rebuild

    async def start(self, build_base: bool = True, reconcile: bool = False) -> None:
        if build_base:
            await asyncio.to_thread(self.docker.ensure_base_image, self.sdk_dir)
            swept = await asyncio.to_thread(self.docker.sweep)
            if swept:
                log.info("removed %d verify or agent containers a restart left behind", swept)
        handlers = {
            "deploy": self.deploy,
            "verify": self.verify,
            "snapshot": self.snapshot,
            "agent": self.agent,
            "agents": self.list_agents,
            "stop": self.stop,
            "remove": self.remove,
            "logs": self.logs,
            "list": self.list,
            "health": self.health,
        }
        for action, fn in handlers.items():
            await self.bus.subscribe(f"rpc.sys.{action}", self._wrap(fn), queue="supervisor")
        if self.grown_dir is not None and not self._grown_is_repo():
            log.warning("GROWN_DIR %s is not a git repo yet: no grown module can be found there", self.grown_dir)
        log.info("supervisor ready")
        if reconcile:
            await self.reconcile()

    async def reconcile(self) -> dict[str, str]:
        """Redeploy every module the registry says should be running, from the code on disk now.
        This is how a CD deploy rolls new module code out: new supervisor starts -> reconcile."""
        results: dict[str, str] = {}
        mounted = self._roots_mounted()
        for row in await self.registry.all():
            if row.status != ModuleStatus.RUNNING:
                continue
            name = row.name
            try:
                await self.deploy({"name": name})
                results[name] = "redeployed"
            except FileNotFoundError:
                if mounted:
                    await self.registry.set_status(name, ModuleStatus.RETIRED)
                    results[name] = "retired (folder gone)"
                else:  # retiring now would retire every module of the missing root, for good
                    results[name] = "kept (a modules root is not mounted)"
            except Exception as e:
                results[name] = f"failed: {e}"
                log.exception("reconcile failed for %s", name)
        if results:
            await self.bus.publish("sys.reconciled", {"modules": results})
        return results

    def _wrap(self, fn):
        async def handler(msg: Message) -> None:
            try:
                result: BaseModel = await fn(msg.data)
                payload = {"ok": True, **result.model_dump(mode="json")}
            except ValidationError as e:
                payload = {"ok": False, "error": validation_message(e)}
            except (ManifestError, ValueError, PermissionError, FileNotFoundError) as e:
                payload = {"ok": False, "error": str(e)}
            except Exception as e:  # never let one bad request kill the supervisor
                log.exception("unexpected error")
                payload = {"ok": False, "error": f"internal: {e}"}
            if msg.reply:
                try:
                    await msg.respond(payload)
                except Exception as e:  # too big for one NATS message, most likely: answer anyway, never leave a wait
                    log.exception("could not send the reply")
                    await msg.respond({"ok": False, "error": f"the reply could not be sent: {type(e).__name__}: {e}"})

        return handler

    @property
    def roots(self) -> list[Path]:
        return [self.modules_dir] if self.grown_dir is None else [self.modules_dir, self.grown_dir]

    def _grown_is_repo(self) -> bool:
        """The builder makes GROWN_DIR a git repo on its first build. Without .git it is not there, or it is
        the empty folder Docker creates for a bind mount whose source is missing."""
        return self.grown_dir is not None and (self.grown_dir / ".git").exists()

    def _roots_mounted(self) -> bool:
        return self.modules_dir.is_dir() and (self.grown_dir is None or self._grown_is_repo())

    @staticmethod
    def _inside(root: Path, name: str) -> Path:
        d = (root / name).resolve()
        if d.parent != root.resolve():
            raise ValueError("module path escapes modules dir")
        return d

    def _module_dir(self, name: str, staging: bool = False) -> Path:
        """A deployable module's folder, in exactly one root; or, with `staging`, a build waiting for verify.
        `name` is a ModuleName: the request models have checked it."""
        if staging:
            if self.grown_dir is None:
                raise FileNotFoundError("no GROWN_DIR, so nothing is ever staged")
            d = self._inside(self.grown_dir / STAGING, name)
            if not d.is_dir():
                raise FileNotFoundError(f"nothing staged for {name}")
            return d
        found = [d for root in self.roots if (d := self._inside(root, name)).is_dir()]
        if len(found) > 1:
            raise ValueError(f"module {name!r} is in more than one place: {', '.join(map(str, found))}")
        if not found:
            raise FileNotFoundError(f"no module folder: {name}")
        return found[0]

    async def deploy(self, data: dict[str, Any]) -> Deployed:
        name = ModuleRef.model_validate(data).name
        d = self._module_dir(name)
        manifest = load_manifest(d / "manifest.yaml")
        if manifest.name != name:
            raise ManifestError(f"folder '{name}' but manifest.name '{manifest.name}'")
        if manifest.permissions.actuation and name not in self.approved_actuators:
            raise PermissionError(
                f"module '{name}' requests actuation; add it to APPROVED_ACTUATORS after reviewing it"
            )
        async with self._lock:
            await self.registry.upsert(manifest, ModuleStatus.BUILDING, None)
            try:
                image = await asyncio.to_thread(self.docker.build_module, d, manifest)
                info = await asyncio.to_thread(self.docker.run_module, image, manifest)
            except Exception as e:
                await self.registry.set_status(name, ModuleStatus.FAILED)
                await self.bus.publish("sys.module.failed", {"name": name, "error": str(e)})
                raise
            await self.registry.upsert(manifest, ModuleStatus.RUNNING, image)
        await self.bus.publish("sys.module.deployed", {"name": name, "version": manifest.version, "image": image})
        return Deployed(name=name, image=image, status=info.status)

    async def verify(self, data: dict[str, Any]) -> VerifyResult:
        """A module's tests in a throwaway container of the image that would ship (DockerOps.run_tests): the
        builder's independent check, and the only place generated code runs before it is deployed."""
        req = VerifyRequest.model_validate(data)
        name = req.name
        d = self._module_dir(name, staging=req.staging)
        manifest = load_manifest(d / "manifest.yaml")
        if manifest.name != name:
            raise ManifestError(f"folder '{name}' but manifest.name '{manifest.name}'")
        t0 = time.monotonic()
        async with self._verify_lock:
            try:
                image = await asyncio.to_thread(self.docker.build_module, d, manifest, True)
            except Exception as e:  # a requirement that does not install, a Dockerfile that does not build
                return VerifyResult(
                    name=name, passed=False, stage=VerifyStage.BUILD, output=str(e)[-4000:], seconds=_since(t0)
                )
            trial: TrialOutcome | None = None
            try:
                run = await asyncio.to_thread(self.docker.run_tests, image, self.verify_timeout)
                if run.passed and req.trial and req.staging:
                    try:
                        trial = await self._trial(name, image, manifest)
                    except Exception as e:  # Docker, the copy: not the change's fault, and no reason to stop it
                        log.exception("trial of %s could not run", name)
                        trial = TrialOutcome(error=f"{type(e).__name__}: {e}")
            finally:
                await asyncio.to_thread(self.docker.remove_image, image)
        if trial is not None and not trial.passed:
            return VerifyResult(
                name=name,
                passed=False,
                stage=VerifyStage.TRIAL,
                exit_code=run.exit_code,
                output=trial.feedback(),
                seconds=_since(t0),
                trial=trial,
            )
        return VerifyResult(
            name=name,
            passed=run.passed,
            stage=VerifyStage.TESTS,
            exit_code=run.exit_code,
            timed_out=run.timed_out,
            output=run.output,
            seconds=_since(t0),
            trial=trial,
        )

    async def _trial(self, name: str, image: str, manifest: Manifest) -> TrialOutcome | None:
        """A staged change (`image`, its verify image) and the version that runs now, each on its own copy of the
        module's data, through the same plan (trial.py). None when there is no version running from GROWN_DIR to
        compare with. One copy is taken under the deploy lock, the module paused as for a snapshot; the other is a
        copy of that one. The verdict is reached before anything is cleaned up, and cleaning up never changes it."""
        try:
            old_dir = self._module_dir(name)
            old = load_manifest(old_dir / "manifest.yaml")
        except (FileNotFoundError, ManifestError, ValueError):
            return None
        past = await self.requests.recent(name, LOOK_BACK) if self.requests is not None else []
        plan, skipped = plan_for(past, old, manifest)
        body = plan.model_dump_json()
        label = f"trial-{secrets.token_hex(4)}"
        copies: dict[str, str | None] = {}  # each kept as it is made: one that fails leaves none behind
        try:
            async with self._lock:
                copies["old"] = await asyncio.to_thread(self.docker.copy_data, name, f"{label}-old")
            if copies["old"]:
                copies["new"] = await asyncio.to_thread(self.docker.copy_data, name, f"{label}-new", copies["old"])
            before = await self._try_old(old_dir, old, body, copies["old"])
            res = manifest.resources
            run = await asyncio.to_thread(
                self.docker.run_trial, image, body, copies.get("new"), RUN_S, res.memory_mb, res.cpus
            )
            after = read_report(run.output) or _no_report(run)
            outcome = outcome_of(before, after, plan, skipped, old.version, manifest.permissions.network)
        finally:
            for copy in copies.values():
                if copy:
                    await self._quietly(self.docker.remove_volume, copy)
        log.info("trial of %s v%s against v%s: %s", name, manifest.version, old.version, outcome.line())
        return outcome

    async def _try_old(self, old_dir: Path, old: Manifest, body: str, data: str | None) -> TrialReport | None:
        """The version that runs now through the plan, built again from its folder. None when it does not build
        (then only the new one's start is judged); a report that it did not start when it printed none."""
        try:
            image = await asyncio.to_thread(self.docker.build_trial, old_dir, old)
        except Exception as e:  # a requirement that no longer installs: the new version is tried on its own
            log.warning("trial: v%s of %s does not build any more: %s", old.version, old.name, e)
            return None
        try:
            res = old.resources
            run = await asyncio.to_thread(self.docker.run_trial, image, body, data, RUN_S, res.memory_mb, res.cpus)
        finally:
            await self._quietly(self.docker.remove_image, image)
        return read_report(run.output) or _no_report(run)

    @staticmethod
    async def _quietly(fn: Callable[[str], Any], what: str) -> None:
        """Cleaning up after a trial: a failure is logged (sweep takes a volume on the next start), never raised."""
        try:
            await asyncio.to_thread(fn, what)
        except Exception as e:
            log.warning("trial: could not remove %s: %s", what, e)

    async def snapshot(self, data: dict[str, Any]) -> Snapshot:
        """A copy of a module's data volume, before a change build deploys its new version on that data: the way
        back if the new version reads it wrong. Under the deploy lock, so no deploy swaps the container meanwhile."""
        req = SnapshotRequest.model_validate(data)
        async with self._lock:
            volume = await asyncio.to_thread(self.docker.snapshot_data, req.name, req.label)
        if volume:
            log.info("copied %s's data to %s", req.name, volume)
        return Snapshot(name=req.name, volume=volume)

    async def agent(self, data: dict[str, Any]) -> AgentRun:
        """A coding agent on a copy of a staged build (agents.py): the folder as it left it comes back, keys out."""
        req = AgentRequest.model_validate(data)
        name, agent = req.name, req.agent
        recipe = self.agents.get(agent)
        if recipe is None or self.agents_dir is None:
            raise ValueError(f"no agent {agent!r}; one of {', '.join(self.agents) or 'none'}")
        reason = agent_files.not_ready(recipe, self.env)
        if reason:
            raise ValueError(f"{agent} cannot run: {reason}")
        d = self._module_dir(name, staging=True)
        timeout = min(max(req.timeout or self.agent_timeout, 10.0), self.agent_timeout)
        model_env: dict[str, str] = {}
        if recipe.speaks:  # asked for every run: a model chosen in Settings is the next round's model
            model = agent_files.agent_model(agent, recipe, await self._coder_slot(), self._key_env())
            if isinstance(model, str):
                raise ValueError(f"{agent} cannot run: {model}")
            model_env = agent_files.model_env(model)
            log.info("agent %s for %s on %s (%s)", agent, name, model.provider, model.model)
        env = {
            **agent_files.agent_env(recipe, self.env),
            **model_env,
            "MODULE_NAME": name.replace("-", "_"),
            "TZ": self.env.get("MODULE_TZ") or "UTC",
            "HOME": "/home/module",
        }
        hidden = agent_files.secrets(env)
        t0 = time.monotonic()
        async with self._agent_lock:
            if agent not in self._agent_images:
                self._agent_images[agent] = await asyncio.to_thread(
                    self.docker.build_agent_image, agent, self.agents_dir / agent
                )
            work = await asyncio.to_thread(agent_files.pack, d, req.prompt)
            run = await asyncio.to_thread(
                self.docker.run_agent, self._agent_images[agent], work, env, timeout, recipe.memory_mb, recipe.cpus
            )
        left = await asyncio.to_thread(agent_files.unpack, run.archive)
        files = {rel: agent_files.redact(text, hidden) for rel, text in left.files.items()}
        return AgentRun(
            agent=agent,
            name=name,
            exit_code=run.exit_code,
            timed_out=run.timed_out,
            output=agent_files.redact(run.output, hidden),
            files=files,
            skipped=left.skipped,
            skipped_more=left.skipped_more,
            seconds=_since(t0),
        )

    async def list_agents(self, _data: dict[str, Any]) -> AgentList:
        slot = await self._coder_slot() if any(r.speaks for r in self.agents.values()) else None
        return AgentList(agents=agent_files.describe(self.agents, self._key_env(), slot))

    async def _coder_slot(self) -> CoderSlot | str:
        """The gateway's coder slot as it is now, or why it is not known."""
        try:
            # 2 s: the builder waits 5 s for rpc.sys.agents, and must get this reason, not a timeout of its own
            config = await ask(self.bus, "rpc.llm.config", None, GatewaySlots, timeout=2)
        except NoAnswer:
            return "the gateway is not answering, so the coder model is not known"
        except Refused as e:
            return f"the gateway did not say what the coder model is: {e}"
        slot = config.slots.get(self.coder_slot)
        return slot or f"the gateway has no {self.coder_slot!r} slot (services/gateway/providers.yaml)"

    def _key_env(self) -> Mapping[str, str]:
        """The environment with the settings page's keys over it, read now: a key typed there is the next run's."""
        return {**self.env, **self.keys.read()} if self.keys else self.env

    async def stop(self, data: dict[str, Any]) -> Stopped:
        name = ModuleRef.model_validate(data).name
        stopped = await asyncio.to_thread(self.docker.stop_module, name)
        await self.registry.set_status(name, ModuleStatus.STOPPED)
        if stopped:
            await self.bus.publish("sys.module.stopped", {"name": name})
        return Stopped(name=name, stopped=stopped)

    async def remove(self, data: dict[str, Any]) -> Removed:
        """A module gone for good: its container stopped and removed, its data volume copied (`<stack>-data-<name>-
        <label>`, the way back) and then dropped, its images removed and its registry row deleted, so nothing lists it,
        reconcile never brings it back, and a module grown again under its name starts with no data. Stopped first, so
        the copy is of data nothing writes any more (a module that crashes and restarts cannot be paused). Its folder
        is not the supervisor's (GROWN_DIR is read-only here): the builder takes a grown one out after this. A
        hand-written one is refused, since its folder is in the repo. Each step does what is left to do, so asking
        again finishes a removal that failed halfway; one that fails at the copy leaves the module stopped, data kept,
        and says so. Behind a deploy it waits LOCK_WAIT_S at most, then says no: never at work after its caller (the
        builder) has stopped waiting, while a build of the module could start."""
        req = RemoveRequest.model_validate(data)
        name = req.name
        if self._inside(self.modules_dir, name).is_dir():
            raise ValueError(f"{name} is hand-written (modules/{name}): to remove it, delete its folder from the repo")
        retired = any(r.name == name and r.status == ModuleStatus.RETIRED for r in await self.registry.all())
        try:
            async with asyncio.timeout(LOCK_WAIT_S):
                await self._lock.acquire()  # no deploy of it in between
        except TimeoutError:
            raise ValueError(f"another module is being deployed; ask again to delete {name} once it is done") from None
        try:
            stopped = await asyncio.to_thread(self.docker.stop_module, name)
            if not retired:  # what it is, if the copy fails; a retired one stays retired, its name free
                await self.registry.set_status(name, ModuleStatus.STOPPED)
            try:
                copy = await asyncio.to_thread(self.docker.snapshot_data, name, req.label)
            except Exception as e:
                raise ValueError(
                    f"{name} is stopped, but its data could not be copied ({e}), so nothing of it was deleted: ask "
                    "again to finish, or start it again from its page"
                ) from e
            if copy is not None:  # never dropped before it is copied
                await asyncio.to_thread(self.docker.drop_data, name)
            images = await asyncio.to_thread(self.docker.remove_module_images, name)
            listed = await self.registry.remove(name)
        finally:
            self._lock.release()
        log.info("removed %s: data %s, %d images", name, f"copied to {copy}" if copy else "none", images)
        await self.bus.publish("sys.module.removed", {"name": name, "data": copy})
        return Removed(name=name, stopped=stopped, data=copy, listed=listed)

    async def logs(self, data: dict[str, Any]) -> Logs:
        req = LogsRequest.model_validate(data)
        tail = max(1, min(req.tail, 2000))
        return Logs(name=req.name, logs=await asyncio.to_thread(self.docker.logs, req.name, tail))

    async def list(self, _data: dict[str, Any]) -> ModuleList:
        containers = {c.name: c for c in await asyncio.to_thread(self.docker.list_modules)}
        rows = [
            ModuleRow(**r.model_dump(), container=c.status if (c := containers.get(r.name)) else None)
            for r in await self.registry.all()
        ]
        grown = self._folders([self.grown_dir]) if self.grown_dir is not None else []
        return ModuleList(modules=rows, folders=self._folders(self.roots), grown=grown)

    @staticmethod
    def _folders(roots: list[Path]) -> list[str]:
        """Every module folder on disk in these roots, deployed or not: names a build may not take."""
        names = set()
        for root in roots:
            if root.is_dir():
                names |= {d.name for d in root.iterdir() if d.is_dir() and NAME_RE.fullmatch(d.name)}
        return sorted(names)

    async def health(self, _data: dict[str, Any]) -> HealthReport:
        results: dict[str, ModuleHealth] = {}
        for c in await asyncio.to_thread(self.docker.list_modules):
            if c.status != "running":
                results[c.name] = ModuleHealth(ok=False, status=c.status)
                continue
            try:
                reply = await self.bus.request(mod_rpc(c.name, "health"), {}, timeout=2)
                results[c.name] = ModuleHealth.model_validate({"ok": False, **reply})  # no `ok`: not healthy
            except Exception as e:
                results[c.name] = ModuleHealth(ok=False, error=type(e).__name__)
        return HealthReport(modules=results)


def _since(t0: float) -> float:
    return round(time.monotonic() - t0, 1)


def _no_report(run: TestRun) -> TrialReport:
    """A trial container that printed no report: it ran out of time, or died (memory, an import that hangs)."""
    why = "it ran out of time" if run.timed_out else "it printed no report"
    last = run.output.strip().split("\n")[-1] if run.output.strip() else ""
    return TrialReport(started=False, error=one_line(f"{why}: {last}" if last else why, 300))
