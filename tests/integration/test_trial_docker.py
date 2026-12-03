"""Real Docker: a change tried on a copy of the module's data before it replaces the running version.

notes v0.1.0 keeps a list of strings in its data volume; the change to v0.2.0 passes its own test but reads every
note as a dict. The real supervisor copies the volume twice, runs each version on its copy in the sealed container,
and verify fails at `trial` with what broke; the volume itself is as it was, and the copies and images are gone.
"""

import json
import shutil

import pytest
import yaml

from mycelium_sdk import InMemoryBus
from supervisor.registry import MemoryRegistry
from supervisor.service import Supervisor
from supervisor.trial import MemoryRequestLog, PastRequest
from tests.integration.test_verify_docker import STACK, _docker_up
from tests.unit.builder_fakes import REPO
from tests.unit.test_trial import MANIFEST, NEW, OLD

pytestmark = [pytest.mark.integration, pytest.mark.skipif(not _docker_up(), reason="no Docker daemon")]

TEMPLATE = REPO / "template"


def module(d, code, version):
    (d / "app").mkdir(parents=True)
    (d / "tests").mkdir()
    for rel in ("Dockerfile", "requirements.txt", "pytest.ini", "tests/conftest.py"):
        shutil.copy(TEMPLATE / rel, d / rel)
    (d / "app" / "__init__.py").write_text("")
    (d / "app" / "main.py").write_text(code)
    (d / "tests" / "test_notes.py").write_text("def test_it_imports():\n    from app.main import build  # noqa: F401\n")
    (d / "manifest.yaml").write_text(yaml.safe_dump({**MANIFEST, "version": version}))


async def test_a_change_that_cannot_read_the_old_data_fails_its_trial(tmp_path):
    from supervisor.docker_ops import TRIAL_LABEL, RealDockerOps

    ops = RealDockerOps("nats://nowhere:4222", "none", "none", stack=STACK, tz="Asia/Taipei")
    ops.ensure_base_image(REPO / "sdk")
    volume = f"{STACK}-data-notes"
    ops.client.volumes.create(volume)
    notes = json.dumps(["buy milk", "call mom"])
    ops.client.containers.run(  # what v0.1.0 wrote, owned by the module user as its own files are
        ops.base_image,
        ["sh", "-c", f"echo '{notes}' > /data/notes.json && chown -R 10001:10001 /data"],
        user="0",
        volumes={volume: {"bind": "/data", "mode": "rw"}},
        remove=True,
    )
    try:
        grown = tmp_path / "grown"
        module(grown / "notes", OLD, "0.1.0")
        module(grown / ".staging" / "notes", NEW, "0.2.0")
        (grown / ".git").mkdir()
        (tmp_path / "modules").mkdir()
        sent = [PastRequest(action="count", args={}), PastRequest(action="add", args={"text": "pay rent"})]
        sup = Supervisor(
            bus=InMemoryBus(),
            docker=ops,
            registry=MemoryRegistry(),
            modules_dir=tmp_path / "modules",
            sdk_dir=REPO / "sdk",
            grown_dir=grown,
            verify_timeout=120,
            requests=MemoryRequestLog({"notes": sent}),
        )

        result = await sup.verify({"name": "notes", "staging": True, "trial": True})

        assert result.stage == "trial" and not result.passed, result.output
        trial = result.trial
        assert trial.compared and trial.base_version == "0.1.0" and trial.calls == 3 and trial.hooks == 2
        assert trial.failures[0].startswith("`count` {} fails: ") and "(v0.1.0 answered it)" in trial.failures[0]
        assert any(f.startswith("the hook every day at 21:00 fails") for f in trial.failures)
        kept = ops.client.containers.run(
            ops.base_image, ["cat", "/data/notes.json"], volumes={volume: {"bind": "/data", "mode": "ro"}}, remove=True
        )
        assert json.loads(kept) == ["buy milk", "call mom"]  # the trial wrote to its copies only
        assert not ops.client.volumes.list(filters={"label": f"{TRIAL_LABEL}={STACK}"})
        assert not ops.client.images.list(name=f"{STACK}/mod-notes")
    finally:
        ops.client.volumes.get(volume).remove(force=True)
