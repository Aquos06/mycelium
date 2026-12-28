"""The web gateway's environment, as one validated model (see mycelium_sdk.settings)."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Any

from pydantic import Field, field_validator
from pydantic_settings import NoDecode

from mycelium_sdk import ServiceSettings, timezone

DEV_ORIGINS = ["http://localhost:3000", "http://127.0.0.1:3000"]  # `pnpm dev` in frontend/


class WebSettings(ServiceSettings):
    port: int = Field(default=8080, ge=1, le=65535, validation_alias="WEB_PORT")
    token: str | None = Field(
        default=None,
        validation_alias="WEB_TOKEN",
        description="the one login: the browser presents it as a bearer token; empty leaves the gateway open, which needs WEB_ALLOW_OPEN",
    )
    allow_open: bool = Field(
        default=False,
        validation_alias="WEB_ALLOW_OPEN",
        description="start without a token: only on a machine nobody else reaches (the gateway refuses to start otherwise)",
    )
    user_name: str = Field(default="Hansen", min_length=1, max_length=60, validation_alias="WEB_USER_NAME")
    buffer: int = Field(
        default=300,
        ge=10,
        le=5000,
        validation_alias="WEB_EVENT_BUFFER",
        description="bus events kept in memory for a page that just opened",
    )
    currency: str = Field(
        default="TWD",
        pattern=r"^[A-Za-z]{3}$",
        validation_alias="WEB_CURRENCY",
        description="money on a module's page, as Main writes it (compose passes MAIN_CURRENCY)",
    )
    tz: str = Field(
        default="Asia/Taipei", validation_alias="WEB_TZ", description="what 'today' means for a view's dates"
    )
    rpc_timeout: float = Field(
        default=10.0, gt=0, validation_alias="WEB_RPC_TIMEOUT", description="seconds a /rpc call waits by default"
    )
    keys_file: Path | None = Field(
        default=None,
        validation_alias="WEB_KEYS_FILE",
        description="where a model key typed on the settings page is written (the model gateway's GATEWAY_KEYS, "
        "on a volume the two share); unset: keys are set in .env only",
    )
    uploads_dir: Path | None = Field(
        default=None,
        validation_alias="WEB_UPLOADS_DIR",
        description="where a file attached to a chat message is kept (the model gateway's GATEWAY_UPLOADS, on a "
        "volume the two share); unset: nothing can be attached",
    )
    connectors_file: Path | None = Field(
        default=None,
        validation_alias="WEB_CONNECTORS_FILE",
        description="where a connector and its token are written (the connectors service's CONNECTORS_FILE, on a "
        "volume the two share); unset: no connectors",
    )
    connectors_oauth: Path | None = Field(
        default=None,
        validation_alias="WEB_CONNECTORS_OAUTH",
        description="the OAuth store the two share (CONNECTORS_OAUTH): this gateway signs in, that service uses it",
    )
    connectors_secret: str = Field(
        default="",
        validation_alias="CONNECTORS_SECRET",
        description="encrypts that store (32 bytes or more); the same in both",
        repr=False,
    )

    @field_validator("connectors_secret")
    @classmethod
    def _secret_long_enough(cls, v: str) -> str:
        if v and len(v.encode()) < 32:
            raise ValueError("CONNECTORS_SECRET is shorter than 32 bytes: make it longer, or leave it empty")
        return v

    public_url: str | None = Field(
        default=None,
        validation_alias="WEB_PUBLIC_URL",
        description="the address a browser reaches this gateway at (https://host, no path): where a service sends "
        "the browser back after a sign-in; unset: no connector can sign in with OAuth",
    )
    # NoDecode: pydantic-settings would otherwise JSON-decode the env value (and refuse "a,b"); the validator splits it
    cors_origins: Annotated[list[str], NoDecode] = Field(
        default=DEV_ORIGINS,
        validation_alias="WEB_CORS_ORIGINS",
        description="browser origins the app is served from, comma separated; behind one Caddy host none is needed",
    )

    @field_validator("tz")
    @classmethod
    def _tz(cls, v: str) -> str:
        return timezone(v)

    @field_validator(
        "token", "keys_file", "uploads_dir", "connectors_file", "connectors_oauth", "public_url", mode="before"
    )
    @classmethod
    def _empty_means_open(cls, v: Any) -> Any:
        return None if isinstance(v, str) and not v.strip() else v

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _comma_list(cls, v: Any) -> Any:
        if isinstance(v, str):
            return [o.strip() for o in v.split(",") if o.strip()]
        return v
