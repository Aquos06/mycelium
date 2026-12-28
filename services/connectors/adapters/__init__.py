"""MCP servers run inside the connectors service, for a service reached by its ordinary API
(mycelium_sdk.connector_adapters). Each is a function from "give me a token" to a server: the service's client is
connected to it in-process, so everything after it (listing tools, what may run, what a result looks like) is the
same as for a server out on the network."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from . import strava

# (give me a token, Hansen's time zone) -> the server
SERVERS: dict[str, Callable[[Callable[[], Awaitable[str]], str], Any]] = {"strava": strava.server}
