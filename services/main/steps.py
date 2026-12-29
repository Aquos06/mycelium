"""What Main is doing right now, for whoever is watching the chat: a line per tool call on `stream.step`, when it
starts and when it ends. Live only, like the reply's text on stream.llm: never kept, matched by `cause`; what was
done is in trace.plan afterwards, whole.

A line says what and to whom (the module, the connector, the view), never what was said: an argument's own text
(a fact to remember, a question's wording) stays out of it."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

STEP = "stream.step"
MAX_TEXT = 80


class Step(BaseModel):
    cause: str  # the message being answered: how a reader finds its own steps
    seq: int = Field(ge=1)  # within the turn; the same number again is the same step, ended
    tool: str
    text: str  # "Asking training-plan: list"
    state: Literal["running", "done", "failed"] = "running"


def _name(value: Any) -> str:
    return " ".join(str(value).split())[:40] if isinstance(value, str | int) and str(value).strip() else ""


def doing(tool: str, args: dict[str, Any]) -> str:
    """One short line for a tool call, in words for Hansen. "" for a call that is nothing to watch."""
    module, view = _name(args.get("module")), _name(args.get("view"))
    of = f" of {module}" if module else ""
    text = {
        "recall": "Looking in memory",
        "remember": "Saving to memory",
        "correct": "Correcting memory",
        "ask_module": f"Asking {module or 'a module'}"
        + (f": {_name(args.get('action'))}" if args.get("action") else ""),
        "use_connector": f"Asking {_name(args.get('connector')) or 'a connector'}"
        + (f": {_name(args.get('tool'))}" if args.get("tool") else ""),
        "show": f"Drawing {view or module or 'it'}",
        "offer_view": f"Drawing a view{of}",
        "offer_page": f"Writing a page{of}, then running it to check",
        "change_view": f"Changing {view or 'the view'}",
        "open_module": f"Opening {module or 'the module'}",
        "propose_module": "Describing a new module",
        "change_module": f"Describing a change{' to ' + module if module else ''}",
        "delete_module": f"Preparing to delete {module or 'a module'}",
        "remind": "Setting a reminder",
        "cancel_reminder": "Cancelling a reminder",
        "add_connector": f"Preparing {_name(args.get('name')) or 'a connector'}",
        "ask": "",  # the question itself is the next thing on screen
        "stay_quiet": "",
    }.get(tool, f"Using {tool}")
    return text[:MAX_TEXT]
