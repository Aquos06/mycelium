"""services/pages: what two runs of a page say is wrong with it, and the document a page is run in."""

from __future__ import annotations

from pages.service import PagesService, Seen, verdict

from mycelium_sdk import InMemoryBus
from mycelium_sdk.pages import CHECK, PageChecked, emptied, page_document

FINE = Seen(height=420, text="Total 3", drawn=2, boxes=9)


def test_a_page_that_runs_with_its_data_and_with_none_is_sound():
    got = verdict(FINE, Seen(height=120, text="No rows yet"))
    assert got.sound and (got.height, got.text) == (420, "Total 3")


def test_what_is_wrong_is_said_in_words_its_writer_can_mend_it_from():
    threw = verdict(
        Seen(errors=["TypeError: c is null", "TypeError: c is null"], height=32), Seen(errors=["TypeError: c is null"])
    )
    assert threw.problems == ["its script threw: TypeError: c is null"]  # once, not once a run
    blank = verdict(Seen(height=32), Seen(height=32))
    assert len(blank.problems) == 1 and "drew nothing with its data (it is 32px tall" in blank.problems[0]
    assert verdict(Seen(height=300, drawn=4), FINE).sound  # a chart with no words is still a page
    only_empty = verdict(FINE, Seen(errors=["TypeError: rows[0] is undefined"]))
    assert only_empty.problems == [] and not only_empty.sound  # it works today: wrong later, not now
    assert only_empty.later == [
        "with no rows in `DATA` (an empty list, as on the first day of a week) its script threw: "
        "TypeError: rows[0] is undefined"
    ]
    assert verdict(FINE, Seen(height=20)).sound  # little to draw from nothing is not a fault
    stuck = verdict(Seen(cut_off=True), None)  # not run again without its data: that it never ends is known
    assert stuck.problems == ["the page did not finish loading in time: a loop that never ends, or one over too much"]
    many = verdict(Seen(errors=[f"e{i} " + "x" * 900 for i in range(20)]), FINE)
    assert len(many.problems) == 6 and all(len(p) < 340 for p in many.problems)


def test_emptied_data_keeps_its_shape_and_loses_its_rows():
    data = {"total": 3, "by_day": [{"day": "Mon"}], "nested": {"rows": [1, 2], "name": "x"}}
    assert emptied(data) == {"total": 3, "by_day": [], "nested": {"rows": [], "name": "x"}}
    assert emptied([1, 2]) == [] and emptied(None) is None


def test_a_page_runs_under_the_frame_s_policy_with_its_data_and_the_theme():
    doc = page_document("<link rel=prefetch href=//x.example><p id=a></p>", {"note": "</script><b>"})
    assert doc.index("Content-Security-Policy") < doc.index("window.DATA")  # the policy governs what follows
    assert "default-src 'none'" in doc and "--ink:" in doc and "<link" not in doc
    assert '"note": "\\u003c/script>\\u003cb>"' in doc  # data cannot end the script it is in


class _Browser:
    def __init__(self, seen):
        self.seen, self.ran = list(seen), []

    async def run(self, document, width, run_s):
        self.ran.append((document, width, run_s))
        got = self.seen.pop(0)
        if isinstance(got, Exception):
            raise got
        return got

    async def close(self):
        pass


async def test_the_service_runs_a_page_twice_and_answers_on_the_bus():
    bus = InMemoryBus()
    browser = _Browser([FINE, Seen(errors=["boom"]), RuntimeError("the browser went away")])
    await PagesService(bus, browser, run_s=2.0, width=400).start()
    got = PageChecked.model_validate(await bus.request(CHECK, {"html": "<p>x</p>", "data": {"rows": [1]}}))
    assert got.problems == [] and got.later == [
        "with no rows in `DATA` (an empty list, as on the first day of a week) its script threw: boom"
    ]
    (full, w, s), (empty, _, _) = browser.ran
    assert (w, s) == (400, 2.0) and '"rows": [1]' in full and '"rows": []' in empty
    assert "RTCPeerConnection" in full  # as the app's frame: the page has no peer connections
    assert (await bus.request(CHECK, {"html": ""}))["ok"] is False  # not a page
    failed = await bus.request(CHECK, {"html": "<p>x</p>"})
    assert failed == {"ok": False, "error": "the page could not be run (RuntimeError)"}


async def test_a_page_that_never_ends_is_run_once_and_a_slow_one_does_not_hold_the_next_back():
    import asyncio

    bus = InMemoryBus()
    gate = asyncio.Event()

    class Slow(_Browser):
        async def run(self, document, width, run_s):
            if "slow" in document:
                await gate.wait()
            return await super().run(document, width, run_s)

    browser = Slow([Seen(cut_off=True), FINE, FINE, FINE, FINE])
    await PagesService(bus, browser, at_once=2).start()
    stuck = PageChecked.model_validate(await bus.request(CHECK, {"html": "<p>loop</p>"}))
    assert len(stuck.problems) == 1 and len(browser.ran) == 1  # not run a second time without its data
    slow = asyncio.create_task(bus.request(CHECK, {"html": "<p>slow</p>"}, timeout=5))
    await asyncio.sleep(0)
    quick = await bus.request(CHECK, {"html": "<p>quick</p>"}, timeout=5)  # answered while the other waits
    assert quick["ok"] and not slow.done()
    gate.set()
    assert (await slow)["ok"]
