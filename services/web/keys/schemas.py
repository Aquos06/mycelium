"""The keys domain: a model key typed on the settings page, and what the gateway says of it afterwards."""

from __future__ import annotations

from typing import Literal

from pydantic import Field, SecretStr

from mycelium_sdk.keys import KEY_MAX

from ..schemas import WebSchema


class KeyIn(WebSchema):
    # SecretStr: a log line or an error that prints this model shows stars, never the key
    value: SecretStr = Field(min_length=1, max_length=KEY_MAX)


class KeyStatus(WebSchema):
    """One key after a change, as the model gateway reports it. Never the key."""

    ok: Literal[True] = True
    env: str
    state: str  # ok | missing | not-needed (gateway KeyState)
    source: str | None = None  # settings | env (gateway KeySource); None: not set anywhere
