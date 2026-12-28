"""Services reached by their ordinary API, not by an MCP server of theirs: the connectors service is the MCP
server for them (services/connectors/adapters), and the sign-in is the service's ordinary one.

Strava is the first: its MCP server lets in only the apps Strava approved, so an app Hansen registers himself
(strava.com/settings/api) cannot sign in there, but can at the API. A catalog entry names its adapter
(`adapter: strava`), and its `url` is the API's address: what the sign-in is kept under, and where calls go.

Here is only what both the web gateway (which runs the sign-in) and the connectors service (which calls) need:
where the service signs in. Neither a client id nor a secret: those are in the connectors file.
"""

from __future__ import annotations

from pydantic import BaseModel


class Adapter(BaseModel):
    name: str
    issuer: str  # who the sign-in is: the only origin the app's secret is sent to
    authorize: str  # where the browser goes to approve
    token: str  # where a code, and later a refresh token, is exchanged
    scope: str  # what is asked for, in the one piece the service wants it (Strava: commas, not spaces)
    params: dict[str, str] = {}  # more for the address the browser goes to
    # how the app's secret is sent when a code is exchanged. Said outright, because the SDK otherwise tries a Basic
    # header first, and Strava answers that with a 400 the SDK cannot tell from a refusal of the code itself
    secret_in: str = "client_secret_post"


ADAPTERS: dict[str, Adapter] = {
    "strava": Adapter(
        name="strava",
        issuer="https://www.strava.com",
        authorize="https://www.strava.com/oauth/authorize",
        token="https://www.strava.com/oauth/token",
        scope="read,activity:read_all,profile:read_all",  # reading only: no activity:write
        params={"approval_prompt": "auto"},
    ),
}


def adapter(name: str) -> Adapter | None:
    return ADAPTERS.get(name)
