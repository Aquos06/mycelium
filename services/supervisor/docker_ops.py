"""Thin wrapper around the Docker SDK. The only code in the system that touches Docker.

Kept behind a small interface so the supervisor's logic can be unit-tested with a fake.
Everything is namespaced by STACK so dev / staging / production can share one Docker host.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Protocol

from pydantic import BaseModel, ConfigDict

from mycelium_sdk import Manifest

log = logging.getLogger("mycelium.supervisor.docker")

LABEL = "mycelium.module"
STACK_LABEL = "mycelium.stack"
# a verify run and a coding agent are not modules: their images and containers never carry LABEL or STACK_LABEL
# (a container inherits its image's labels), so list_modules and health never see them. Their containers carry
# the stack as the label's value: dev, staging and production share one Docker host, and each sweeps its own.
VERIFY_LABEL = "mycelium.verify"
AGENT_LABEL = "mycelium.agent"
DATA_LABEL = "mycelium.data"  # on a copy of a module's data volume: the module it was taken from
TRIAL_LABEL = "mycelium.trial"  # on a trial's throwaway copy of a module's data: the stack, so sweep finds it
VERIFY_COMMAND = ["python", "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests"]
TRIAL_COMMAND = ["python", "-m", "mycelium_sdk.trial"]
OUTPUT_TAIL = 4000


class ContainerInfo(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    status: str
    image: str


class TestRun(BaseModel):
    """A module's tests, run once in a throwaway container (DockerOps.run_tests)."""

    __test__ = False  # not a pytest class, whatever its name

    exit_code: int
    output: str  # the tail of what pytest printed
    timed_out: bool = False

    @property
    def passed(self) -> bool:
        return self.exit_code == 0 and not self.timed_out


class AgentResult(BaseModel):
    """One coding agent run (DockerOps.run_agent): how it ended, what it printed, the folder it left (a tar)."""

    exit_code: int
    output: str
    timed_out: bool = False
    archive: bytes = b""


class DockerOps(Protocol):
    def ensure_base_image(self, sdk_dir: Path) -> None: ...
    def build_module(self, module_dir: Path, manifest: Manifest, verify: bool = False) -> str: ...
    def run_tests(self, image: str, timeout: float) -> TestRun: ...
    def remove_image(self, image: str) -> None: ...
    def build_agent_image(self, name: str, context: Path) -> str: ...
    def sweep(self) -> int: ...
    def run_agent(
        self, image: str, work: bytes, env: dict[str, str], timeout: float, memory_mb: int, cpus: float
    ) -> AgentResult: ...
    def run_module(self, image: str, manifest: Manifest) -> ContainerInfo: ...
    def snapshot_data(self, name: str, label: str) -> str | None: ...
    def build_trial(self, module_dir: Path, manifest: Manifest) -> str: ...
    def copy_data(self, name: str, label: str, source: str | None = None) -> str | None: ...
    def run_trial(
        self, image: str, plan: str, data: str | None, timeout: float, memory_mb: int, cpus: float
    ) -> TestRun: ...
    def remove_volume(self, volume: str) -> None: ...
    def drop_data(self, name: str) -> bool: ...
    def remove_module_images(self, name: str) -> int: ...
    def stop_module(self, name: str) -> bool: ...
    def logs(self, name: str, tail: int = 100) -> str: ...
    def list_modules(self) -> list[ContainerInfo]: ...


class RealDockerOps:
    def __init__(
        self, nats_url: str, bus_network: str, internet_network: str, stack: str = "mycelium", tz: str = "UTC"
    ) -> None:
        import docker  # lazy: unit tests use a fake

        self.client = docker.from_env()
        self.nats_url = nats_url  # what modules connect with: the `module` login, never the services' one
        self.bus_network = bus_network  # internal network: bus only, no internet
        self.internet_network = internet_network  # attached only when permissions.network
        self.stack = stack
        self.tz = tz  # every module's TZ: mod.today() is the user's day
        self.base_image = f"{stack}/module-base:latest"

    def ensure_base_image(self, sdk_dir: Path) -> None:
        log.info("building %s from %s", self.base_image, sdk_dir)
        self.client.images.build(path=str(sdk_dir), tag=self.base_image, rm=True)

    def build_module(self, module_dir: Path, manifest: Manifest, verify: bool = False) -> str:
        """The module's image. `verify` tags it apart (`:verify`), so testing never replaces a running version."""
        tag = f"{self.stack}/mod-{manifest.name}:{'verify' if verify else manifest.version}"
        labels = {VERIFY_LABEL: manifest.name} if verify else {LABEL: manifest.name, STACK_LABEL: self.stack}
        self._build(module_dir, tag, labels)
        return tag

    def build_trial(self, module_dir: Path, manifest: Manifest) -> str:
        """The version that runs now, built again FROM today's base for a trial (`:trial`): the same SDK as the new
        version's verify image, so the two are compared on their own code alone. Never a module image (no LABEL)."""
        tag = f"{self.stack}/mod-{manifest.name}:trial"
        self._build(module_dir, tag, {VERIFY_LABEL: manifest.name})
        return tag

    def _build(self, context: Path, tag: str, labels: dict[str, str]) -> None:
        import docker

        try:
            self.client.images.build(
                path=str(context), tag=tag, rm=True, buildargs={"BASE_IMAGE": self.base_image}, labels=labels
            )
        except docker.errors.BuildError as e:  # the log says why (a requirement that does not install)
            lines = "".join(str(c.get("stream") or c.get("error") or "") for c in e.build_log or [])
            raise RuntimeError(f"{e.msg}\n{lines[-OUTPUT_TAIL:]}") from e

    def run_tests(self, image: str, timeout: float) -> TestRun:
        """The module's own tests in the image that would ship, with nothing to reach and nothing to read: no
        network, no environment beyond TZ (no NATS_URL, no keys), a read-only filesystem with a small /tmp,
        no capabilities, bounded memory and processes. Generated code runs nowhere else before deploy."""
        c = self.client.containers.run(
            image,
            command=VERIFY_COMMAND,
            detach=True,
            network_mode="none",
            environment={"TZ": self.tz, "PYTHONDONTWRITEBYTECODE": "1"},
            mem_limit="512m",
            nano_cpus=int(1e9),
            pids_limit=256,
            cap_drop=["ALL"],
            security_opt=["no-new-privileges"],
            read_only=True,
            tmpfs={"/tmp": "rw,size=64m"},
            labels={VERIFY_LABEL: self.stack},
        )
        code, timed_out = self._wait(c, timeout)
        try:
            output = c.logs().decode(errors="replace")
        finally:
            c.remove(force=True)
        return TestRun(exit_code=code, output=output[-OUTPUT_TAIL:], timed_out=timed_out)

    def run_trial(
        self, image: str, plan: str, data: str | None, timeout: float, memory_mb: int, cpus: float
    ) -> TestRun:
        """One version of a module through a trial plan (mycelium_sdk.trial), sealed as its tests are, with a copy
        of its data at /data (an empty /data when it has none) and the memory and CPUs its manifest gives it when it
        runs. The report is the last line it prints."""
        volumes = {data: {"bind": "/data", "mode": "rw"}} if data else {}
        tmpfs = {"/tmp": "rw,size=64m,mode=1777"} | ({} if data else {"/data": "rw,size=64m,mode=1777"})
        c = self.client.containers.run(
            image,
            command=TRIAL_COMMAND,
            detach=True,
            network_mode="none",
            environment={"TZ": self.tz, "PYTHONDONTWRITEBYTECODE": "1", "TRIAL_PLAN": plan},
            volumes=volumes,
            mem_limit=f"{memory_mb}m",
            nano_cpus=int(cpus * 1e9),
            pids_limit=256,
            cap_drop=["ALL"],
            security_opt=["no-new-privileges"],
            read_only=True,
            tmpfs=tmpfs,
            labels={VERIFY_LABEL: self.stack},
        )
        code, timed_out = self._wait(c, timeout)
        try:
            output = c.logs().decode(errors="replace")
        finally:
            c.remove(force=True)
        return TestRun(exit_code=code, output=output[-OUTPUT_TAIL * 8 :], timed_out=timed_out)

    def remove_image(self, image: str) -> None:
        import docker

        try:
            self.client.images.remove(image, force=True)
        except docker.errors.ImageNotFound:
            pass

    def build_agent_image(self, name: str, context: Path) -> str:
        """A coding agent's image, FROM module-base: Python, the SDK and pytest, so it can run the tests itself."""
        tag = f"{self.stack}/coder-{name.replace('_', '-')}:latest"
        self._build(context, tag, {AGENT_LABEL: name})
        return tag

    def sweep(self) -> int:
        """This stack's verify and agent containers a restart left behind (an agent's holds its key), removed on
        start. Never another stack's: theirs may be running now. Best effort: a container Docker cannot remove
        (dead, already going) is logged and left, so the supervisor still starts."""
        gone = 0
        for label in (VERIFY_LABEL, AGENT_LABEL):
            for c in self.client.containers.list(all=True, filters={"label": label}):
                if not self._ours(c.labels.get(label, "")):
                    continue
                try:
                    c.remove(force=True)
                    gone += 1
                except Exception as e:
                    log.warning("could not remove leftover container %s: %s", c.name, e)
        for v in self.client.volumes.list(filters={"label": f"{TRIAL_LABEL}={self.stack}"}):
            try:  # a trial's copy of a module's data, which a restart cut short
                v.remove(force=True)
                gone += 1
            except Exception as e:
                log.warning("could not remove leftover trial volume %s: %s", v.name, e)
        return gone

    def _ours(self, value: str) -> bool:
        """The label's value is the stack; before it was, it was the image tag, which starts with the stack."""
        return value == self.stack or value.startswith(f"{self.stack}/")

    def run_agent(
        self, image: str, work: bytes, env: dict[str, str], timeout: float, memory_mb: int, cpus: float
    ) -> AgentResult:
        """A coding agent on a copy of the staged module: `work` (a tar) goes in at /work, the folder comes back
        out as a tar. The default bridge network reaches its model and the internet, never the mesh: no NATS,
        no Postgres. Not root, no capabilities, bounded memory, CPU and processes; removed afterwards."""
        c = self.client.containers.create(
            image,
            detach=True,
            environment=env,
            working_dir="/work/module",
            network_mode="bridge",
            mem_limit=f"{memory_mb}m",
            nano_cpus=int(cpus * 1e9),
            pids_limit=512,
            cap_drop=["ALL"],
            security_opt=["no-new-privileges"],
            labels={AGENT_LABEL: self.stack},
        )
        try:
            c.put_archive("/work", work)
            c.start()
            code, timed_out = self._wait(c, timeout)
            output = c.logs().decode(errors="replace")
            chunks, _ = c.get_archive("/work/module")
            archive = b"".join(chunks)
        finally:
            c.remove(force=True)
        return AgentResult(exit_code=code, output=output[-OUTPUT_TAIL:], timed_out=timed_out, archive=archive)

    @staticmethod
    def _wait(c, timeout: float) -> tuple[int, bool]:
        try:
            return int(c.wait(timeout=timeout).get("StatusCode", 1)), False
        except Exception:  # the client's read timeout: it ran too long
            try:
                c.kill()
            except Exception:  # it ended just now; remove() still cleans up
                pass
            return -1, True

    def _container_name(self, name: str) -> str:
        return f"{self.stack}-mod-{name}"

    def stop_module(self, name: str) -> bool:
        import docker

        try:
            c = self.client.containers.get(self._container_name(name))
        except docker.errors.NotFound:
            return False
        c.stop(timeout=10)
        c.remove()
        return True

    def _data_volume(self, name: str) -> str:
        return f"{self.stack}-data-{name}"

    def snapshot_data(self, name: str, label: str) -> str | None:
        """A copy of the module's data volume, `<stack>-data-<name>-<label>`, taken before a change deploys; None
        when the module has no data volume yet. The module is paused while it copies, so the copy is what a crash at
        that moment would leave (SQLite recovers from that), then it runs on. The copy runs in a throwaway
        module-base container as root (the files are the module user's), with no network."""
        return self._copy(name, label, {DATA_LABEL: name, STACK_LABEL: self.stack})

    def copy_data(self, name: str, label: str, source: str | None = None) -> str | None:
        """A trial's throwaway copy of the module's data (`<stack>-data-<name>-<label>`), taken as a snapshot is
        (the module paused while it copies); or, from `source`, a copy of that copy, with the module left running.
        None when there is nothing to copy. Removed after the trial (remove_volume), or by sweep after a restart."""
        return self._copy(name, label, {TRIAL_LABEL: self.stack}, source)

    def remove_volume(self, volume: str) -> None:
        import docker

        try:
            self.client.volumes.get(volume).remove(force=True)
        except docker.errors.NotFound:
            pass

    def _copy(self, name: str, label: str, labels: dict[str, str], source: str | None = None) -> str | None:
        import docker

        live = source is None  # the module's own volume: paused while it copies; a copy of it needs no pause
        source = source or self._data_volume(name)
        try:
            self.client.volumes.get(source)
        except docker.errors.NotFound:
            return None
        target = f"{self._data_volume(name)}-{label}"
        self.client.volumes.create(target, labels=labels)
        running = None
        try:
            if live:
                running = self.client.containers.get(self._container_name(name))
                running = running if running.status == "running" else None
        except docker.errors.NotFound:
            running = None
        if running is not None:
            running.pause()
        try:
            self.client.containers.run(
                self.base_image,
                ["sh", "-c", "cp -a /from/. /to/"],
                user="0",
                network_mode="none",
                volumes={source: {"bind": "/from", "mode": "ro"}, target: {"bind": "/to", "mode": "rw"}},
                labels={VERIFY_LABEL: self.stack},  # swept on start if a restart cuts it short
                remove=True,
            )
        except Exception:
            self.client.volumes.get(target).remove(force=True)  # half a copy is no copy
            raise
        finally:
            if running is not None:
                running.unpause()
        return target

    def drop_data(self, name: str) -> bool:
        """The module's data volume, gone: only once it is copied (snapshot_data) and its container removed. False
        when it had none."""
        import docker

        try:
            volume = self.client.volumes.get(self._data_volume(name))
        except docker.errors.NotFound:
            return False
        volume.remove()  # no force: a container still using it is an error to see, not data to lose
        return True

    def remove_module_images(self, name: str) -> int:
        """Every image this stack built for the module, one per version it ran. Best effort: one Docker will not
        remove (another tag still uses it) is logged and left; it holds no data."""
        gone = 0
        for image in self.client.images.list(filters={"label": [f"{LABEL}={name}", f"{STACK_LABEL}={self.stack}"]}):
            try:
                self.client.images.remove(image.id, force=True)
                gone += 1
            except Exception as e:
                log.warning("could not remove image %s of %s: %s", image.id, name, e)
        return gone

    def run_module(self, image: str, manifest: Manifest) -> ContainerInfo:
        self.stop_module(manifest.name)
        c = self.client.containers.run(
            image,
            name=self._container_name(manifest.name),
            detach=True,
            network=self.bus_network,
            environment={"NATS_URL": self.nats_url, "MODULE": manifest.name, "TZ": self.tz},
            volumes={self._data_volume(manifest.name): {"bind": "/data", "mode": "rw"}},
            mem_limit=f"{manifest.resources.memory_mb}m",
            nano_cpus=int(manifest.resources.cpus * 1e9),
            labels={LABEL: manifest.name, STACK_LABEL: self.stack, "mycelium.version": manifest.version},
            restart_policy={"Name": "unless-stopped"},
        )
        if manifest.permissions.network:
            self._egress().connect(c)
        c.reload()
        return ContainerInfo(name=manifest.name, status=c.status, image=image)

    def _egress(self):
        """The network a module on the internet is also put on: a bridge of its own with the way out and nothing of
        the stack on it. Never the mesh: there a module would reach Postgres, the gateway and the connectors by
        name. Made the first time it is needed, since no compose service is on it."""
        import docker

        try:
            return self.client.networks.get(self.internet_network)
        except docker.errors.NotFound:
            return self.client.networks.create(self.internet_network, driver="bridge", labels={STACK_LABEL: self.stack})

    def logs(self, name: str, tail: int = 100) -> str:
        c = self.client.containers.get(self._container_name(name))
        return c.logs(tail=tail).decode(errors="replace")

    def list_modules(self) -> list[ContainerInfo]:
        out = []
        for c in self.client.containers.list(all=True, filters={"label": f"{STACK_LABEL}={self.stack}"}):
            out.append(
                ContainerInfo(
                    name=c.labels.get(LABEL, c.name),
                    status=c.status,
                    image=(c.image.tags or ["?"])[0],
                )
            )
        return out
