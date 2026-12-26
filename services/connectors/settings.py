"""The connectors service's environment, as one validated model (see mycelium_sdk.settings)."""

from __future__ import annotations

from pathlib import Path

from pydantic import Field, field_validator

from mycelium_sdk import ServiceSettings


class ConnectorsSettings(ServiceSettings):
    file: Path = Field(
        default=Path("/srv/connectors/connectors.json"),
        validation_alias="CONNECTORS_FILE",
        description="the connectors and their tokens (mycelium_sdk.connectors): written by the web gateway, read here",
    )
    oauth: Path = Field(
        default=Path("/srv/connectors/oauth"),
        validation_alias="CONNECTORS_OAUTH",
        description="the OAuth store both services share: the web gateway signs in, this service uses and refreshes",
    )
    secret: str = Field(
        default="",
        validation_alias="CONNECTORS_SECRET",
        description="encrypts the OAuth store (32 bytes or more, the same in the web gateway); empty: file mode only",
        repr=False,
    )
    timeout: float = Field(default=30.0, gt=0, validation_alias="CONNECTORS_TIMEOUT", description="seconds per call")

    @field_validator("secret")
    @classmethod
    def _long_enough(cls, v: str) -> str:
        if v and len(v.encode()) < 32:
            raise ValueError("CONNECTORS_SECRET is shorter than 32 bytes: make it longer, or leave it empty")
        return v
