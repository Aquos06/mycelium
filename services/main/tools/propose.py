"""`propose_module`: draft a module for Hansen to approve.

The planner fills the parts of a spec; code renders SPEC.md in the format of specs/expenses.md and checks
the name. Nothing is built here: a valid proposal ends the turn, Main stores it (proposals.py) and sends a
card with Build it / Not now. Only a tap on Build it starts the build, in code, without the model.
"""

from __future__ import annotations

import asyncio
import re
from typing import Annotated, Any

from pydantic import BaseModel, Field, StringConstraints, field_validator

from mycelium_sdk.manifest import NAME_RE, RESERVED

from .base import Tool, ToolContext

Line = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=400)]
REQUEST = re.compile(r"^[a-z][a-z0-9_-]{0,40}$")  # a request name, as ask_module takes it
# `add {amount: number, day: optional date}: store one expense`: the colons inside the braces are not the separator
ANSWER = re.compile(r"^`?(?P<req>[a-z][a-z0-9_-]{0,40})`?\s*(?P<params>\{[^{}]*\})?\s*:\s*(?P<what>.+)$", re.S)
ADDS = ("add", "log", "record")  # a request that takes one entry from Main
NETWORK_MIN = 12  # characters of `network`: a source named, not a yes
CARD_LINES = 6  # behaviour lines shown on the card; the spec keeps them all


def split_lines(v: Any) -> Any:
    """One line per item. A model that sends one block of text instead of a list, or a list whose item holds several
    lines (written as `\\n`, escaped once too often: Hansen's expenses-v2 spec got all three of its requests on one
    line that way), still means one line per line."""
    items = [v] if isinstance(v, str) else v
    if not isinstance(items, list) or not all(isinstance(i, str) for i in items):
        return v
    out = []
    for item in items:
        out += [s.strip().lstrip("-* ").strip() for s in item.replace("\\n", "\n").splitlines() if s.strip()]
    return out


class ProposeArgs(BaseModel):
    name: str = Field(description="the module's name: a lowercase slug, 2-31 characters (expenses, water-log)")
    purpose: str = Field(min_length=8, max_length=300, description="one sentence: what the module does")
    need: str = Field(min_length=8, max_length=600, description="why Hansen wants it, close to his own words")
    behaviour: list[Line] = Field(
        min_length=1,
        max_length=12,
        description=(
            "what it does, one line each: what one entry holds, what it works out from them, when it speaks up. "
            "You read Hansen's messages and send each entry to its `add`: it does not parse chat itself"
        ),
    )
    answers: list[Line] = Field(
        default_factory=list,
        max_length=6,
        description=(
            "the requests you will send it, `name {field: type, ...}: what it does`. Something that tracks entries "
            "needs `add` taking one entry, and its queries cover all time unless dates are given, e.g. "
            "`add {amount: number, description: string, day: optional date}: store one expense`, "
            "`summary {from: optional date, to: optional date}: totals and count, all time by default`"
        ),
    )
    example: str | None = Field(default=None, max_length=300, description="a message it handles, as Hansen types it")
    network: str | None = Field(
        default=None,
        max_length=300,
        description=(
            "only for a module that fetches from the internet itself: the source you checked and what it reads "
            "there, e.g. 'Yahoo Finance's public chart API: daily and 15-minute-delayed prices, no key'. Hansen reads "
            "it on the card and allows it by building. Leave out for a module that only keeps what it is sent"
        ),
    )

    @field_validator("name", mode="before")
    @classmethod
    def _slug(cls, v: Any) -> Any:
        """`Water Log` and `water_log` both mean water-log."""
        return re.sub(r"[\s_]+", "-", v.strip().lower()) if isinstance(v, str) else v

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        if not NAME_RE.match(v):
            raise ValueError("a lowercase slug of 2-31 letters, digits and dashes, starting with a letter")
        if v in RESERVED:
            raise ValueError(f"{v!r} is reserved; pick another name")
        return v

    @field_validator("network", mode="before")
    @classmethod
    def _network(cls, v: Any) -> Any:
        """Nothing, "no" or "none" is no network: a model fills a field it was shown."""
        if v is None or v is False:
            return None
        if not isinstance(v, str):
            raise ValueError("the source it reads, in words (which site, what data, that it needs no key)")
        said = " ".join(v.split())
        if said.lower().rstrip(".") in ("", "no", "none", "false", "n/a", "no network"):
            return None
        if len(said) < NETWORK_MIN:  # "yes", "true", "needed": the internet given with nothing named
            raise ValueError(
                "name the source it reads (which site, what data, that it needs no key): Hansen reads this on the card"
            )
        return said

    @field_validator("behaviour", "answers", mode="before")
    @classmethod
    def _lines(cls, v: Any) -> Any:
        return split_lines(v)

    def requests(self) -> list[tuple[str, str, str]]:
        """The answers as (request, its fields as written, what it does); a line naming no request keeps its text."""
        out = []
        for a in self.answers:
            m = ANSWER.match(a.strip())
            if m and REQUEST.match(m["req"].lower()):
                out.append((m["req"].lower(), (m["params"] or "").strip(), m["what"].strip()))
            else:
                out.append(("", "", a))
        return out

    def takes_entries(self) -> bool:
        return any(req in ADDS for req, _, _ in self.requests())

    def spec(self) -> str:
        """SPEC.md as the builder takes it (the format of specs/expenses.md)."""
        lines = [
            f"# Spec: {self.name}",
            "",
            f"**Observed need:** {self.need}",
            "",
            f"**What to build:** {self.purpose}",
        ]
        lines += [""] + [f"- {b}" for b in self.behaviour]
        lines += [
            f"- answers `{req}`{' ' + params if params else ''}: {what}" if req else f"- answers {what}"
            for req, params, what in self.requests()
        ]
        if self.takes_entries():
            lines.append(
                "- Entries come from Main through `add`: Main reads Hansen's messages and fills the fields, so the "
                "module does not parse chat messages itself."
            )
        lines.append(
            "- Every request is described in manifest.yaml (description, params, returns): Main calls the module "
            "from that alone."
        )
        if self.example:
            lines += ["", f'An example message: "{self.example}"']
        if self.network:
            lines += [
                "",
                f"Network: yes, Hansen allows it for this. It reads: {self.network}",
                "It subscribes to nothing; it works from its hooks and its requests. No actuation.",
                "",
            ]
        else:
            lines += ["", "No network, no actuation.", ""]
        return "\n".join(lines)

    def card(self) -> str:
        """What Hansen reads before he chooses."""
        shown = [f"- {b}" for b in self.behaviour[:CARD_LINES]]
        if len(self.behaviour) > CARD_LINES:
            shown.append(f"- and {len(self.behaviour) - CARD_LINES} more")
        asks = [req for req, _, _ in self.requests() if req]
        tail = [f"Then I can ask it: {', '.join(asks)}."] if asks else []
        if self.network:
            tail.append(reaches(self.network))
        return "\n".join(
            [f"A new module, {self.name}: {self.purpose}", *shown, *tail, "Nothing is built until you choose."]
        )


def reaches(network: str) -> str:
    """The line every card of a module on the internet carries: a tap on Build it is what allows it."""
    return f"It reaches the internet by itself, only to read: {network}"


async def names_in_use(ctx: ToolContext) -> dict[str, str]:
    """Modules not retired, module folders and builds still running, by name: the names the builder refuses
    (services/builder/service.py `_known_modules`). Best effort: the builder checks again at start, so a lookup
    that fails here only means the refusal comes at the tap instead."""

    async def ask(subject: str, payload: dict[str, Any]) -> dict[str, Any]:
        try:
            return await ctx.bus.request(subject, payload, timeout=2.0)
        except Exception:
            return {}

    listed, builds = await asyncio.gather(ask("rpc.sys.list", {}), ask("rpc.build.list", {"limit": 50}))
    taken: dict[str, str] = {}
    for row in listed.get("modules") or []:
        if (name := str(row.get("name") or "")) and row.get("status") != "retired":  # a retired name is free
            taken[name] = "a module with that name is deployed"
    for folder in listed.get("folders") or []:  # hand-written or grown, deployed or not: the name is used
        taken.setdefault(str(folder), "a module with that name exists, though it is not running")
    for b in builds.get("builds") or []:
        if b.get("status") in ("queued", "building") and (name := str(b.get("name") or "")):
            taken.setdefault(name, "a module with that name is being built")
    return taken


async def propose(args: ProposeArgs, ctx: ToolContext) -> dict[str, Any]:
    taken = await names_in_use(ctx)
    if args.name in taken:
        return {
            "ok": False,
            "error": (
                f"{args.name!r}: {taken[args.name]}. If it does what Hansen wants, use it; if it should do more or "
                "work differently, call `change_module` for it; else pick another name."
            ),
        }
    return {"ok": True, "proposed": args.name, "spec": args.spec()}


PROPOSE_MODULE = Tool(
    name="propose_module",
    description=(
        "Draft a new module for Hansen to approve, when he wants something ongoing that no module does: "
        "tracking or logging things over time, counts, totals, history, or something that runs by itself: watching, "
        "checking or fetching on a loop (every N seconds, or at times of day) and speaking up when it finds "
        "something. Fill the spec from what he said. "
        "Ends your turn with a card (Build it / Not now); nothing is built unless he chooses Build it."
    ),
    args=ProposeArgs,
    handler=propose,
)
