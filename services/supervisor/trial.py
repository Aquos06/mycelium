"""The trial: a change tried on a copy of the module's real data before it replaces the version that runs now.

Verify shows the new version passes its own tests; the trial shows it still does what the old one did, with
Hansen's data. Both versions run in sealed containers (mycelium_sdk.trial), each on its own copy of the data volume,
through the same plan: the requests the module was really sent (the tracer logs every one), newest first up to
TRIAL_CALLS and replayed oldest first, each request again with nothing when it takes nothing and only reads, then
each hook once. A request the old version answered and the new one cannot, a hook the new one fails (or no longer
has a handler for) where the old one ran, and a new version that does not start, are the change's failure: the round
fails with what broke, and the module is not touched.

A request the change no longer has, or whose fields no longer fit it (a field renamed on purpose), is not sent: Main
reads the new description and asks in the new way. A write the new version refuses on purpose (an answer that says
no, not an exception or a hang) is its right: a change may be "no duplicates", and the copy already holds every
replayed write. Without an old version to compare with (it does not build), the trial shows only how the new one
does on the data; when neither starts in the trial, it shows nothing.
"""

from __future__ import annotations

import json
from typing import Any, Protocol

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine

from mycelium_sdk import Manifest
from mycelium_sdk.db.core import events
from mycelium_sdk.manifest import RequestSpec
from mycelium_sdk.subjects import mod_rpc
from mycelium_sdk.text import one_line
from mycelium_sdk.trial import TrialCall, TrialOutcome, TrialPlan, TrialReport
from mycelium_sdk.views import is_write

TRIAL_CALLS = 30  # past requests replayed, at most
RUN_S = 240.0  # one version's run through the plan, at most: the container is stopped then
BUDGET_S = 180.0  # what the plan may take before the rest is not tried (start, stop and the report fit in RUN_S)
LOOK_BACK = 400  # requests read from the log for them, newest first (a page asks the same few again and again)
ARGS_SHOWN = 160  # of a request's fields, in a failure
ARGS_MAX = 2000  # a request whose fields are longer is not replayed: the plan goes to the container in a variable


class PastRequest(BaseModel):
    """A request the module was sent: its action and what came with it."""

    action: str
    args: dict[str, Any] = Field(default_factory=dict)


class RequestLog(Protocol):
    async def recent(self, name: str, limit: int) -> list[PastRequest]: ...


class MemoryRequestLog:
    """Tests: the requests each module was sent, newest first."""

    def __init__(self, sent: dict[str, list[PastRequest]] | None = None) -> None:
        self.sent = sent or {}

    async def recent(self, name: str, limit: int) -> list[PastRequest]:
        return self.sent.get(name, [])[:limit]


class PostgresRequestLog:
    """The tracer's `events` table: every request on the bus, `rpc.mod.<name>.<action>` with its fields. The tracer
    files a module's requests under its name (`source`), which is indexed with the time: a module asked rarely is
    still found without reading the whole table."""

    def __init__(self, engine: AsyncEngine) -> None:
        self.engine = engine

    async def recent(self, name: str, limit: int) -> list[PastRequest]:
        prefix = mod_rpc(name, "")
        q = (
            select(events.c.subject, events.c.payload)
            .where(
                events.c.source == name,
                events.c.is_request.is_(True),
                events.c.subject.startswith(prefix, autoescape=True),
                events.c.subject != mod_rpc(name, "health"),  # the supervisor's checks, every few minutes: not use
            )
            .order_by(events.c.ts.desc())
            .limit(limit)
        )
        async with self.engine.connect() as conn:
            rows = (await conn.execute(q)).all()
        out = []
        for subject, payload in rows:
            action = subject[len(prefix) :]
            if action and "." not in action and isinstance(payload, dict):
                out.append(PastRequest(action=action, args=payload))
        return out


def fits(args: dict[str, Any], spec: RequestSpec | None) -> bool:
    """These fields are ones the request takes, with every one it needs. A request with no description takes any."""
    if spec is None:
        return True
    if set(args) - set(spec.params):
        return False
    return {k for k, kind in spec.params.items() if not kind.startswith("optional")} <= set(args)


def plan_for(past: list[PastRequest], old: Manifest, new: Manifest) -> tuple[TrialPlan, int]:
    """The calls both versions get, and how many past requests were left out because the change no longer takes
    them as they were sent. `past` is newest first; the plan sends them oldest first, as they came."""
    both = [a for a in old.requests if a in new.requests and a != "health"]
    seen: set[tuple[str, str]] = set()
    calls: list[TrialCall] = []
    skipped = 0
    for p in past:
        if len(calls) >= TRIAL_CALLS:
            break
        if p.action == "health":
            continue
        if p.action not in both or not fits(p.args, new.request_specs.get(p.action)):
            skipped += 1
            continue
        key = (p.action, json.dumps(p.args, sort_keys=True, default=str))
        if len(key[1]) > ARGS_MAX:
            skipped += 1
            continue
        if key not in seen:
            seen.add(key)
            writes = is_write(p.action, new.request_specs.get(p.action))
            calls.append(TrialCall(action=p.action, args=p.args, writes=writes))
    calls.reverse()
    for action in both:  # each read again with nothing, the way a page or a first question asks
        spec, before = new.request_specs.get(action), old.request_specs.get(action)
        if (action, "{}") in seen or is_write(action, spec) or not (fits({}, spec) and fits({}, before)):
            continue
        calls.append(TrialCall(action=action))
    return TrialPlan(calls=calls, budget_s=BUDGET_S), skipped


def compare(old: TrialReport | None, new: TrialReport, plan: TrialPlan, network: bool = False) -> list[str]:
    """What the new version cannot do that the old one did, each in a line; `plan` is what both were sent. `old` is
    None when the old version could not be built: then only the new one's start counts, and when neither starts in
    the trial it cannot judge either. A hook new in this change has no old run to compare with: its failure counts
    unless the module may use the network (`network`), which the sealed trial does not have."""
    if not new.started:
        if old is not None and not old.started:
            return []
        return [f"it does not start: {new.error or 'no reason given'}"]
    out = []
    compared = old is not None and old.started
    if compared:
        for call, o, n in zip(plan.calls, old.calls, new.calls, strict=False):
            if not (o.tried and n.tried) or not o.ok or n.ok:
                continue
            if call.writes and n.refused:  # a write the change refuses on purpose: it says no, it does not break
                continue
            fields = one_line(json.dumps(call.args, ensure_ascii=False, default=str), ARGS_SHOWN)
            out.append(f"`{call.action}` {fields} fails: {n.error} (v{old.version} answered it)")
    if not compared:
        return out
    before = {h.hook: h for h in old.hooks}
    for h in new.hooks:
        o = before.get(h.hook)
        if not h.tried or (o is not None and not o.tried):
            continue
        when = "every day at " + h.hook if ":" in h.hook else h.hook
        if not h.ran:  # declared, and the new code dropped its handler: the job stops running after the deploy
            if o is not None and o.ran:
                out.append(f"the hook {when} has no handler any more (v{old.version} ran it)")
            continue
        if h.ok:
            continue
        if o is not None and o.ran:
            if o.ok:
                out.append(f"the hook {when} fails: {h.error} (v{old.version} ran it)")
        elif not network:
            out.append(f"the hook {when} fails: {h.error} (new in this version)")
    return out


def outcome_of(
    old: TrialReport | None, new: TrialReport, plan: TrialPlan, skipped: int, base: str, network: bool = False
) -> TrialOutcome:
    """The trial in numbers and failures, as the round tells it."""
    untried = sum(not c.tried for c in new.calls) + sum(not h.tried for h in new.hooks)
    return TrialOutcome(
        calls=sum(c.tried for c in new.calls),
        hooks=sum(h.tried and h.ran for h in new.hooks),
        untried=untried,
        compared=old is not None and old.started,
        skipped=skipped,
        failures=compare(old, new, plan, network),
        base_version=base,
    )
