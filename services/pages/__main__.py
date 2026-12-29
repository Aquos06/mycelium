"""Entrypoint: python -m pages. The environment is read and validated by PagesSettings (settings.py)."""

from __future__ import annotations

import asyncio
import logging
import signal

from mycelium_sdk import NatsBus

from .service import Chromium, PagesService
from .settings import PagesSettings

log = logging.getLogger("mycelium.pages")


async def main() -> None:
    s = PagesSettings()
    logging.basicConfig(level=s.log_level)
    browser = Chromium()
    await browser.start()
    bus = NatsBus(s.nats_url, name="pages")
    await bus.connect()
    service = PagesService(bus, browser, run_s=s.run_s, at_once=s.at_once, width=s.width)
    await service.start()
    log.info("pages ready")

    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)
    await stop.wait()
    await bus.close()
    await browser.close()


if __name__ == "__main__":
    asyncio.run(main())
