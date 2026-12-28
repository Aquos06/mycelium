"""Entrypoint: python -m connectors. The environment is read and validated by ConnectorsSettings (settings.py)."""

from __future__ import annotations

import asyncio
import logging
import signal

from mycelium_sdk import NatsBus
from mycelium_sdk.connectors import ConnectorFile, oauth_app

from .service import ConnectorsService
from .settings import ConnectorsSettings

log = logging.getLogger("mycelium.connectors")


async def main() -> None:
    s = ConnectorsSettings()
    logging.basicConfig(level=s.log_level)
    bus = NatsBus(s.nats_url, name="connectors")
    await bus.connect()
    file = ConnectorFile(s.file)
    service = ConnectorsService(bus, file, oauth_app(s.oauth, secret=s.secret, file=file), timeout=s.timeout, tz=s.tz)
    await service.start()
    log.info("connectors ready: %d", len(service.infos))

    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)
    await stop.wait()
    await bus.close()


if __name__ == "__main__":
    asyncio.run(main())
