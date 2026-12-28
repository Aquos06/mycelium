"""Entrypoint: `python -m web` (the container), or `uvicorn --factory web.__main__:app --reload` for a hot
loop on the host (`make -C services dev`). The environment is read and validated by WebSettings (settings.py).
"""

from __future__ import annotations

import logging

import uvicorn
from fastapi import FastAPI

from mycelium_sdk import NatsBus
from mycelium_sdk.connectors import ConnectorFile
from mycelium_sdk.keys import KeyFile
from mycelium_sdk.uploads import Uploads

from .api.server import create_app
from .connectors.store import Connectors
from .convert import office_text
from .service import WebGateway
from .settings import WebSettings


def require_login(s: WebSettings) -> None:
    """No token and no WEB_ALLOW_OPEN: refuse to start. An open gateway lets whoever reaches the port chat with
    Main, type model keys and start builds, so it has to be asked for by name, never fallen into."""
    if not s.token and not s.allow_open:
        raise SystemExit(
            "WEB_TOKEN is empty: the web gateway will not start without a login. Set WEB_TOKEN in .env "
            "(`make env` writes one), or WEB_ALLOW_OPEN=true on a machine nobody else can reach."
        )


def app() -> FastAPI:
    """ASGI factory. The gateway starts in the app's lifespan (api/server.py), so uvicorn owns the whole life."""
    s = WebSettings()
    logging.basicConfig(level=s.log_level)
    require_login(s)
    bus = NatsBus(s.nats_url, name="web")
    gateway = WebGateway(
        bus,
        buffer=s.buffer,
        rpc_timeout=s.rpc_timeout,
        currency=s.currency.upper(),
        tz=s.tz,
        keys=KeyFile(s.keys_file) if s.keys_file else None,
        uploads=Uploads(s.uploads_dir, convert=office_text) if s.uploads_dir else None,
        connectors=Connectors(
            bus,
            ConnectorFile(s.connectors_file),
            oauth_dir=s.connectors_oauth,
            secret=s.connectors_secret,
            public_url=s.public_url,
        )
        if s.connectors_file
        else None,
    )
    return create_app(gateway, s)


def main() -> None:
    application = app()
    s: WebSettings = application.state.settings
    # the numeric level: uvicorn knows only its own five names, ServiceSettings accepts every one logging does (WARN, FATAL)
    level = logging.getLevelNamesMapping()[s.log_level]
    uvicorn.run(application, host="0.0.0.0", port=s.port, log_level=level, access_log=False)


if __name__ == "__main__":
    main()
