"""The Views page: every view Hansen kept in chat, each with its block from what its module answers now."""

from __future__ import annotations

from mycelium_sdk.blocks import Block
from mycelium_sdk.views import Range

from ..schemas import WebSchema


class KeptView(WebSchema):
    id: str  # within its module: spending_pie
    name: str  # as Hansen called it
    module: str
    look: str  # what it is, in a word: pie, bar, table, stats
    compare: bool = False  # it sets a range beside the one before it
    range: Range | None = None  # the range it shows, when it shows one
    created: str = ""
    title: str = ""
    block: Block | None = None  # what it shows now; None when it could not be shown (`error`)
    error: str | None = None  # why not: its module is not running, the request is gone, its reply no longer fits


class KeptViews(WebSchema):
    views: list[KeptView]


class Deleted(WebSchema):
    module: str
    id: str
