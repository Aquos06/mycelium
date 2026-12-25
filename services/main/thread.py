"""Conversation threads: working memory, kept in NATS KV (docs/MEMORY.md §5).

One thread per (channel, thread id). Only the last `max_turns` turns are kept; anything worth
keeping longer goes to the vault through `remember`.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, tzinfo
from typing import Any

from pydantic import BaseModel, Field

from mycelium_sdk import KV, ChatMessage, FileBlock, Role, TextBlock, ToolResult, ToolUse, kv_key, now_iso
from mycelium_sdk.uploads import Attachment, FileKind

RESULT_KEPT = 200  # characters of a tool's result kept in the thread: enough to show it went through
INPUT_KEPT = 300  # characters of each text argument kept (a proposal's spec parts are long)
RECENT = 4  # turns a "he" or "she" looks back over: the last two exchanges
WORDS = (FileKind.TEXT, FileKind.OFFICE)  # files a model reads as words: shown again for longer than a picture
Shown = TextBlock | ToolUse | ToolResult | FileBlock


class TurnCall(BaseModel):
    """A tool call made during an assistant turn. Kept so the planner sees what was done, not only what was said:
    with replies alone ("Logged: 152") a model learns to say it without doing it."""

    name: str
    input: dict[str, Any] = Field(default_factory=dict)
    result: str = ""  # the start of what came back

    @classmethod
    def of(cls, name: str, input: dict[str, Any], result: dict[str, Any]) -> TurnCall:
        short = {k: v[:INPUT_KEPT] + "…" if isinstance(v, str) and len(v) > INPUT_KEPT else v for k, v in input.items()}
        return cls(name=name, input=short, result=json.dumps(result, ensure_ascii=False, default=str)[:RESULT_KEPT])


class Turn(BaseModel):
    role: Role
    text: str
    ts: str
    id: str | None = None  # the bus message id this turn came from
    calls: list[TurnCall] = Field(default_factory=list)  # an assistant turn's tool calls, in order
    unasked: bool = False  # Main said it on its own (a wake), not as an answer
    files: list[Attachment] = Field(default_factory=list)  # what Hansen attached to this message (never the bytes)


class Thread(BaseModel):
    channel: str
    thread: str
    turns: list[Turn] = Field(default_factory=list)
    updated: str | None = None

    @property
    def key(self) -> str:
        return kv_key("thread", self.channel, self.thread)

    def recent(self, turns: int = RECENT) -> str:
        """What the last few turns said, both sides, as one text: whom a "she" or "he" in the next message can mean."""
        return "\n".join(t.text for t in self.turns[-turns:] if t.text)

    def messages(self, tz: tzinfo = UTC, calls: bool = True, files: bool = True) -> list[ChatMessage]:
        """The turns as the planner's earlier messages, from a user turn on, roles alternating.

        Each of Hansen's messages starts with its date ("[Tue 2026-10-27] today i spent 112"), so a "today" in an
        old message means that day. What Main said on its own starts with when, marked as unasked ("[unasked, Tue
        2026-10-27 15:33] expenses: Nothing logged today."): it often follows an answer in the same message, and
        without the mark the two read as one reply. An assistant turn that called tools replays them: its tool_use
        blocks, their results, then what it said. Turns of the same role in a row (a build's result is an assistant
        turn of its own; chat templates and Anthropic's API refuse two in a row) become one message, and a thread
        trimmed to an assistant turn starts at the next user one. Without `calls`, only what was said (for a turn
        whose tools are others than the ones those calls used).

        A file is shown again, by its id, while a question about it is likely: every file of Hansen's latest
        message (so the next one, or his answer to a question Main asked back, still has the receipt in front of
        it), and the text and office files of the latest message that had any (a spreadsheet is asked about more
        than once, and costs words, not a picture's tokens). Older files are only named, in the message's own
        text. Without `files`, none is shown."""
        out: list[tuple[Role, list[Shown]]] = []
        said = [n for n, t in enumerate(self.turns) if t.role == Role.USER]
        latest = said[-1] if said else -1
        worded = max((n for n in said if any(f.kind in WORDS for f in self.turns[n].files)), default=-1)

        def add(role: Role, blocks: list[Shown]) -> None:
            if out and out[-1][0] == role:
                out[-1][1].extend(blocks)
            else:
                out.append((role, list(blocks)))

        for n, t in enumerate(self.turns):
            if not out and t.role != Role.USER:
                continue
            if t.role == Role.USER:
                again = [f for f in t.files if files and (n == latest or (n == worded and f.kind in WORDS))]
                add(Role.USER, [*(FileBlock(id=f.id, name=f.name) for f in again), TextBlock(text=_dated(t, tz))])
                continue
            if t.calls and calls:
                ids = [f"h{n:04d}c{i:03d}" for i in range(len(t.calls))]  # 9 characters: some templates insist
                add(
                    Role.ASSISTANT,
                    [ToolUse(id=i, name=c.name, input=c.input) for i, c in zip(ids, t.calls, strict=True)],
                )
                add(Role.USER, [ToolResult(tool_use_id=i, content=c.result) for i, c in zip(ids, t.calls, strict=True)])
            text = _dated(t, tz, "unasked, ", " %H:%M") if t.unasked else t.text
            add(Role.ASSISTANT, [TextBlock(text=text or "(no reply)")])
        return [_message(role, blocks) for role, blocks in out]


def _dated(turn: Turn, tz: tzinfo, mark: str = "", clock: str = "") -> str:
    try:
        ts = datetime.fromisoformat(turn.ts)
    except ValueError:
        return f"[{mark.rstrip(', ')}] {turn.text}" if mark else turn.text
    day = (ts if ts.tzinfo else ts.replace(tzinfo=UTC)).astimezone(tz)
    return f"[{mark}{day.strftime('%a %Y-%m-%d' + clock)}] {turn.text}"


def _message(role: Role, blocks: list[Shown]) -> ChatMessage:
    """Text alone stays a plain string (every provider reads that), blocks only where a tool call needs them."""
    if all(isinstance(b, TextBlock) for b in blocks):
        return ChatMessage(role=role, content="\n\n".join(b.text for b in blocks if isinstance(b, TextBlock)))
    return ChatMessage(role=role, content=blocks)


class ThreadStore:
    def __init__(self, kv: KV, max_turns: int = 20) -> None:
        self.kv = kv
        self.max_turns = max_turns

    async def load(self, channel: str, thread: str) -> Thread:
        raw = await self.kv.get(kv_key("thread", channel, thread))
        if raw is None:
            return Thread(channel=channel, thread=thread)
        return Thread.model_validate({**raw, "channel": channel, "thread": thread})

    async def save(self, thread: Thread) -> None:
        thread.turns = thread.turns[-self.max_turns :]
        thread.updated = now_iso()
        await self.kv.put(thread.key, thread.model_dump())

    async def append(self, thread: Thread, *turns: Turn) -> None:
        thread.turns.extend(turns)
        await self.save(thread)

    async def clear(self, channel: str, thread: str) -> None:
        await self.kv.delete(kv_key("thread", channel, thread))
