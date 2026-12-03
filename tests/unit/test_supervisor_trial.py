"""rpc.sys.verify with `trial`: once a staged change passes its tests, it and the version that runs now each go
through the same plan on their own copy of the module's data. What the old one did and the new one cannot fails
verify at `trial`; the copies are gone afterwards either way, and a trial that cannot run says so without stopping
the change."""

from __future__ import annotations

import yaml

from mycelium_sdk import InMemoryBus
from mycelium_sdk.trial import MARK, CallResult, HookResult, TrialReport
from supervisor.docker_ops import TestRun
from supervisor.registry import MemoryRegistry
from supervisor.service import Supervisor
from supervisor.trial import MemoryRequestLog, PastRequest
from tests.unit.test_supervisor import FakeDocker, grown, write_module

REQUESTS = {
    "add": {"description": "Store one expense.", "params": {"amount": "number"}, "writes": True},
    "summary": {"description": "Spending by category.", "params": {"day": "optional date"}},
}
OLD_IMAGE, NEW_IMAGE = "mycelium/mod-expenses:trial", "mycelium/mod-expenses:verify"


def printed(version: str, calls: list[bool], hooks: dict[str, bool] | None = None, started: bool = True) -> TestRun:
    """What a trial container prints: some logging, then its report."""
    report = TrialReport(
        version=version,
        started=started,
        error=None if started else "OperationalError: no such column: day",
        calls=[
            CallResult(action="summary", ok=ok, error=None if ok else "OperationalError: no such column: day")
            for ok in calls
        ],
        hooks=[
            HookResult(hook=h, ok=ok, error=None if ok else "ValueError: bad month") for h, ok in (hooks or {}).items()
        ],
    )
    return TestRun(exit_code=0, output=f"INFO module expenses started\n{MARK}{report.model_dump_json()}\n")


async def changed(tmp_path, trials: dict, sent: list[PastRequest] | None = None):
    """expenses v0.1.0 in GROWN_DIR, a change to v0.2.0 staged, and the requests it was sent (newest first)."""
    bus, docker = InMemoryBus(), FakeDocker(trials=trials)
    g = grown(tmp_path, True)
    (tmp_path / "modules").mkdir()
    log = MemoryRequestLog(
        {"expenses": sent if sent is not None else [PastRequest(action="summary", args={"day": "2026-11-30"})]}
    )
    s = Supervisor(
        bus=bus,
        docker=docker,
        registry=MemoryRegistry(),
        modules_dir=tmp_path / "modules",
        sdk_dir=tmp_path,
        grown_dir=g,
        requests=log,
    )
    await s.start(build_base=False)
    write_module(g, "expenses", requests=REQUESTS)
    write_module(g / ".staging", "expenses", version="0.2.0", requests=REQUESTS)
    return bus, docker


async def verify(bus, **over):
    return await bus.request("rpc.sys.verify", {"name": "expenses", "staging": True, "trial": True, **over})


async def test_a_change_that_does_what_the_old_version_did_passes_and_says_so(tmp_path):
    bus, docker = await changed(
        tmp_path,
        {OLD_IMAGE: printed("0.1.0", [True, True]), NEW_IMAGE: printed("0.2.0", [True, True], {"21:00": True})},
    )
    reply = await verify(bus)
    assert reply["ok"] and reply["passed"] and reply["stage"] == "tests" and reply["output"] == "3 passed"
    assert reply["trial"]["failures"] == [] and reply["trial"]["calls"] == 2 and reply["trial"]["hooks"] == 1
    assert reply["trial"]["base_version"] == "0.1.0" and reply["trial"]["compared"] is True
    assert docker.calls == [
        "build:expenses:verify",
        "test:mycelium/mod-expenses:verify",
        "copy:expenses",  # the module paused once, for its copy
        "copy:expenses:from-copy",  # and the second copy made from the first
        "build:expenses:trial",  # the version that runs now, from its folder in GROWN_DIR
        f"trial:{OLD_IMAGE}",
        f"rm:{OLD_IMAGE}",
        f"trial:{NEW_IMAGE}",
        "rmvol:old",
        "rmvol:new",
        f"rm:{NEW_IMAGE}",
    ]
    assert docker.built_from[1] == (tmp_path / "grown" / "expenses").resolve() and docker.volumes == set()
    # both versions got the same plan: what was sent, then each read with nothing
    assert (
        docker.plans[0]
        == docker.plans[1]
        == {
            "calls": [
                {"action": "summary", "args": {"day": "2026-11-30"}, "writes": False},
                {"action": "summary", "args": {}, "writes": False},
            ],
            "hooks": True,
            "budget_s": 180.0,
        }
    )


async def test_what_the_old_version_answered_and_the_new_one_cannot_fails_verify_at_trial(tmp_path):
    bus, docker = await changed(
        tmp_path, {OLD_IMAGE: printed("0.1.0", [True, True]), NEW_IMAGE: printed("0.2.0", [False, True])}
    )
    reply = await verify(bus)
    assert reply["ok"] and not reply["passed"] and reply["stage"] == "trial" and reply["exit_code"] == 0
    assert reply["trial"]["failures"] == [
        '`summary` {"day": "2026-11-30"} fails: OperationalError: no such column: day (v0.1.0 answered it)'
    ]
    assert "fails where v0.1.0 works" in reply["output"] and "migrate it in place" in reply["output"]
    assert docker.volumes == set()  # the copies go either way


async def test_a_new_version_that_does_not_start_on_the_data_fails(tmp_path):
    bus, _ = await changed(
        tmp_path, {OLD_IMAGE: printed("0.1.0", [True]), NEW_IMAGE: printed("0.2.0", [], started=False)}
    )
    reply = await verify(bus)
    assert reply["stage"] == "trial" and reply["trial"]["failures"] == [
        "it does not start: OperationalError: no such column: day"
    ]

    bus, _ = await changed(tmp_path / "silent", {OLD_IMAGE: printed("0.1.0", [True])})  # killed: no report at all
    reply = await verify(bus)
    assert reply["stage"] == "trial" and reply["trial"]["failures"] == ["it does not start: it printed no report"]


async def test_an_old_version_that_no_longer_builds_leaves_the_start_as_the_only_check(tmp_path):
    bus, docker = await changed(tmp_path, {"fail_old_build": True, NEW_IMAGE: printed("0.2.0", [False, True])})
    reply = await verify(bus)
    assert reply["passed"] and reply["trial"]["compared"] is False and reply["trial"]["failures"] == []
    assert f"trial:{OLD_IMAGE}" not in docker.calls and docker.volumes == set()


async def test_no_trial_without_passing_tests_a_staged_change_and_an_old_version(tmp_path):
    bus, docker = await changed(tmp_path, {NEW_IMAGE: printed("0.2.0", [False])})
    reply = await bus.request("rpc.sys.verify", {"name": "expenses", "staging": True})  # a new module's verify
    assert reply["passed"] and reply["trial"] is None and "copy:expenses" not in docker.calls

    failing = await changed(tmp_path / "failing", {})
    failing[1].tests = TestRun(exit_code=1, output="FAILED tests/test_x.py::test_total")
    reply = await verify(failing[0])
    assert reply["stage"] == "tests" and reply["trial"] is None and "copy:expenses" not in failing[1].calls

    bus, docker = await changed(tmp_path / "new", {})
    (tmp_path / "new" / "grown" / "expenses" / "manifest.yaml").unlink()
    (tmp_path / "new" / "grown" / "expenses").rmdir()  # nothing runs from GROWN_DIR yet: nothing to compare with
    reply = await verify(bus)
    assert reply["passed"] and reply["trial"] is None


async def test_a_trial_that_cannot_run_says_so_and_the_change_goes_on(tmp_path):
    bus, docker = await changed(tmp_path, {})

    def full(name, label):
        raise RuntimeError("no space left on device")

    docker.copy_data = full
    reply = await verify(bus)
    assert reply["passed"] and reply["stage"] == "tests"
    assert reply["trial"]["error"] == "RuntimeError: no space left on device"

    made = []

    def second_fails(
        name, label, source=None
    ):  # the first copy is made, the second is not: the first does not stay behind
        if made:
            raise RuntimeError("no space left on device")
        made.append(f"mycelium-data-{name}-{label}")
        docker.volumes.add(made[-1])
        return made[-1]

    docker.copy_data = second_fails
    reply = await verify(bus)
    assert reply["trial"]["error"] == "RuntimeError: no space left on device" and docker.volumes == set()


async def test_a_module_without_data_is_tried_on_an_empty_folder(tmp_path):
    bus, docker = await changed(tmp_path, {})
    write_module(tmp_path / "grown", "fresh", requests=REQUESTS)
    write_module(tmp_path / "grown" / ".staging", "fresh", version="0.2.0", requests=REQUESTS)
    reply = await bus.request("rpc.sys.verify", {"name": "fresh", "staging": True, "trial": True})
    assert reply["ok"] and "rmvol" not in " ".join(docker.calls)  # no copies were made, none to remove


async def test_each_version_runs_with_the_memory_its_manifest_gives_it(tmp_path):
    bus, docker = await changed(tmp_path, {OLD_IMAGE: printed("0.1.0", [True]), NEW_IMAGE: printed("0.2.0", [True])})
    staged = {"name": "expenses", "purpose": "A test module that does a thing.", "version": "0.2.0"}
    staged |= {"requests": REQUESTS, "resources": {"memory_mb": 1536, "cpus": 1.0}}
    (tmp_path / "grown" / ".staging" / "expenses" / "manifest.yaml").write_text(yaml.safe_dump(staged))
    await verify(bus)
    assert docker.limits == [(256, 0.5), (1536, 1.0)]  # the old one's own (the defaults), then the new one's


async def test_cleaning_up_never_changes_the_verdict(tmp_path):
    bus, docker = await changed(
        tmp_path, {OLD_IMAGE: printed("0.1.0", [True, True]), NEW_IMAGE: printed("0.2.0", [False, True])}
    )

    def flaky(volume):
        raise RuntimeError("volume is in use")

    docker.remove_volume = flaky
    reply = await verify(bus)
    assert reply["stage"] == "trial" and not reply["passed"] and reply["trial"]["error"] is None


async def test_an_old_version_that_prints_nothing_leaves_only_the_new_ones_start_to_judge(tmp_path):
    bus, _ = await changed(
        tmp_path, {OLD_IMAGE: TestRun(exit_code=137, output="Killed"), NEW_IMAGE: printed("0.2.0", [False])}
    )
    reply = await verify(bus)
    assert reply["passed"] and reply["trial"]["compared"] is False and reply["trial"]["failures"] == []
