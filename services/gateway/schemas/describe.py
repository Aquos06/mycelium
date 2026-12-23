"""rpc.llm.config: the loaded providers.yaml as the settings page reads it. Key states, never keys."""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, Field

from .config import KeyState, Protocol, ProviderKind


class KeySource(StrEnum):
    """Where the key in use came from."""

    ENV = "env"  # the stack's environment (.env)
    SETTINGS = "settings"  # typed on the settings page (mycelium_sdk.keys); wins over the environment


class ProviderInfo(BaseModel):
    kind: ProviderKind
    protocol: Protocol = Protocol.OPENAI  # the wire it speaks: a coding agent is set up by it
    model: str
    endpoint: str | None = None
    key_env: str | None = None
    key_state: KeyState
    extras: bool = False  # it has `headers` or `extra_body`: only the gateway sends those, a coding agent cannot
    key_source: KeySource | None = None  # None: no key is set, or none is needed
    max_tokens: int
    price_in_per_m: float
    price_out_per_m: float
    price_known: bool = True  # false: a model chosen in Settings whose price nobody listed; its spend counts as 0
    seed_model: str = ""  # what providers.yaml says; differs from `model` after a choice in Settings


class SlotInfo(BaseModel):
    task: str = "complete"
    active: str
    shadow: str | None = None
    seed_active: str = ""  # what providers.yaml / <SLOT>_PROVIDER says
    locked: str | None = None  # why this slot cannot be changed from Settings, when it cannot
    providers: dict[str, ProviderInfo] = Field(default_factory=dict)


class ConfigReply(BaseModel):
    budget_usd_month: float | None = None
    slots: dict[str, SlotInfo] = Field(default_factory=dict)
