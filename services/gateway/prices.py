"""List prices for models whose vendor does not put them in its model list.

USD per million tokens, (input, output). Only the budget counter reads them. Anthropic's Models API returns no
prices, so the table is kept by hand from Anthropic's pricing page (as of 2026-11-03): check it when a model
is added. Haiku 5.5 is its price up to 100K prompt tokens. A model that is not here and whose vendor lists no
price is counted at 0 and shown as "price not known" in Settings, never guessed.
"""

from __future__ import annotations

from .schemas.kinds import ProviderKind

CLAUDE: dict[str, tuple[float, float]] = {
    "claude-fable-5-2": (8.0, 40.0),
    "claude-mythos-5-2": (8.0, 40.0),
    "claude-fable-5-1": (10.0, 50.0),
    "claude-mythos-5-1": (10.0, 50.0),
    "claude-fable-5": (10.0, 50.0),
    "claude-opus-5-5": (4.0, 20.0),
    "claude-opus-5": (5.0, 25.0),
    "claude-opus-4-8": (5.0, 25.0),
    "claude-opus-4-7": (5.0, 25.0),
    "claude-opus-4-6": (5.0, 25.0),
    "claude-sonnet-5-5": (2.0, 10.0),
    "claude-sonnet-5": (2.0, 10.0),
    "claude-sonnet-4-6": (3.0, 15.0),
    "claude-haiku-5-5": (0.1, 0.5),
    "claude-haiku-4-5": (1.0, 5.0),
}


def known_price(kind: ProviderKind, model: str) -> tuple[float, float] | None:
    """The list price of `model`, or None. A dated id (claude-haiku-4-5-20251001) takes its family's price."""
    if kind != ProviderKind.CLAUDE:
        return None
    if model in CLAUDE:
        return CLAUDE[model]
    for known in sorted(CLAUDE, key=len, reverse=True):  # longest first: claude-opus-5-5 before claude-opus-5
        date = model[len(known) + 1 :]  # only a snapshot date: claude-opus-5-6 is not claude-opus-5
        if model.startswith(f"{known}-") and len(date) == 8 and date.isdigit():
            return CLAUDE[known]
    return None
