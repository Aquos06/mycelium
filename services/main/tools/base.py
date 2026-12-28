"""A tool is a pydantic model for its arguments plus a handler: the SDK's Tool, with the handler added.

The schema the planner sees is generated from the model, and every call is validated against the
same model before anything touches the bus. A rejected call goes back to the planner as a tool
error with the field path, so it can correct itself in the next round.
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable, Mapping
from datetime import date, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, SkipValidation, ValidationError

from mycelium_sdk import Bus, ToolResult, ToolSpec, input_schema, llm, validation_message

from ..blocks import TurnData
from ..reminders import ReminderStore
from ..views import ViewStore

__all__ = [
    "Heard",
    "Saved",
    "Tool",
    "ToolContext",
    "ToolOutcome",
    "ToolRegistry",
    "ToolSpec",
    "input_schema",
    "validation_message",
]


class Heard(BaseModel):
    """Who and what Hansen's message names, what memory opened for it, and the thread just before it: `remember`
    tells a note Hansen named from one the planner picked out of several ("he got promoted", after lunch with Jason
    and Kevin; "she got the job", with Mei and Lin in memory)."""

    named: dict[str, str] = Field(default_factory=dict)  # the notes memory found named in the message: slug -> folder
    opened: dict[str, str] = Field(default_factory=dict)  # every note memory opened for the message: slug -> folder
    said: str = ""  # Hansen's message itself: `correct` looks in it for words that say memory is wrong
    said_before: str = ""  # Hansen's message before it, when this one only answers a question or is a few words
    before: str = ""  # the last few messages of the thread, both sides: memory is asked about them only when needed
    named_before: dict[str, str] | None = None  # what memory found named in `before`, once asked (once a turn)


class Saved(BaseModel):
    """A fact `remember` wrote this turn, and what memory answered: the same fact again in the same turn (the model
    saying it twice, once in other words) is not written a second time."""

    note: str
    fact: str
    day: date | None = None
    result: dict[str, Any] = Field(default_factory=dict)


class ToolContext(BaseModel):
    """What a handler may use: the bus and Main's settings, built once per service, and what this turn has gathered
    (copied for each turn with its own `modules` and `turn`)."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    bus: SkipValidation[Bus]
    recall_budget: int = Field(default=8, ge=1)
    source: str = "hansen"  # who the facts come from when the planner writes memory
    # the running modules and their requests, for this turn; None when the supervisor did not say
    modules: dict[str, list[str]] | None = None
    turn: TurnData = Field(default_factory=TurnData)  # this turn's module replies and blocks (`show`); Main renews it
    reminders: SkipValidation[ReminderStore] | None = None  # None: reminders are not kept here
    kept: SkipValidation[ViewStore] | None = None  # the views Hansen kept (`change_view`); None: not kept here
    tz: str = "UTC"  # Hansen's: the zone a reminder's `at` is in
    # where this turn is and when (a reminder goes to its thread); Main sets them for each turn
    channel: str = ""
    thread: str = ""
    now: datetime | None = None
    cause: str | None = None
    read_only: bool = False  # a turn Main started (a check-in): a module is only read, never written
    heard: Heard = Field(default_factory=Heard)  # Hansen's message: what it names, and what came before it
    saved: list[Saved] = Field(default_factory=list)  # the facts `remember` wrote this turn; Main renews it


Handler = Callable[[Any, ToolContext], Awaitable[dict[str, Any]]]


class Tool(llm.Tool):
    model_config = ConfigDict(arbitrary_types_allowed=True, frozen=True)

    handler: Handler = Field(exclude=True, repr=False)

    async def run(self, args: BaseModel, ctx: ToolContext) -> dict[str, Any]:
        return await self.handler(args, ctx)


class ToolOutcome(BaseModel):
    """One call as the planner made it, what it parsed to, and what went back. Dumps as the trace entry."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    name: str
    input: dict[str, Any] = Field(default_factory=dict)
    args: BaseModel | None = Field(default=None, exclude=True)  # the validated arguments; None when rejected
    result: dict[str, Any]

    @property
    def ok(self) -> bool:
        return bool(self.result.get("ok"))

    def tool_result(self, tool_use_id: str, limit: int) -> ToolResult:
        """The tool_result block for the next planner round."""
        content = json.dumps(self.result, ensure_ascii=False, default=str)[:limit]
        return ToolResult(tool_use_id=tool_use_id, content=content)


class ToolRegistry(BaseModel):
    tools: dict[str, Tool] = Field(default_factory=dict)

    @classmethod
    def of(cls, *tools: Tool) -> ToolRegistry:
        return cls(tools={t.name: t for t in tools})

    def add(self, tool: Tool) -> None:
        self.tools[tool.name] = tool

    def get(self, name: str) -> Tool | None:
        return self.tools.get(name)

    @property
    def names(self) -> set[str]:
        return set(self.tools)

    def specs(self) -> list[ToolSpec]:
        return [t.spec() for t in self.tools.values()]

    async def call(self, name: str, raw: Mapping[str, Any] | None, ctx: ToolContext) -> ToolOutcome:
        """Validate, run, and never raise: whatever happens becomes a result the planner can read."""
        raw = dict(raw or {})
        tool = self.tools.get(name)
        if tool is None:
            error = f"unknown tool {name!r}; available: {sorted(self.tools)}"
            return ToolOutcome(name=name, input=raw, result={"ok": False, "error": error})
        try:
            args = tool.parse(raw)
        except ValidationError as e:
            return ToolOutcome(name=name, input=raw, result={"ok": False, "error": validation_message(e, "input")})
        try:
            result = await tool.run(args, ctx)
        except Exception as e:
            result = {"ok": False, "error": f"{type(e).__name__}: {e}"}
        return ToolOutcome(name=name, input=raw, args=args, result=result)
