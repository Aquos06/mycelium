"""A module tried on a copy of its real data, before a change replaces the version that runs now.

The supervisor runs this in a sealed container of each version's image, the old one and the new one, each on its
own copy of the module's data volume: `python -m mycelium_sdk.trial`, the plan in TRIAL_PLAN. It starts the module on
an in-memory bus with its schedules off, so nothing it does reaches the real one (no events, no notices) and nothing
runs that the plan did not ask for; sends it the requests it was really sent, oldest first; runs each hook its
manifest declares once; and prints what happened as one line, `TRIAL_REPORT <json>`, in ASCII so no character in a
request can split it. A plan has a time budget: what is left when it runs out is reported as not tried, so a run
always ends with its report. The supervisor compares the two reports (compare, in the supervisor's trial.py): what
the old version did and the new one cannot is the change's failure, found before Hansen's module is touched.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
from collections.abc import Awaitable, Callable
from typing import Any

from pydantic import BaseModel, Field

from .bus import InMemoryBus
from .module import ContractViolation, Module, RequestHandler
from .subjects import OBSERVE
from .text import one_line

MARK = "TRIAL_REPORT "  # the line the report is on, among whatever else the module prints
ANSWER_S = 10.0  # a request, as Main waits for one
HOOK_S = 30.0  # a hook
STOP_S = 5.0  # the module's own stop, after the plan
ERROR_KEPT = 300  # of an error's text
FAILURE_SHOWN = 160  # of the first failure, in a round's line

__all__ = [
    "MARK",
    "CallResult",
    "HookResult",
    "TrialCall",
    "TrialOutcome",
    "TrialPlan",
    "TrialReport",
    "read_report",
    "run",
]


class TrialCall(BaseModel):
    """A request the module was sent: its action and what came with it."""

    action: str
    args: dict[str, Any] = Field(default_factory=dict)
    # it changes the data: a change may refuse it on purpose (no duplicates, a limit), but not crash on it
    writes: bool = False


class TrialPlan(BaseModel):
    calls: list[TrialCall] = Field(default_factory=list)  # oldest first, as they were sent
    hooks: bool = True  # run each declared hook once, after the calls
    budget_s: float = Field(default=200.0, gt=0)  # then what is left is not tried, and the report goes out


class CallResult(BaseModel):
    """One call of the plan, in its order (the plan has its fields)."""

    action: str
    ok: bool
    error: str | None = None
    refused: bool = False  # it answered ok false on purpose: no exception, no hang, a handler that said no
    tried: bool = True  # False: the plan's time ran out first


class HookResult(BaseModel):
    hook: str  # "21:00", or "every 3600 s"
    ok: bool
    ran: bool = True  # False: the manifest declares it, but this version has no handler for it
    error: str | None = None
    tried: bool = True


class TrialReport(BaseModel):
    version: str = ""
    started: bool
    error: str | None = None  # why it did not start
    calls: list[CallResult] = Field(default_factory=list)  # one per call of the plan, in its order
    hooks: list[HookResult] = Field(default_factory=list)  # one per hook the manifest declares


class TrialOutcome(BaseModel):
    """What the trial did and what it found: told with the round, and its failures are the next round's feedback."""

    calls: int = 0  # requests sent to each version
    hooks: int = 0  # hooks run in the new version
    untried: int = 0  # calls and hooks the time ran out for
    compared: bool = True  # the old version ran too; False: it showed only how the new one does on the data
    skipped: int = 0  # past requests not sent: the change no longer has them, or their fields no longer fit
    failures: list[str] = Field(default_factory=list)
    base_version: str = ""
    error: str | None = None  # it could not run (Docker, the copy): the change goes on as it would without one

    @property
    def passed(self) -> bool:
        return not self.failures

    def line(self) -> str:
        """One line for the round: "tried on a copy of its data: 12 requests and 1 hook, as v0.1.0 did"."""
        if self.error:
            return f"the trial on a copy of its data could not run: {self.error}"
        if not self.passed:
            more = f" (and {len(self.failures) - 1} more)" if len(self.failures) > 1 else ""
            return f"on a copy of its data, {one_line(self.failures[0], FAILURE_SHOWN)}{more}"
        what = _count(self.calls, "request") + (f" and {_count(self.hooks, 'hook')}" if self.hooks else "")
        late = f"; {self.untried} not tried in time" if self.untried else ""
        if not self.compared:
            return f"it runs on a copy of its data ({what}{late}; v{self.base_version} could not run to compare)"
        return f"tried on a copy of its data: {what}, as v{self.base_version} did{late}"

    def feedback(self) -> str:
        """For the coder: what broke on Hansen's data, and what it means."""
        lines = "\n".join(f"- {f}" for f in self.failures)
        if not self.compared:
            return (
                "Tried on a copy of the module's real data (what the running version wrote, and the requests it "
                f"was really sent), this version fails:\n{lines}\n\nThe data folder is the one the running version "
                "wrote: read it as it is and migrate it in place."
            )
        return (
            f"Tried on a copy of the module's real data (what v{self.base_version} wrote, and the requests it was "
            f"really sent), this version fails where v{self.base_version} works:\n{lines}\n\n"
            f"The data folder is the one v{self.base_version} wrote: read it as it is and migrate it in place, and "
            f"answer what v{self.base_version} answered (a change may refuse a write on purpose, but not crash on it)."
        )


def _count(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def _cut(text: str) -> str:
    return one_line(str(text), ERROR_KEPT)


class _Watch:
    """The module's request handlers, wrapped to see the exception a failed request hides: the module answers it as
    ok false like a refusal, but a refusal is a choice and an exception is not."""

    def __init__(self, mod: Module) -> None:
        self.crash: str | None = None
        for action, fn in list(mod._requests.items()):
            mod._requests[action] = self._wrap(fn)

    def _wrap(self, fn: RequestHandler) -> RequestHandler:
        async def watched(data: dict[str, Any]) -> dict[str, Any]:
            try:
                return await fn(data)
            except Exception as e:
                self.crash = _cut(f"{type(e).__name__}: {e}")
                raise

        return watched


async def run(plan: TrialPlan, build: Callable[..., Module], manifest_path: str, data_dir: str) -> TrialReport:
    """The module built as its image would run it, on `data_dir`, through the plan. Never raises: a module that does
    not start, a request that fails or hangs, a hook that fails, each is in the report."""
    loop = asyncio.get_running_loop()
    end = loop.time() + plan.budget_s
    bus = InMemoryBus()
    try:
        mod = build(manifest_path=manifest_path, bus=bus, data_dir=data_dir)
        watch = _Watch(mod)
        await asyncio.wait_for(mod.start(schedule=False), ANSWER_S)
    except BaseException as e:  # noqa: BLE001 - whatever it is, it is the answer (a SystemExit in build() too)
        if isinstance(e, KeyboardInterrupt | asyncio.CancelledError):
            raise
        return TrialReport(started=False, error=_cut(f"{type(e).__name__}: {e}"))
    report = TrialReport(version=mod.manifest.version, started=True)
    late = "not tried: the trial's time ran out"
    for call in plan.calls:
        if loop.time() > end:
            report.calls.append(CallResult(action=call.action, ok=False, error=late, tried=False))
        else:
            report.calls.append(await _call(bus, mod, watch, call))
    if plan.hooks:
        hooks = mod.manifest.hooks
        runs: list[tuple[str, Callable[[Any], Awaitable[None]], Any]] = [(t, mod.run_at, t) for t in hooks.daily]
        runs += [(f"every {s} s", mod.run_every, s) for s in hooks.interval_seconds]
        for label, fn, arg in runs:
            if loop.time() > end:
                report.hooks.append(HookResult(hook=label, ok=False, error=late, tried=False))
            else:
                report.hooks.append(await _hook(bus, label, fn, arg))
    try:
        await asyncio.wait_for(mod.stop(), STOP_S)
    except BaseException:  # noqa: BLE001 - the report is what counts
        pass
    return report


async def _call(bus: InMemoryBus, mod: Module, watch: _Watch, call: TrialCall) -> CallResult:
    subject = mod.manifest.rpc_subject(call.action)
    watch.crash = None
    refused = False
    try:
        reply = await asyncio.wait_for(bus.request(subject, call.args, timeout=ANSWER_S), ANSWER_S)
        ok = reply.get("ok") is True
        refused = not ok and watch.crash is None
        error = None if ok else (watch.crash or _cut(reply.get("error") or "ok is not true"))
    except TimeoutError as e:
        ok = False  # the in-memory bus says at once when nothing answers that subject: no handler, not a slow one
        error = "no handler for it" if str(e).startswith("no responders") else f"no answer in {ANSWER_S:g} s"
    except Exception as e:  # noqa: BLE001
        ok, error = False, _cut(f"{type(e).__name__}: {e}")
    return CallResult(action=call.action, ok=ok, error=error, refused=refused)


async def _hook(bus: InMemoryBus, label: str, fn: Callable[[Any], Awaitable[None]], arg: Any) -> HookResult:
    """One hook, run now. The module catches a hook's failure itself and observes it (hook.error): that is how a
    failure shows here. Nothing else runs meanwhile (the schedules are off), so it is this hook's."""
    seen = len(bus.published)
    try:
        await asyncio.wait_for(fn(arg), HOOK_S)
    except ContractViolation:
        return HookResult(hook=label, ok=True, ran=False, error="declared, but no handler")
    except TimeoutError:
        return HookResult(hook=label, ok=False, error=f"still running after {HOOK_S:g} s")
    except Exception as e:  # noqa: BLE001
        return HookResult(hook=label, ok=False, error=_cut(f"{type(e).__name__}: {e}"))
    for subject, data in bus.published[seen:]:
        if subject == OBSERVE and data.get("type") == "hook.error":
            return HookResult(hook=label, ok=False, error=_cut(data.get("summary") or "failed"))
    return HookResult(hook=label, ok=True)


def dumps(report: TrialReport) -> str:
    """The report's line: ASCII, so a character in a request (U+2028 from a phone's paste) cannot split it."""
    return MARK + json.dumps(report.model_dump(mode="json"), ensure_ascii=True)


def read_report(output: str) -> TrialReport | None:
    """The report in what the container printed (its last TRIAL_REPORT line), or None when it printed none."""
    for line in reversed(output.split("\n")):
        if line.startswith(MARK):
            try:
                return TrialReport.model_validate_json(line[len(MARK) :])
            except ValueError:
                return None
    return None


def _out(report: TrialReport) -> None:
    sys.stdout.write(dumps(report) + "\n")
    sys.stdout.flush()


async def _report(plan: TrialPlan, build: Callable[..., Module], manifest: str, data: str) -> None:
    _out(await run(plan, build, manifest, data))
    # out at once: a request that timed out may have left a thread or a task behind, and shutting down would wait
    os._exit(0)


def main() -> None:
    logging.basicConfig(level=os.environ.get("LOG_LEVEL", "WARNING"))
    plan = TrialPlan.model_validate_json(os.environ.get("TRIAL_PLAN") or "{}")
    sys.path.insert(0, os.getcwd())  # /app, the image's WORKDIR: `app.main` as the module's own CMD imports it
    try:
        from app.main import build  # type: ignore[import-not-found]
    except BaseException as e:  # noqa: BLE001 - an import that fails is a module that does not start
        _out(TrialReport(started=False, error=_cut(f"{type(e).__name__}: {e}")))
        return
    manifest = os.environ.get("MODULE_MANIFEST", "/app/manifest.yaml")
    asyncio.run(_report(plan, build, manifest, os.environ.get("MODULE_DATA_DIR", "/data")))


if __name__ == "__main__":
    main()
