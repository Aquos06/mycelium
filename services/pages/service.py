"""rpc.page.check: a page a model wrote is run in a headless browser before Hansen sees it, and what went wrong is
said in words the writer can mend it from.

It is run twice: with the data it was written for, and with the same data emptied (every list empty), which is
what it is handed on the first day of a week. A script that threw is a problem either way; a page that drew
nothing is one only with its data, since with none there may be little to draw.

The page is somebody's writing run by a machine, so it gets nothing: its own tab in a context that is offline,
every request refused, under the policy the web app's frame gives it, cut off after PAGES_RUN_S. The container has
no volume, a bus login that can ask for nothing and a network with no way out (docker-compose.yml). What it could
still do is spend the run's seconds."""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Protocol

from pydantic import BaseModel, ValidationError

from mycelium_sdk import Bus, Message
from mycelium_sdk.pages import BUDGET_S, CHECK, PageCheck, PageChecked, emptied, page_document

log = logging.getLogger("mycelium.pages")

MAX_PROBLEMS = 6
MAX_PROBLEM = 300  # characters of one
BLANK_HEIGHT = 48  # a page shorter than this, padding and all, drew nothing
TEXT = 400  # characters of what it shows that are sent back

# what the page is asked once it has settled: how tall it is, what it says, and whether it drew anything
LOOK = """() => {
  const b = document.body;
  const drawn = b ? b.querySelectorAll('svg *, canvas, img, [style*="background"]').length : 0;
  const boxes = b ? Array.from(b.querySelectorAll('*')).filter(e => {
    const r = e.getBoundingClientRect(); return r.width > 4 && r.height > 4;
  }).length : 0;
  return {height: b ? b.offsetHeight : 0, text: b ? (b.innerText || '').trim() : '', drawn: drawn, boxes: boxes};
}"""


class Seen(BaseModel):
    """One run of a page."""

    errors: list[str] = []  # what its scripts threw, and what the browser refused it
    height: int = 0
    text: str = ""
    drawn: int = 0  # shapes and pictures in it
    boxes: int = 0  # elements that take room
    cut_off: bool = False  # it did not settle in time


class Browser(Protocol):
    async def run(self, document: str, width: int, run_s: float) -> Seen: ...

    async def close(self) -> None: ...


# no sandbox of Chromium's own: it wants privileges the container is not given. What holds the page is the
# container (no volume, a bus login that can ask for nothing, a network with no way out) and its context. No peer
# connections either: they are the one way a page reaches out that a refused request does not cover
LAUNCH = [
    "--no-sandbox",
    "--disable-dev-shm-usage",
    "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
    "--webrtc-ip-handling-policy=disable_non_proxied_udp",
    "--disable-features=WebRtcHideLocalIpsWithMdns",
]


class Gone(Exception):
    """The browser went away under a run (another page's tab took it down, or it was killed): run it again."""


class Chromium:
    """Playwright's headless Chromium, started once; each page gets a context of its own and loses it after. A
    browser that died or had to be put down is started again before the next run, one start at a time."""

    def __init__(self) -> None:
        self._pw: Any = None
        self._browser: Any = None
        self._starting = asyncio.Lock()
        self._born = 0  # which browser this is: a run that began on an older one was cut down with it

    async def start(self) -> None:
        from playwright.async_api import async_playwright

        self._pw = await async_playwright().start()
        await self._fresh(self._born)

    async def _fresh(self, seen: int) -> None:
        """A browser that works. `seen`: the one the caller found wanting; if another caller already replaced
        it, that one is used."""
        async with self._starting:
            if self._born != seen and self._browser is not None and self._browser.is_connected():
                return
            if self._browser is not None:
                try:
                    async with asyncio.timeout(3.0):
                        await self._browser.close()
                except Exception:
                    pass
            self._browser = await self._pw.chromium.launch(args=LAUNCH)
            self._born += 1

    async def run(self, document: str, width: int, run_s: float) -> Seen:
        for attempt in (1, 2):
            if not self._browser.is_connected():
                await self._fresh(self._born)
            try:
                return await self._run(document, width, run_s)
            except Gone:
                if attempt == 2:
                    raise
        raise AssertionError("unreachable")

    async def _run(self, document: str, width: int, run_s: float) -> Seen:
        born, browser = self._born, self._browser
        try:
            context = await browser.new_context(
                offline=True, viewport={"width": width, "height": 800}, service_workers="block", accept_downloads=False
            )
        except Exception as e:
            raise Gone(type(e).__name__) from e
        seen = Seen()
        try:
            await context.route("**/*", lambda route: route.abort())
            page = await context.new_page()
            page.on("pageerror", lambda e: seen.errors.append(str(e)))
            page.on(
                "console",
                lambda m: seen.errors.append(m.text) if m.type == "error" and _is_the_page_s(m.text) else None,
            )
            try:
                async with asyncio.timeout(run_s):
                    await page.set_content(document, wait_until="load")
                    await page.wait_for_timeout(250)  # a script that draws on a timer, a font that settles
                    looked = await page.evaluate(LOOK)
                seen = seen.model_copy(update=looked)
            except TimeoutError:
                seen.cut_off = True
        except Exception as e:
            if not browser.is_connected() or self._born != born:
                raise Gone(type(e).__name__) from e
            raise
        finally:
            try:
                async with asyncio.timeout(3.0):
                    await context.close()
            except Exception as e:  # a tab spinning for ever: the browser goes, and comes back for the next page
                log.warning("a page's tab did not close (%s): starting the browser again", type(e).__name__)
                await self._fresh(born)
        return seen

    async def close(self) -> None:
        if self._browser is not None:
            await self._browser.close()
        if self._pw is not None:
            await self._pw.stop()


def _is_the_page_s(text: str) -> bool:
    """A console error that is the page's own fault, not the refusal every page gets (it is offline on purpose:
    one that reaches for the network is told so by Main's own check, not here)."""
    return not any(
        s in text for s in ("net::ERR", "Content Security Policy", "Content-Security-Policy", "Failed to load resource")
    )


def _short(text: str) -> str:
    return " ".join(text.split())[:MAX_PROBLEM]


def verdict(full: Seen, empty: Seen | None) -> PageChecked:
    """What two runs of a page (with its data; with the data emptied, None when that was not run) say is wrong
    with it: `problems` now, `later` once there is nothing in the data."""
    problems: list[str] = []
    if full.cut_off:
        problems.append("the page did not finish loading in time: a loop that never ends, or one over too much")
    problems += [f"its script threw: {_short(e)}" for e in dict.fromkeys(full.errors)]
    if not full.cut_off and not full.errors:
        if full.height < BLANK_HEIGHT or (not full.text and not full.drawn):
            problems.append(
                f"the page drew nothing with its data (it is {full.height}px tall, with no words and no shapes): "
                "it must build what it shows from `DATA` when it loads"
            )
    later: list[str] = []
    if empty is not None:
        if empty.cut_off:
            later.append("with no rows in `DATA` the page did not finish loading in time")
        seen = set(full.errors)
        later += [
            f"with no rows in `DATA` (an empty list, as on the first day of a week) its script threw: {_short(e)}"
            for e in dict.fromkeys(empty.errors)
            if e not in seen
        ]
    return PageChecked(
        problems=problems[:MAX_PROBLEMS], later=later[:MAX_PROBLEMS], height=full.height, text=full.text[:TEXT]
    )


class PagesService:
    def __init__(self, bus: Bus, browser: Browser, *, run_s: float = 4.0, at_once: int = 2, width: int = 480) -> None:
        self.bus = bus
        self.browser = browser
        self.run_s = run_s
        self.width = width
        self._room = asyncio.Semaphore(at_once)
        self._tasks: set[asyncio.Task[None]] = set()

    async def start(self) -> None:
        await self.bus.subscribe(CHECK, self.on_check, queue="pages")

    async def check(self, call: PageCheck) -> PageChecked:
        async with self._room:
            full = await self.browser.run(page_document(call.html, call.data), self.width, self.run_s)
            # a page that never ends with its data is not run again without: that is known, and costs the seconds
            empty = (
                None
                if full.cut_off
                else await self.browser.run(page_document(call.html, emptied(call.data)), self.width, self.run_s)
            )
        return verdict(full, empty)

    async def on_check(self, msg: Message) -> None:
        # the bus hands a subscriber one message at a time: the work is a task of its own, so a page that takes
        # its seconds does not hold the next one back (PAGES_AT_ONCE bounds them)
        task = asyncio.create_task(self._answer(msg))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _answer(self, msg: Message) -> None:
        try:
            call = PageCheck.model_validate(msg.data)
        except ValidationError as e:
            await msg.respond({"ok": False, "error": f"not a page to check: {e.errors()[0]['msg']}"})
            return
        try:
            async with asyncio.timeout(BUDGET_S):  # its wait for room too: the caller is answered in time
                checked = await self.check(call)
        except TimeoutError:
            await msg.respond({"ok": False, "error": "too many pages at once: this one was not run"})
            return
        except Exception as e:
            log.exception("a page could not be run")
            await msg.respond({"ok": False, "error": f"the page could not be run ({type(e).__name__})"})
            return
        log.info(
            "page checked: %dpx, %d problems now, %d later", checked.height, len(checked.problems), len(checked.later)
        )
        await msg.respond(checked.model_dump(mode="json"))
