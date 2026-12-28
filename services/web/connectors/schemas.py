"""The connectors domain: what the page sends to add or change one, and what it is shown. Never a token back."""

from __future__ import annotations

from typing import Literal

from pydantic import Field, SecretStr

from mycelium_sdk.connector_catalog import Known, catalog
from mycelium_sdk.connectors import URL_MAX, Auth, ConnectorInfo
from mycelium_sdk.keys import KEY_MAX

from ..schemas import WebSchema


class ConnectorIn(WebSchema):
    url: str = Field(min_length=1, max_length=URL_MAX)
    auth: Auth = Auth.NONE
    # SecretStr: a log line or an error that prints this model shows stars. Empty: keep the one stored for this address
    token: SecretStr = Field(default=SecretStr(""), max_length=KEY_MAX)
    # an app registered by hand with the service, for one that lets no app register itself. The secret is kept like
    # a token: empty keeps the one stored for this address and this app
    client_id: str = Field(default="", max_length=200)
    client_secret: SecretStr = Field(default=SecretStr(""), max_length=KEY_MAX)


class ConnectorChange(WebSchema):
    paused: bool | None = None
    allow: dict[str, bool] = Field(default_factory=dict, max_length=100)  # tool -> may it run without asking


class ConnectorOut(WebSchema):
    ok: Literal[True] = True
    connector: ConnectorInfo


class ConnectorsOut(WebSchema):
    ok: Literal[True] = True
    connectors: list[ConnectorInfo] = Field(default_factory=list)
    oauth: bool = False  # this gateway can run a sign-in (it knows its own public address)
    returns_to: str = ""  # where a sign-in comes back to: what an app registered by hand is told (its callback)
    catalog: list[Known] = Field(default_factory=lambda: list(catalog()))  # services whose address is known


class ReturnsTo(WebSchema):
    ok: Literal[True] = True
    address: str  # the callback (redirect URI) to give an app registered by hand for this server


class Removed(WebSchema):
    ok: Literal[True] = True
    name: str


class SignIn(WebSchema):
    ok: Literal[True] = True
    url: str  # open it in the browser: it goes on to the service's own sign-in page
