#!/usr/bin/env python3
"""The growing benchmark, run: the month of scripts/bench_grow.py said to three systems, then its questions.

    .venv/bin/python scripts/bench_grow_run.py                         # all three, one after another
    .venv/bin/python scripts/bench_grow_run.py --arms grown --json grow.json --out grow.md
    .venv/bin/python scripts/bench_grow_run.py --arms store --until 2026-10-03 --ask 5   # a short try of the plumbing

The three are the same Main on the same planner, and differ only in what Main may use:

    memory   notes only: remember, recall, correct
    store    notes, and one generic store module (tests/fixtures/bench/store): save a row, query rows
    grown    all of it: Main proposes a module, the builder builds it, Main uses it, and changes it when asked

Each runs on its own throwaway stack (`mycelium-bench`: its own containers, volumes, ports, images and grown
folder), started and removed here; Main runs in this process on that stack's bus, so its day is the day of the
message it hears. Hansen is scripted: every Build it / Change it card is tapped, a deletion never, and a message
that ended in a card is said once more when the build is done. A module's own clock stays today's (it runs in a
container), so every entry says its day in words, as it would when written down afterwards.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import re
import shutil
import subprocess
import sys
import time
from collections.abc import Iterable
from datetime import date, datetime
from datetime import time as daytime
from enum import StrEnum
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

REPO = Path(__file__).resolve().parents[1]
for p in (REPO / "services", REPO / "sdk", REPO / "scripts"):
    sys.path.insert(0, str(p))

from bench_grow import (  # noqa: E402
    ASKED,
    BUDGET,
    CHANGE_DAY,
    START,
    SUFFIX,
    Kind,
    Question,
    Said,
    Scenario,
    crossings,
    grade,
    replay,
    scenario,
)

import main.service as main_service  # noqa: E402
from main.proposals import ProposalStatus  # noqa: E402
from main.schemas import PlanTrace, SayOutput  # noqa: E402
from main.service import BUILD_IT, CHANGE_IT, KEEP_IT, MainService  # noqa: E402
from main.thread import ThreadStore  # noqa: E402
from main.tools import ToolRegistry, default_tools  # noqa: E402
from main.wake import WakePolicy  # noqa: E402
from mycelium_sdk import Envelope, Message, NatsBus, NatsKV  # noqa: E402
from mycelium_sdk.bus import as_dict  # noqa: E402

STACK = "mycelium-bench"
SERVICES = ("nats", "postgres", "tracer", "supervisor", "memory", "gateway", "builder", "ollama")
EMBED_MODEL = "bge-m3"  # memory's vectors, from the stack's own Ollama
MODELS = "ollama-models"  # its volume: kept from arm to arm and run to run, since the model is a long download
NATS_PORT, NATS_MON_PORT, PG_PORT = 4322, 8322, 5533  # clear of a stack that runs here already
STORE = REPO / "tests" / "fixtures" / "bench" / "store"
CHANNEL = "web"
TZ = "Asia/Taipei"
ENDED = (ProposalStatus.DONE, ProposalStatus.FAILED, ProposalStatus.DECLINED)


class Arm(StrEnum):
    MEMORY = "memory"
    STORE = "store"
    GROWN = "grown"


GROWING = {"propose_module", "change_module", "delete_module"}
MODULES = {"ask_module", "show", "open_module"}
WITHOUT = {Arm.MEMORY: GROWING | MODULES, Arm.STORE: GROWING, Arm.GROWN: set()}


def tools_of(arm: Arm) -> ToolRegistry:
    """Main's own tools, less the ones this arm does without."""
    return ToolRegistry.of(*[t for name, t in default_tools().tools.items() if name not in WITHOUT[arm]])


def fitted(system: str, without: set[str]) -> str:
    """Main's policy without the rules about tools this arm does not have: a rule that names one is left out
    whole, so Main is never told to call what it cannot."""
    names = [f"`{n}`" for n in without]
    return "\n".join(
        line for line in system.split("\n") if not (line.startswith("- ") and any(n in line for n in names))
    )


WHOLE_PROMPT = main_service.planner_prompt


def fit_prompt(without: set[str]) -> Any:
    """`planner_prompt` for an arm: Main's own, with the rules about the tools it does without left out."""
    if not without:
        return WHOLE_PROMPT

    def prompt(*args: Any, **kwargs: Any) -> Any:
        whole = WHOLE_PROMPT(*args, **kwargs)
        return whole.model_copy(update={"system": fitted(whole.system, without)})

    return prompt


# What tells Hansen a day went over: a module's notice saying so, or Main saying so in its reply to the entry.
# A notice that only reports ("890 left under 1,000") tells him nothing went over, and is counted apart.
OVER = re.compile(
    rf"(over|exceed\w*|above|past|beyond|more than)\D{{0,25}}({BUDGET:,}|{BUDGET})"
    rf"|over (your |the )?(daily |day's )?(budget|limit)",
    re.I,
)
NOT_OVER = re.compile(r"\b(not|under|below|within|left|remaining|still|until|before|if|when|once)\b", re.I)


def says_over(reply: str) -> str | None:
    """The sentence of a reply that says the day went over, if one does ("still under 1000" does not)."""
    for sentence in re.split(r"(?<=[.!?\n])\s+", reply):
        if OVER.search(sentence) and not NOT_OVER.search(sentence):
            return sentence.strip()
    return None


# ---- what a run keeps -------------------------------------------------------------------------------------


class Answer(BaseModel):
    id: str
    kind: str
    text: str
    answer: int
    reply: str = ""
    right: bool = False
    tools: list[str] = Field(default_factory=list)
    card: bool = False  # Main offered a module or a change instead of answering
    error: str | None = None


class BuildRun(BaseModel):
    day: date
    name: str
    change: bool = False
    done: bool = False
    rounds: int = 0
    seconds: float = 0.0
    version: str | None = None
    cost_usd: float = 0.0  # the coder's, when the builder's record says
    error: str | None = None


class Kept(BaseModel):
    """The same question right before the change was asked for and right after it was built: is the old data there."""

    answer: int
    before: str = ""
    after: str = ""

    @property
    def held(self) -> bool:
        return grade(self.after, self.answer)


class Told(BaseModel):
    """One day Hansen was told his spending went over, or should have been."""

    day: date
    due: bool = False  # the day's spending did go over, with an entry said that day
    by: str | None = None  # "module": a notice from a module; "reply": Main said so answering the entry
    words: str = ""  # what it was told in


class ArmResult(BaseModel):
    arm: Arm
    model: str | None = None
    heard: int = 0
    failed_turns: int = 0  # messages Main did not get through (the model timed out, a handler broke)
    calls: dict[str, int] = Field(default_factory=dict)  # tool -> calls, over the month
    builds: list[BuildRun] = Field(default_factory=list)
    kept: Kept | None = None
    told: list[Told] = Field(default_factory=list)
    notices: int = 0  # every notice a module sent over the month, whatever it said
    modules: list[str] = Field(default_factory=list)  # running at the end, as name vX
    answers: list[Answer] = Field(default_factory=list)
    seconds: float = 0.0
    cost_usd: float = 0.0  # the planner's, as the gateway bills it; a coding agent's own spend is not in it
    stopped: str | None = None  # why it ended early

    def alerts(self) -> tuple[int, int, int]:
        """Days told of those due, days due, and days told that were not due."""
        due = [t for t in self.told if t.due]
        return sum(t.by is not None for t in due), len(due), sum(t.by is not None for t in self.told if not t.due)

    def spent(self) -> float:
        return self.cost_usd + sum(b.cost_usd for b in self.builds)

    def right(self, kind: str | None = None) -> tuple[int, int]:
        mine = [a for a in self.answers if kind is None or a.kind == kind]
        return sum(a.right for a in mine), len(mine)


class Report(BaseModel):
    seed: int
    day: date
    messages: int
    questions: int
    arms: list[ArmResult] = Field(default_factory=list)


# ---- the throwaway stack ------------------------------------------------------------------------------------


def dotenv(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    if path.exists():
        for line in path.read_text().splitlines():
            key, sep, value = line.partition("=")
            if sep and not key.lstrip().startswith("#"):
                out[key.strip()] = value.strip().strip("'\"")
    return out


class Stack:
    """`mycelium-bench`: up with nothing in it, and down with everything it made (module containers, volumes,
    images) gone. Never another stack's: every name it touches begins with its own."""

    def __init__(self, work: Path, coder: str | None = None, planner: str | None = None) -> None:
        self.work = work
        self.grown = work / "grown"
        file = dotenv(REPO / ".env")
        self.password = os.environ.get("NATS_CORE_PASSWORD") or file.get("NATS_CORE_PASSWORD", "")
        self.env = {
            **os.environ,
            "STACK": STACK,
            "IMAGE_TAG": "bench",  # never the tag a stack in use runs
            "NATS_PORT": str(NATS_PORT),
            "NATS_MON_PORT": str(NATS_MON_PORT),
            "PG_PORT": str(PG_PORT),
            "GROWN_DIR": str(self.grown),
            "HOST_UID": str(os.getuid()),
            "HOST_GID": str(os.getgid()),
            "MEMORY_CONSOLIDATE_AT": "",  # a month goes by in an hour: no night comes
            "MEMORY_EMBED": "true",  # as it runs live: vectors, from this stack's own Ollama
            "MEMORY_EMBED_EVERY": "1",
            "EMBED_PROVIDER": "ollama",
            "MEMORY_DECIDE": "false",  # its scorer is a server of its own, not part of this stack
            **({"BUILDER_CODER": coder} if coder else {}),
            **({"PLANNER_PROVIDER": planner} if planner else {}),
        }
        self.url = f"nats://core:{self.password}@localhost:{NATS_PORT}"

    def _run(self, *cmd: str, check: bool = True) -> str:
        done = subprocess.run(cmd, cwd=REPO, env=self.env, capture_output=True, text=True)
        if check and done.returncode:
            raise RuntimeError(f"{' '.join(cmd[:4])}… failed:\n{done.stderr[-2000:]}")
        return done.stdout

    def _git(self, *args: str) -> None:
        who = ("-c", "user.name=bench", "-c", "user.email=bench@localhost")
        self._run("git", "-C", str(self.grown), *who, *args)

    def up(self, arm: Arm) -> None:
        self.down()
        self.grown.mkdir(parents=True)
        if arm is Arm.STORE:  # the one module of this arm, where the supervisor finds a module to deploy
            self._git("init", "-q", "-b", "main")
            shutil.copytree(STORE, self.grown / "store", ignore=shutil.ignore_patterns("__pycache__"))
            self._git("add", "-A")
            self._git("commit", "-q", "-m", "store 0.1.0: the benchmark's generic store")
        self._run("docker", "compose", "-p", STACK, "--profile", "local", "up", "-d", "--build", *SERVICES)
        self._run("docker", "compose", "-p", STACK, "exec", "-T", "ollama", "ollama", "pull", EMBED_MODEL)

    def down(self) -> None:
        self._run("docker", "compose", "-p", STACK, "--profile", "local", "down", "--remove-orphans", check=False)
        left = self._run("docker", "ps", "-aq", "--filter", f"name={STACK}-", check=False).split()  # its modules
        if left:
            self._run("docker", "rm", "-f", *left, check=False)
        found = self._run("docker", "volume", "ls", "-q", "--filter", f"name={STACK}", check=False).split()
        mine = [v for v in found if v.startswith(STACK) and not v.endswith(MODELS)]
        if mine:
            self._run("docker", "volume", "rm", "-f", *mine, check=False)
        self._run("docker", "network", "rm", f"{STACK}-modules", f"{STACK}-mesh", check=False)
        # the modules' images go; the base and the coders' stay for the next arm (minutes to build, the same each time)
        listed = self._run("docker", "images", "--format", "{{.Repository}}:{{.Tag}}", f"{STACK}/mod-*", check=False)
        if images := listed.split():
            self._run("docker", "rmi", "-f", *sorted(set(images)), check=False)
        shutil.rmtree(self.grown, ignore_errors=True)


# ---- Main, in this process ----------------------------------------------------------------------------------


class Tap:
    """The stack's bus, with every plan Main traces kept here too: how the run knows a turn has ended."""

    def __init__(self, bus: NatsBus, day: Any = None) -> None:
        self.bus = bus
        self.day = day  # the run's day: memory's own clock is today's, as a module's is
        self.plans: asyncio.Queue[dict[str, Any]] = asyncio.Queue()

    async def request(self, subject: str, data: Any, timeout: float = 2.0) -> dict[str, Any]:
        """A fact remembered without a day is of the day it was said, not of the day this runs."""
        if subject == "rpc.memory.remember" and self.day is not None:
            data = as_dict(data)
            if isinstance(data.get("fact"), dict) and not data["fact"].get("day"):
                data = {**data, "fact": {**data["fact"], "day": self.day().isoformat()}}
        return await self.bus.request(subject, data, timeout=timeout)

    async def publish(self, subject: str, data: Any) -> None:
        if subject == "trace.plan":
            self.plans.put_nowait(as_dict(data))
        await self.bus.publish(subject, data)

    def __getattr__(self, name: str) -> Any:
        return getattr(self.bus, name)


class Heard(BaseModel):
    reply: str = ""
    tools: list[str] = Field(default_factory=list)
    card: str | None = None  # the card's id, when the turn ended in a proposal
    model: str | None = None
    cost_usd: float = 0.0
    error: str | None = None


class Run:
    """One arm: the month said, the cards tapped, the questions asked."""

    def __init__(
        self, arm: Arm, stack: Stack, turn_timeout: float, build_timeout: float, may_spend: float | None = None
    ) -> None:
        self.arm = arm
        self.stack = stack
        self.turn_timeout = turn_timeout
        self.build_timeout = build_timeout
        self.may_spend = may_spend  # USD this arm may still cost; past it, it stops
        self.day = START
        self.result = ArmResult(arm=arm)
        self.bus = NatsBus(stack.url, name="bench")
        self.main: MainService | None = None
        self.tap: Tap | None = None
        self._n = 0
        self._noticed: dict[date, str] = {}  # days a module sent a notice about the spending, and its words

    async def start(self, ready_timeout: float = 900.0) -> None:
        await self.bus.connect()
        await self._until("the supervisor", lambda: self.bus.request("rpc.sys.list", {}, timeout=5), ready_timeout)
        await self._until("memory", lambda: self.bus.request("rpc.memory.recall", {"query": "ready"}, timeout=5), 300)
        if self.arm is Arm.GROWN:
            await self._until("the builder", lambda: self.bus.request("rpc.build.list", {}, timeout=5), 300)
        if self.arm is Arm.STORE:
            deployed = await self.bus.request("rpc.sys.deploy", {"name": "store"}, timeout=600)
            if not deployed.get("ok"):
                raise RuntimeError(f"the store did not deploy: {deployed.get('error')}")
            await self._until("the store", lambda: self.bus.request("rpc.mod.store.tables", {}, timeout=3), 120)
        zone = ZoneInfo(TZ)
        self.tap = Tap(self.bus, day=lambda: self.day)
        kv = await NatsKV(self.bus.nc, "main").open()
        self.main = MainService(
            self.tap,  # type: ignore[arg-type]  # a Bus but for the plans it keeps
            ThreadStore(kv),
            today=lambda: self.day,
            tz=TZ,
            llm_timeout=self.turn_timeout,
            tools=tools_of(self.arm),
            clock=lambda: datetime.combine(self.day, daytime(12), tzinfo=zone),
            wake=WakePolicy(every_s=0, checkins=(), checkin_late_s=0),  # nothing unasked: only the month counts
        )
        main_service.planner_prompt = fit_prompt(WITHOUT[self.arm])  # Main reads its prompt through this name
        await self.bus.subscribe("brain.observe", self._notice)
        await self.main.start()
        await self.bus.flush()

    async def _notice(self, msg: Message) -> None:
        if msg.data.get("source") == "main":
            return
        self.result.notices += 1
        if words := says_over(str(msg.data.get("summary") or "")):
            self._noticed.setdefault(self.day, words)

    async def close(self) -> None:
        main_service.planner_prompt = WHOLE_PROMPT
        if self.main is not None:
            await self.main.stop()
            await self.main.drain()
        await self.bus.close()

    async def _until(self, what: str, ask: Any, timeout: float) -> None:
        deadline, last = time.monotonic() + timeout, None
        while time.monotonic() < deadline:
            try:
                last = await ask()
                if last.get("ok"):
                    return
            except Exception as e:  # not up yet: nobody answers
                last = e
            await asyncio.sleep(3)
        raise RuntimeError(f"{what} did not answer in {timeout:g}s: {last!r}")

    # ---- one turn ----------------------------------------------------------------------------------------

    async def say(self, text: str, thread: str) -> Heard:
        assert self.tap is not None
        while not self.tap.plans.empty():
            self.tap.plans.get_nowait()  # a plan nobody waited for (a turn that came back after its time)
        await self.bus.publish("sense.chat", Envelope(source=CHANNEL).stamp(channel=CHANNEL, thread=thread, text=text))
        return await self._plan(thread, sent=text)

    async def _plan(self, thread: str, sent: str | None = None) -> Heard:
        assert self.tap is not None
        deadline = time.monotonic() + self.turn_timeout * 6  # a turn is a few planner rounds
        while (left := deadline - time.monotonic()) > 0:
            try:
                trace = PlanTrace.model_validate(await asyncio.wait_for(self.tap.plans.get(), left))
            except TimeoutError:
                break
            if trace.thread != thread or trace.checkin is not None or (sent is not None and trace.input != sent):
                continue
            out = trace.output
            reply = out.say if isinstance(out, SayOutput) else out.ask.model_dump_json()
            model = next((c.model for c in trace.llm_calls if c.model), None)
            names = [t.name for t in trace.tools]
            card = trace.reply_id if trace.proposal else None
            return Heard(reply=reply, tools=names, card=card, model=model, cost_usd=trace.cost_usd, error=trace.error)
        return Heard(error=f"no reply in {self.turn_timeout * 6:g}s")

    async def tap_card(self, heard: Heard, thread: str) -> BuildRun | None:
        """Hansen's tap on a card: yes to a build or a change, and its end waited for; no to a deletion."""
        assert self.main is not None and heard.card
        p = await self.main.proposals.by_card(heard.card)
        if p is None:
            return None
        answer = KEEP_IT if p.is_delete else CHANGE_IT if p.is_change else BUILD_IT
        tapped = Envelope(source=CHANNEL).stamp(channel=CHANNEL, thread=thread, ref=heard.card, answer=answer)
        await self.bus.publish("sense.feedback", tapped)
        if p.is_delete:
            return None
        run = BuildRun(day=self.day, name=p.name, change=p.is_change)
        began = time.monotonic()
        while time.monotonic() - began < self.build_timeout:
            await asyncio.sleep(5)
            p = await self.main.proposals.get(p.id) or p
            if p.status in ENDED:
                break
            if p.status is ProposalStatus.PROPOSED and time.monotonic() - began > 120:
                break  # the builder would not start it
        run.done = p.status is ProposalStatus.DONE
        run.seconds = round(time.monotonic() - began, 1)
        if not run.done:
            run.error = p.note or f"still {p.status.value} after {run.seconds:g}s"
        if p.build_id:
            try:
                record = await self.bus.request("rpc.build.get", {"build_id": p.build_id}, timeout=10)
                run.rounds = len(record.get("rounds") or [])
                run.version = record.get("version")
                run.cost_usd = float(record.get("cost_usd") or 0.0)
            except Exception as e:
                run.error = run.error or f"its record could not be read: {e}"
        self.result.builds.append(run)
        return run

    # ---- the month -----------------------------------------------------------------------------------------

    async def hear(self, said: Said, max_builds: int) -> str:
        """One message of the month, in the day's thread. A card it ends in is tapped; when that built something
        and the message was an entry or a correction, it is said once more, as Hansen would."""
        self.day = said.day
        thread = f"month-{said.day.isoformat()}"
        again = said.kind not in (Kind.SETUP, Kind.CHANGE)
        replies = []
        for _ in range(2):
            heard = await self.say(heard_as(said), thread)
            self._count(heard)
            replies.append(heard.reply)
            if not heard.card or len(self.result.builds) >= max_builds:
                break
            built = await self.tap_card(heard, thread)
            if built is None or not built.done or not again:
                break
        return "\n".join(replies)

    def _count(self, heard: Heard) -> None:
        self.result.heard += 1
        self.result.cost_usd += heard.cost_usd
        self.result.model = self.result.model or heard.model
        self._n = self._n + 1 if heard.error else 0
        self.result.failed_turns += bool(heard.error)
        for name in heard.tools:
            self.result.calls[name] = self.result.calls.get(name, 0) + 1

    async def month(self, said: Iterable[Said], max_builds: int) -> None:
        before: list[Said] = []
        said = list(said)
        due = crossings(said)
        spoken: dict[date, str] = {}  # days Main said so itself, answering an entry
        for s in said:
            if s.kind is Kind.CHANGE:
                self.result.kept = Kept(answer=sum(e.amount for e in replay(before).expenses if e.day < CHANGE_DAY))
                self.result.kept.before = (await self.say(KEPT_Q + SUFFIX, "kept-before")).reply
            reply = await self.hear(s, max_builds)
            if s.kind is Kind.EXPENSE and (words := says_over(reply)):
                spoken.setdefault(s.day, words)
            if s.kind is Kind.CHANGE and self.result.kept is not None:
                self.result.kept.after = (await self.say(KEPT_Q + SUFFIX, "kept-after")).reply
            before.append(s)
            if self.over():
                self.result.stopped = f"stopped on {s.day}: it cost {self.result.spent():.2f} USD, all it may"
                return
            if self._n >= 5:
                self.result.stopped = f"five messages in a row got no reply, the last on {s.day}"
                return
            print(f"  {self.arm.value} {s.day} [{s.kind.value}] {self.result.heard} heard", end="\r", flush=True)
        await asyncio.sleep(2)  # a notice about the last entry is still on its way
        for day in sorted(set(due) | set(self._noticed) | set(spoken)):
            by = "module" if day in self._noticed else "reply" if day in spoken else None
            words = self._noticed.get(day) or spoken.get(day) or ""
            self.result.told.append(Told(day=day, due=day in due, by=by, words=words[:300]))

    def over(self) -> bool:
        return self.may_spend is not None and self.result.spent() >= self.may_spend

    async def ask(self, q: Question) -> Answer:
        self.day = ASKED
        heard = await self.say(q.text + SUFFIX, f"q-{q.id}")  # each in its own chat: no answer leans on another
        self.result.cost_usd += heard.cost_usd
        return Answer(
            **q.model_dump(),
            reply=heard.reply,
            right=grade(heard.reply, q.answer),
            tools=heard.tools,
            card=heard.card is not None,
            error=heard.error,
        )

    async def modules(self) -> list[str]:
        try:
            listed = await self.bus.request("rpc.sys.list", {}, timeout=10)
        except Exception:
            return []
        return [
            f"{m.get('name')} v{m.get('version') or (m.get('manifest') or {}).get('version') or '?'}"
            for m in listed.get("modules", [])
            if m.get("status") == "running"
        ]


KEPT_Q = "How much did I spend from October 1 to October 15 in all, in TWD?"


def heard_as(said: Said) -> str:
    """An entry says its day (a module's clock is today's); the rest name their days themselves."""
    if said.kind in (Kind.EXPENSE, Kind.WATER):
        return f"{said.day:%B} {said.day.day}: {said.text}"
    return said.text


async def run_arm(
    arm: Arm, s: Scenario, stack: Stack, args: argparse.Namespace, may_spend: float | None = None
) -> ArmResult:
    run = Run(arm, stack, args.timeout, args.build_timeout, may_spend)
    began = time.monotonic()
    try:
        await asyncio.to_thread(stack.up, arm)
        await run.start()
        said = [m for m in s.said if args.until is None or m.day <= args.until]
        await run.month(said, args.max_builds)
        if run.result.stopped is None:
            await run.bus.request("rpc.memory.embed", {}, timeout=600)  # every note has its vector before a question
            for i, q in enumerate(s.questions[: args.ask] if args.ask else s.questions, 1):
                if run.over():
                    run.result.stopped = f"stopped at question {i}: it cost {run.result.spent():.2f} USD, all it may"
                    break
                run.result.answers.append(await run.ask(q))
                print(f"  {arm.value} question {i}: {sum(a.right for a in run.result.answers)} right", end="\r")
        run.result.modules = await run.modules()
    except Exception as e:
        run.result.stopped = f"{type(e).__name__}: {e}"
    finally:
        await run.close()
        if not args.keep:
            await asyncio.to_thread(stack.down)
    run.result.seconds = round(time.monotonic() - began, 1)
    return run.result


# ---- the report --------------------------------------------------------------------------------------------


def pct(k: int, n: int) -> str:
    return f"{k}/{n} ({round(100 * k / n)}%)" if n else "-"


def markdown(r: Report) -> str:
    kinds = list(dict.fromkeys(a.kind for arm in r.arms for a in arm.answers))
    head = "| questions | " + " | ".join(a.arm.value for a in r.arms) + " |"
    lines = [
        f"# The growing benchmark, {r.day}",
        "",
        f"Seed {r.seed}: {r.messages} messages over a month, then {r.questions} questions with one right number each.",
        f"Planner: {', '.join(sorted({a.model or '?' for a in r.arms}))}.",
        "",
        head,
        "|---|" + "---|" * len(r.arms),
    ]
    for kind in kinds:
        lines.append(f"| {kind} | " + " | ".join(pct(*a.right(kind)) for a in r.arms) + " |")
    lines.append("| **all** | " + " | ".join(f"**{pct(*a.right())}**" for a in r.arms) + " |")
    lines += ["", "| | " + " | ".join(a.arm.value for a in r.arms) + " |", "|---|" + "---|" * len(r.arms)]

    def row(label: str, cell: Any) -> None:
        lines.append(f"| {label} | " + " | ".join(str(cell(a)) for a in r.arms) + " |")

    row("messages heard", lambda a: a.heard)
    row("messages with no reply", lambda a: a.failed_turns)
    row("old data still there after the change", lambda a: "-" if a.kept is None else "yes" if a.kept.held else "no")
    row(f"told the day spending went over {BUDGET}", lambda a: "{}/{}".format(*a.alerts()[:2]))
    row("told on a day it did not", lambda a: a.alerts()[2])
    row("notices a module sent, of any kind", lambda a: a.notices)
    row("questions answered with a card instead", lambda a: sum(x.card for x in a.answers))
    row("modules at the end", lambda a: ", ".join(a.modules) or "none")
    row("minutes", lambda a: round(a.seconds / 60))
    row("planner cost, USD", lambda a: f"{a.cost_usd:.2f}")
    row("coder cost, USD (as the builder recorded it)", lambda a: f"{sum(b.cost_usd for b in a.builds):.2f}")
    row("ended early", lambda a: a.stopped or "no")
    for a in r.arms:
        if a.builds:
            lines += [
                "",
                f"Builds ({a.arm.value}):",
                "",
                "| day | module | kind | ended | rounds | minutes |",
                "|---|---|---|---|---|---|",
            ]
            for b in a.builds:
                ended = f"done {b.version or ''}".strip() if b.done else f"failed: {(b.error or '')[:80]}"
                kind = "change" if b.change else "new"
                lines.append(f"| {b.day} | {b.name} | {kind} | {ended} | {b.rounds} | {round(b.seconds / 60, 1)} |")
        calls = ", ".join(f"{n} {k}" for n, k in sorted(a.calls.items(), key=lambda kv: -kv[1]))
        lines += ["", f"Tool calls over the month ({a.arm.value}): {calls or 'none'}."]
    return "\n".join(lines) + "\n"


async def run(args: argparse.Namespace) -> int:
    s = scenario(args.seed)
    stack = Stack(Path(args.work).expanduser(), coder=args.coder, planner=args.planner)
    if not stack.password:
        print("NATS_CORE_PASSWORD is not set (in .env or the environment)", file=sys.stderr)
        return 2
    report = Report(seed=args.seed, day=date.today(), messages=len(s.said), questions=len(s.questions))
    for arm in args.arms:
        print(f"{arm.value}: starting its stack")
        left = None if args.max_cost is None else args.max_cost - sum(a.spent() for a in report.arms)
        report.arms.append(await run_arm(arm, s, stack, args, left))
        print(f"{arm.value}: {pct(*report.arms[-1].right())} in {report.arms[-1].seconds / 60:.0f} min" + " " * 30)
        if args.json:
            Path(args.json).write_text(report.model_dump_json(indent=2))  # after each arm: a long run keeps its part
    text = markdown(report)
    if args.out:
        Path(args.out).write_text(text)
    print(text)
    return 0 if all(a.stopped is None for a in report.arms) else 1


def main() -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument(
        "--arms", type=lambda v: [Arm(a) for a in v.split(",")], default=list(Arm), help="memory,store,grown"
    )
    ap.add_argument("--until", type=date.fromisoformat, help="say the month only up to this day (a short try)")
    ap.add_argument("--ask", type=int, default=0, help="ask only the first N questions (a short try)")
    ap.add_argument("--timeout", type=float, default=120.0, help="seconds per planner round")
    ap.add_argument("--build-timeout", type=float, default=4200.0, help="seconds to wait for one build")
    ap.add_argument("--max-builds", type=int, default=8, help="cards tapped in one arm, at most")
    ap.add_argument("--coder", default="opencode", help="who writes a module (BUILDER_CODER)")
    ap.add_argument("--planner", help="Main's model (PLANNER_PROVIDER: vllm, claude, ...); default: the .env's")
    ap.add_argument("--max-cost", type=float, help="USD the whole run may cost; an arm stops when it is reached")
    ap.add_argument("--work", default="~/.cache/mycelium-bench", help="where the throwaway grown folder goes")
    ap.add_argument("--keep", action="store_true", help="leave the last stack up, to look at it")
    ap.add_argument("--out", help="write the markdown report here too")
    ap.add_argument("--json", help="write every answer as JSON here")
    return asyncio.run(run(ap.parse_args()))


if __name__ == "__main__":
    raise SystemExit(main())
