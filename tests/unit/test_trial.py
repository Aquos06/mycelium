"""The trial: a change tried beside the version that runs now, each on a copy of the module's data, with the
requests it was really sent and its hooks. The runner (mycelium_sdk.trial) on a real module, in-process and as
`python -m mycelium_sdk.trial` the way the sealed container runs it; then the plan, the comparison and the lines
told with a round (supervisor/trial.py)."""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest
import yaml

from mycelium_sdk import Manifest, Module
from mycelium_sdk import trial as runner
from mycelium_sdk.trial import (
    CallResult,
    HookResult,
    TrialCall,
    TrialOutcome,
    TrialPlan,
    TrialReport,
    read_report,
    run,
)
from supervisor.trial import TRIAL_CALLS, MemoryRequestLog, PastRequest, compare, fits, outcome_of, plan_for

MANIFEST = {
    "name": "notes",
    "version": "0.1.0",
    "purpose": "Keeps notes and counts them.",
    "requests": {
        "add": {"description": "Keep one note.", "params": {"text": "string"}, "writes": True},
        "count": {"description": "How many notes were kept.", "params": {"day": "optional date"}},
        "last": {"description": "The last note kept."},
    },
    "hooks": {"daily": ["21:00"], "interval_seconds": [3600]},
}

# v0.1.0 keeps a list of strings in notes.json
OLD = """
import json
from mycelium_sdk import Module


def build(**kwargs):
    mod = Module(**kwargs)
    path = mod.data_dir / "notes.json"

    def notes():
        return json.loads(path.read_text()) if path.exists() else []

    @mod.on_request("add")
    async def add(data):
        path.write_text(json.dumps([*notes(), data["text"]]))
        return {"kept": len(notes())}

    @mod.on_request("count")
    async def count(data):
        return {"count": len(notes())}

    @mod.on_request("last")
    async def last(data):
        return {"note": (notes() or [""])[-1]}

    @mod.at("21:00")
    async def evening():
        await mod.observe("notes.today", f"{len(notes())} notes", severity="info")

    @mod.every(3600)
    async def hourly():
        return None

    return mod
"""

# v0.2.0 expects dicts ({"text", "day"}): it cannot read what v0.1.0 wrote, and its evening hook breaks too
NEW = OLD.replace('return {"count": len(notes())}', 'return {"count": len([n for n in notes() if n["day"]])}').replace(
    'await mod.observe("notes.today", f"{len(notes())} notes", severity="info")',
    'await mod.observe("notes.today", notes()[0]["text"], severity="info")',
)


def module_dir(root: Path, code: str, **over) -> Path:
    root.mkdir(parents=True)
    (root / "app").mkdir()
    (root / "app" / "__init__.py").write_text("")
    (root / "app" / "main.py").write_text(textwrap.dedent(code))
    (root / "manifest.yaml").write_text(yaml.safe_dump({**MANIFEST, **over}))
    return root


def builder_of(d: Path):
    """app.main.build of the module in `d`, imported fresh (both versions are called `app`)."""
    namespace: dict = {}
    exec(compile((d / "app" / "main.py").read_text(), str(d / "app" / "main.py"), "exec"), namespace)
    return namespace["build"]


def data_from_old(d: Path) -> Path:
    data = d / "data"
    data.mkdir()
    (data / "notes.json").write_text(json.dumps(["buy milk", "call mom"]))
    return data


PLAN = TrialPlan(
    calls=[TrialCall(action="add", args={"text": "pay rent"}), TrialCall(action="count"), TrialCall(action="last")]
)


# ---- the runner ----------------------------------------------------------------------------------------


async def test_the_old_version_on_its_own_data_answers_everything_and_its_hooks_run(tmp_path):
    d = module_dir(tmp_path / "old", OLD)
    report = await run(PLAN, builder_of(d), str(d / "manifest.yaml"), str(data_from_old(tmp_path)))
    assert report.started and report.version == "0.1.0"
    assert [(c.action, c.ok) for c in report.calls] == [("add", True), ("count", True), ("last", True)]
    assert report.hooks == [HookResult(hook="21:00", ok=True), HookResult(hook="every 3600 s", ok=True)]
    assert json.loads((tmp_path / "data" / "notes.json").read_text())[-1] == "pay rent"  # it wrote to its copy


async def test_the_new_version_on_the_same_data_says_what_breaks(tmp_path):
    d = module_dir(tmp_path / "new", NEW, version="0.2.0")
    report = await run(PLAN, builder_of(d), str(d / "manifest.yaml"), str(data_from_old(tmp_path)))
    assert report.started and report.version == "0.2.0"
    count = report.calls[1]
    assert (count.action, count.ok, count.refused) == ("count", False, False)  # it raised: not a refusal
    assert count.error.startswith("TypeError: string indices must be integers")  # the exception, by name
    assert report.calls[0].ok and report.calls[2].ok
    evening = report.hooks[0]
    assert evening.hook == "21:00" and not evening.ok and "string indices must be integers" in evening.error


async def test_a_request_that_hangs_or_a_module_that_does_not_start_is_in_the_report(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "ANSWER_S", 0.2)
    hangs = OLD.replace('return {"note": (notes() or [""])[-1]}', "await asyncio.sleep(5)").replace(
        "import json\n", "import asyncio\nimport json\n", 1
    )
    d = module_dir(tmp_path / "hangs", hangs)
    report = await run(
        TrialPlan(calls=[TrialCall(action="last")]), builder_of(d), str(d / "manifest.yaml"), str(tmp_path)
    )
    assert report.calls == [CallResult(action="last", ok=False, error="no answer in 0.2 s")]

    def broken(**kwargs):
        raise ImportError("No module named 'pandas'")

    report = await run(PLAN, broken, str(d / "manifest.yaml"), str(tmp_path))
    assert report == TrialReport(started=False, error="ImportError: No module named 'pandas'")


async def test_a_declared_hook_without_a_handler_did_not_run(tmp_path):
    d = module_dir(tmp_path / "old", OLD, hooks={"daily": ["07:00", "21:00"]})
    report = await run(TrialPlan(), builder_of(d), str(d / "manifest.yaml"), str(tmp_path))
    # registering @mod.every(3600) is refused now that the manifest drops it: a module that does not start
    assert not report.started and "interval 3600s is not in manifest" in report.error

    no_hourly = OLD.replace("    @mod.every(3600)\n    async def hourly():\n        return None\n", "")
    d = module_dir(tmp_path / "two", no_hourly, hooks={"daily": ["07:00", "21:00"]})
    report = await run(TrialPlan(), builder_of(d), str(d / "manifest.yaml"), str(tmp_path))
    assert report.hooks == [
        HookResult(hook="07:00", ok=True, ran=False, error="declared, but no handler"),
        HookResult(hook="21:00", ok=True),
    ]


async def test_a_refusal_is_told_apart_from_a_crash_and_a_missing_handler(tmp_path):
    refuses = OLD.replace(
        '        path.write_text(json.dumps([*notes(), data["text"]]))\n',
        '        if data["text"] in notes():\n            return {"ok": False, "error": "already kept"}\n'
        '        path.write_text(json.dumps([*notes(), data["text"]]))\n',
    ).replace(
        '    @mod.on_request("last")\n    async def last(data):\n        return {"note": (notes() or [""])[-1]}\n', ""
    )
    d = module_dir(tmp_path / "new", refuses, version="0.2.0")
    plan = TrialPlan(
        calls=[
            TrialCall(action="add", args={"text": "buy milk"}, writes=True),  # in the data already: refused
            TrialCall(action="add", args={}, writes=True),  # no text: a KeyError
            TrialCall(action="last"),  # declared, no handler any more
        ]
    )
    report = await run(plan, builder_of(d), str(d / "manifest.yaml"), str(data_from_old(tmp_path)))
    assert report.calls == [
        CallResult(action="add", ok=False, error="already kept", refused=True),
        CallResult(action="add", ok=False, error="KeyError: 'text'"),
        CallResult(action="last", ok=False, error="no handler for it"),
    ]


async def test_the_schedules_stay_off_so_only_the_plan_runs(tmp_path):
    """A module's hooks would fire on their own beside the replayed requests: in the trial each runs once, when
    the plan says."""
    every_10s = OLD.replace("@mod.every(3600)", "@mod.every(10)")
    d = module_dir(tmp_path / "old", every_10s, hooks={"daily": ["21:00"], "interval_seconds": [10]})
    built = []

    def build(**kwargs):
        built.append(builder_of(d)(**kwargs))
        return built[-1]

    report = await run(TrialPlan(hooks=False), build, str(d / "manifest.yaml"), str(tmp_path))
    assert report.started and built[0]._tasks == [] and report.hooks == []


async def test_what_the_time_has_run_out_for_is_not_tried_and_the_report_still_comes(tmp_path):
    d = module_dir(tmp_path / "old", OLD)
    plan = TrialPlan(calls=[TrialCall(action="count")] * 3, budget_s=0.000001)
    report = await run(plan, builder_of(d), str(d / "manifest.yaml"), str(tmp_path))
    assert report.started and [c.tried for c in report.calls] == [False, False, False]
    assert [h.tried for h in report.hooks] == [False, False]


def test_the_runner_as_the_sealed_container_runs_it(tmp_path):
    """`python -m mycelium_sdk.trial` in the module's folder, the plan in TRIAL_PLAN: the report is its last line."""
    d = module_dir(tmp_path / "new", NEW, version="0.2.0")
    env = {
        **os.environ,
        "TRIAL_PLAN": PLAN.model_dump_json(),
        "MODULE_MANIFEST": str(d / "manifest.yaml"),
        "MODULE_DATA_DIR": str(data_from_old(tmp_path)),
    }
    p = subprocess.run(
        [sys.executable, "-m", "mycelium_sdk.trial"], cwd=d, env=env, capture_output=True, text=True, timeout=60
    )
    assert p.returncode == 0, p.stderr
    report = read_report(p.stdout)
    assert report is not None and report.started and [c.ok for c in report.calls] == [True, False, True]

    # an import that fails is a module that does not start (a name nothing installs: pandas is in the dev venv now)
    (d / "app" / "main.py").write_text("import a_package_nobody_installed\n")
    p = subprocess.run(
        [sys.executable, "-m", "mycelium_sdk.trial"], cwd=d, env=env, capture_output=True, text=True, timeout=60
    )
    report = read_report(p.stdout)
    assert report is not None and not report.started and "a_package_nobody_installed" in report.error


def test_the_report_survives_long_requests_and_a_line_separator_in_one(tmp_path):
    """The report carries no request fields (the plan has them), and is ASCII: 30 long journal entries, or a note
    pasted from a phone with U+2028 in it, cannot lose it."""
    d = module_dir(tmp_path / "old", OLD)
    plan = TrialPlan(
        calls=[TrialCall(action="add", args={"text": f"entry {i} " + "word " * 240}, writes=True) for i in range(30)]
        + [TrialCall(action="add", args={"text": "line one\u2028line two"}, writes=True), TrialCall(action="last")]
    )
    env = {
        **os.environ,
        "TRIAL_PLAN": plan.model_dump_json(),
        "MODULE_MANIFEST": str(d / "manifest.yaml"),
        "MODULE_DATA_DIR": str(data_from_old(tmp_path)),
    }
    p = subprocess.run(
        [sys.executable, "-m", "mycelium_sdk.trial"], cwd=d, env=env, capture_output=True, text=True, timeout=60
    )
    line = [x for x in p.stdout.split("\n") if x.startswith(runner.MARK)][0]
    assert line.isascii() and len(line) < 4000, len(line)
    report = read_report(p.stdout[-4000:])
    assert report is not None and len(report.calls) == 32 and all(c.ok for c in report.calls)


def test_read_report_takes_the_last_report_line_and_nothing_else():
    line = runner.MARK + TrialReport(started=True, version="0.2.0").model_dump_json()
    assert read_report(f"INFO started\n{line}\n").version == "0.2.0"
    assert read_report("Traceback (most recent call last):\n  ...\nMemoryError\n") is None
    assert read_report(runner.MARK + "{not json") is None


# ---- the plan --------------------------------------------------------------------------------------------


def manifest(**over) -> Manifest:
    return Manifest.model_validate({**MANIFEST, **over})


def past(*calls) -> list[PastRequest]:
    return [PastRequest(action=a, args=args) for a, args in calls]


def test_the_plan_replays_what_was_sent_oldest_first_once_each_then_each_read_with_nothing():
    sent = past(  # newest first, as the log reads
        ("count", {"day": "2026-11-30"}),
        ("health", {}),
        ("add", {"text": "call mom"}),
        ("count", {"day": "2026-11-30"}),  # the page asks the same again and again
        ("add", {"text": "buy milk"}),
    )
    plan, skipped = plan_for(sent, manifest(), manifest(version="0.2.0"))
    assert [(c.action, c.args) for c in plan.calls] == [
        ("add", {"text": "buy milk"}),
        ("add", {"text": "call mom"}),
        ("count", {"day": "2026-11-30"}),
        ("count", {}),  # each read again with nothing; `add` writes and needs `text`, so not
        ("last", {}),
    ]
    assert skipped == 0 and plan.hooks


def test_the_plan_leaves_out_what_the_change_no_longer_takes():
    new = manifest(
        version="0.2.0",
        requests={
            "add": {"description": "Keep one note.", "params": {"note": "string"}, "writes": True},  # renamed
            "count": {"description": "How many notes were kept.", "params": {"day": "optional date"}},
        },  # `last` is gone
    )
    sent = past(("last", {}), ("add", {"text": "buy milk"}), ("count", {"day": "2026-11-30"}))
    plan, skipped = plan_for(sent, manifest(), new)
    assert [(c.action, c.args) for c in plan.calls] == [("count", {"day": "2026-11-30"}), ("count", {})]
    assert skipped == 2


def test_the_plan_keeps_the_newest_requests_when_there_are_many():
    sent = past(*[("add", {"text": f"note {i}"}) for i in range(100)])  # note 0 is the newest
    plan, _ = plan_for(sent, manifest(), manifest())
    added = [c.args["text"] for c in plan.calls if c.action == "add"]
    assert len(added) == TRIAL_CALLS and added[0] == f"note {TRIAL_CALLS - 1}" and added[-1] == "note 0"


def test_a_request_too_long_to_send_in_the_plan_is_left_out():
    sent = past(("add", {"text": "x" * 3000}), ("add", {"text": "buy milk"}))
    plan, skipped = plan_for(sent, manifest(), manifest())
    assert [c.args for c in plan.calls if c.action == "add"] == [{"text": "buy milk"}] and skipped == 1


def test_fits():
    spec = manifest().request_specs["count"]
    assert fits({}, spec) and fits({"day": "2026-11-30"}, spec) and not fits({"from": "2026-11-01"}, spec)
    assert not fits({}, manifest().request_specs["add"]) and fits({"anything": 1}, None)


async def test_the_memory_log_answers_newest_first_up_to_the_limit():
    log = MemoryRequestLog({"notes": past(("count", {}), ("last", {}))})
    assert [p.action for p in await log.recent("notes", 1)] == ["count"] and await log.recent("other", 5) == []


# ---- the comparison --------------------------------------------------------------------------------------


COUNTS = TrialPlan(calls=[TrialCall(action="count", args={"day": "2026-11-30"})] * 3)


def report(version: str, calls: list[bool], hooks: dict[str, bool] | None = None) -> TrialReport:
    return TrialReport(
        version=version,
        started=True,
        calls=[CallResult(action="count", ok=ok, error=None if ok else "KeyError: 'day'") for ok in calls],
        hooks=[
            HookResult(hook=h, ok=ok, error=None if ok else "ValueError: bad month") for h, ok in (hooks or {}).items()
        ],
    )


def test_what_the_old_version_did_and_the_new_one_cannot_is_a_failure():
    old = report("0.1.0", [True, False, True], {"21:00": True, "every 3600 s": False})
    new = report("0.2.0", [False, False, True], {"21:00": False, "every 3600 s": False, "07:00": False})
    assert compare(old, new, COUNTS) == [
        '`count` {"day": "2026-11-30"} fails: KeyError: \'day\' (v0.1.0 answered it)',
        "the hook every day at 21:00 fails: ValueError: bad month (v0.1.0 ran it)",
        "the hook every day at 07:00 fails: ValueError: bad month (new in this version)",
    ]  # a request and a hook that failed in v0.1.0 too are not the change's doing


def test_without_an_old_version_to_compare_only_the_start_counts():
    new = report("0.2.0", [False], {"21:00": False})
    assert compare(None, new, COUNTS) == [] and compare(TrialReport(started=False, error="x"), new, COUNTS) == []
    assert compare(None, TrialReport(started=False, error="ModuleNotFoundError: pandas"), COUNTS) == [
        "it does not start: ModuleNotFoundError: pandas"
    ]
    # neither starts in the trial (the old one runs fine outside it): nothing the trial can judge
    stuck = TrialReport(started=False, error="it ran out of time")
    assert compare(stuck, stuck, COUNTS) == []


def test_a_write_the_change_refuses_on_purpose_is_its_right_a_crash_is_not():
    """Change: "don't let me add the same expense twice". The copy holds every replayed `add` already, so the new
    version says no to each: that is the change working. Crashing on one is not."""
    plan = TrialPlan(calls=[TrialCall(action="add", args={"text": "buy milk"}, writes=True)] * 2 + COUNTS.calls[:1])
    old = TrialReport(
        version="0.1.0",
        started=True,
        calls=[CallResult(action="add", ok=True)] * 2 + [CallResult(action="count", ok=True)],
    )
    new = TrialReport(
        version="0.2.0",
        started=True,
        calls=[
            CallResult(action="add", ok=False, error="already kept", refused=True),
            CallResult(action="add", ok=False, error="KeyError: 'amount'"),
            CallResult(action="count", ok=False, error="not today", refused=True),  # a read that says no now
        ],
    )
    assert compare(old, new, plan) == [
        '`add` {"text": "buy milk"} fails: KeyError: \'amount\' (v0.1.0 answered it)',
        '`count` {"day": "2026-11-30"} fails: not today (v0.1.0 answered it)',
    ]


def test_a_hook_the_new_code_dropped_fails_and_a_new_hook_is_judged_unless_it_needs_the_network():
    old = TrialReport(version="0.1.0", started=True, hooks=[HookResult(hook="21:00", ok=True)])
    new = TrialReport(
        version="0.2.0",
        started=True,
        hooks=[
            HookResult(hook="21:00", ok=True, ran=False, error="declared, but no handler"),
            HookResult(hook="08:00", ok=False, error="ValueError: invalid literal for int()"),
        ],
    )
    assert compare(old, new, TrialPlan()) == [
        "the hook every day at 21:00 has no handler any more (v0.1.0 ran it)",
        "the hook every day at 08:00 fails: ValueError: invalid literal for int() (new in this version)",
    ]
    # a module that may use the network: its new hook cannot work in the sealed trial, so it is not judged
    assert compare(old, new, TrialPlan(), network=True) == [
        "the hook every day at 21:00 has no handler any more (v0.1.0 ran it)"
    ]


def test_what_one_version_had_no_time_for_is_not_compared():
    old = report("0.1.0", [True, True, True])
    new = report("0.2.0", [False, False, False])
    new.calls[1].tried = new.calls[2].tried = False
    assert len(compare(old, new, COUNTS)) == 1
    outcome = outcome_of(old, new, COUNTS, 0, "0.1.0")
    assert outcome.calls == 1 and outcome.untried == 2


def test_the_outcome_in_a_line_and_as_feedback():
    passed = TrialOutcome(calls=12, hooks=1, base_version="0.1.0")
    assert passed.passed and passed.line() == "tried on a copy of its data: 12 requests and 1 hook, as v0.1.0 did"
    late = TrialOutcome(calls=12, untried=3, base_version="0.1.0")
    assert late.line() == "tried on a copy of its data: 12 requests, as v0.1.0 did; 3 not tried in time"
    alone = TrialOutcome(calls=1, compared=False, base_version="0.1.0")
    assert alone.line() == "it runs on a copy of its data (1 request; v0.1.0 could not run to compare)"
    lonely = TrialOutcome(compared=False, base_version="0.1.0", failures=["it does not start: ImportError: pandas"])
    assert "fails where" not in lonely.feedback() and "this version fails:\n- it does not start" in lonely.feedback()
    long = TrialOutcome(base_version="0.1.0", failures=["`summary` " + "x" * 600, "b", "c"])
    assert long.line().endswith("… (and 2 more)") and len(long.line()) < 200
    broke = TrialOutcome(
        calls=3, base_version="0.1.0", failures=["`count` {} fails: KeyError (v0.1.0 answered it)", "b"]
    )
    assert not broke.passed
    assert broke.line() == "on a copy of its data, `count` {} fails: KeyError (v0.1.0 answered it) (and 1 more)"
    assert "- `count` {} fails" in broke.feedback() and "migrate it in place" in broke.feedback()
    stuck = TrialOutcome(error="APIError: no space left on device")
    assert (
        stuck.passed
        and stuck.line() == "the trial on a copy of its data could not run: APIError: no space left on device"
    )


def test_a_module_built_by_the_runner_never_reaches_the_real_bus(tmp_path):
    """The runner gives the module an in-memory bus: whatever it emits or observes stays in the container."""
    d = module_dir(tmp_path / "old", OLD)
    built: list[Module] = []

    def build(**kwargs):
        built.append(builder_of(d)(**kwargs))
        return built[-1]

    asyncio.run(run(TrialPlan(), build, str(d / "manifest.yaml"), str(tmp_path)))
    assert type(built[0].bus).__name__ == "InMemoryBus"


@pytest.mark.parametrize("label", ["21:00", "every 3600 s"])
def test_hook_labels_read_as_hansen_reads_them(label):
    line = compare(report("0.1.0", [], {label: True}), report("0.2.0", [], {label: False}), TrialPlan())[0]
    assert line.startswith("the hook every day at 21:00" if ":" in label else "the hook every 3600 s")
