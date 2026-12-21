"""rpc.llm.models and rpc.llm.config.set: what a vendor serves, and the choice of who answers a slot.

    rpc.llm.models       ModelsRequest  -> ModelsReply   every model the provider's vendor lists, asked live
    rpc.llm.config.set   ConfigChange   -> ConfigReply   make a provider the active one, or give one another model

providers.yaml stays the seed. A choice made here is kept in KV (`config/choices`) and laid over the seed at
every start, so it outlives a restart and a redeploy; choosing the seed's value again removes it.
"""

from __future__ import annotations

from pydantic import BaseModel, Field, model_validator


class ModelInfo(BaseModel):
    """One model as its vendor lists it. Prices only where the vendor or prices.py knows them."""

    id: str
    name: str | None = None  # the vendor's display name, when it has one
    created: str | None = None  # ISO date, when the vendor says
    context: int | None = None  # input window in tokens, when the vendor says
    price_in_per_m: float | None = None
    price_out_per_m: float | None = None


class ModelsRequest(BaseModel):
    slot: str
    provider: str


class ModelsReply(BaseModel):
    slot: str
    provider: str
    current: str  # the model the provider serves now
    models: list[ModelInfo] = Field(default_factory=list)
    listed: bool = True  # false: the vendor has no list to ask, `models` is only the current one


class ConfigChange(BaseModel):
    """One change to one slot: `active` alone, or `provider` + `model`, or both at once."""

    slot: str
    active: str | None = None  # the provider that answers from now on
    provider: str | None = None  # the provider whose model changes
    model: str | None = Field(default=None, min_length=1)

    @model_validator(mode="after")
    def _says_something(self) -> ConfigChange:
        if (self.provider is None) != (self.model is None):
            raise ValueError("a model change names both `provider` and `model`")
        if self.active is None and self.model is None:
            raise ValueError("nothing to change: give `active`, or `provider` and `model`")
        return self


class ModelChoice(BaseModel):
    """A provider's chosen model, with the price it was chosen at (None: nobody told us one)."""

    model: str
    price_in_per_m: float | None = Field(default=None, ge=0)
    price_out_per_m: float | None = Field(default=None, ge=0)


class SlotChoice(BaseModel):
    active: str | None = None
    models: dict[str, ModelChoice] = Field(default_factory=dict)

    @property
    def empty(self) -> bool:
        return self.active is None and not self.models


class Choices(BaseModel):
    """KV `config/choices`: everything chosen over the seed, per slot."""

    slots: dict[str, SlotChoice] = Field(default_factory=dict)
