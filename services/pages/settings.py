"""The pages service's environment, as one validated model (see mycelium_sdk.settings)."""

from __future__ import annotations

from pydantic import Field

from mycelium_sdk import ServiceSettings


class PagesSettings(ServiceSettings):
    run_s: float = Field(
        default=4.0, gt=0, le=4, validation_alias="PAGES_RUN_S", description="seconds one run of a page may take"
    )
    at_once: int = Field(default=2, ge=1, le=8, validation_alias="PAGES_AT_ONCE", description="pages run at a time")
    width: int = Field(default=480, ge=320, le=1600, validation_alias="PAGES_WIDTH", description="the frame's width")
