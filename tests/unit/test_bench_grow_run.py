"""scripts/bench_grow_run.py and its generic store: what each arm may use, how a message is said, the store's
filters and totals, and the report. The stack itself is not started here."""

import importlib.util
from datetime import date
from pathlib import Path

import pytest
from bench_grow import Kind, Said, scenario
from bench_grow_run import (
    STORE,
    Answer,
    Arm,
    ArmResult,
    BuildRun,
    Kept,
    Report,
    Tap,
    dotenv,
    heard_as,
    markdown,
    tools_of,
)

from mycelium_sdk import InMemoryBus, load_manifest


def test_the_arms_differ_only_in_the_module_tools():
    memory, store, grown = (tools_of(a).names for a in Arm)
    assert memory < store < grown
    assert store - memory == {"ask_module", "show", "open_module"}
    assert grown - store == {"propose_module", "change_module", "delete_module"}
    assert {"remember", "recall", "correct"} <= memory


def test_an_entry_says_its_day_and_a_correction_is_said_as_it_is():
    assert (
        heard_as(Said(day=date(2026, 10, 3), text="drank 500ml", kind=Kind.WATER, ml=500)) == "October 3: drank 500ml"
    )
    fix = next(s for s in scenario().said if s.kind is Kind.FIX)
    assert heard_as(fix) == fix.text


def test_dotenv_reads_values_and_skips_comments(tmp_path):
    f = tmp_path / ".env"
    f.write_text("# NATS_CORE_PASSWORD=no\nNATS_CORE_PASSWORD='s3cret'\n\nPLANNER_PROVIDER=vllm\n")
    assert dotenv(f) == {"NATS_CORE_PASSWORD": "s3cret", "PLANNER_PROVIDER": "vllm"}
    assert dotenv(tmp_path / "none") == {}


async def test_the_tap_keeps_a_plan_and_passes_everything_on():
    bus = InMemoryBus()
    tap = Tap(bus)
    await tap.publish("out.say", {"text": "hi"})
    await tap.publish("trace.plan", {"thread": "t"})
    assert tap.plans.qsize() == 1 and tap.plans.get_nowait() == {"thread": "t"}
    assert [s for s, _ in bus.events()] == ["out.say", "trace.plan"]


def test_the_report_counts_right_answers_by_kind_and_lists_builds():
    def answer(i, kind, right):
        return Answer(id=f"{kind}-{i}", kind=kind, text="?", answer=1, reply="1" if right else "2", right=right)

    grown = ArmResult(
        arm=Arm.GROWN,
        model="m",
        heard=3,
        answers=[answer(1, "total", True), answer(2, "total", False), answer(3, "water", True)],
        builds=[BuildRun(day=date(2026, 10, 1), name="spending", done=True, rounds=2, seconds=300, version="0.1.0")],
        kept=Kept(answer=1200, before="1200", after="It was 1,200 TWD."),
        modules=["spending v0.2.0"],
    )
    memory = ArmResult(arm=Arm.MEMORY, answers=[answer(1, "total", False)], kept=Kept(answer=1200, after="900"))
    text = markdown(Report(seed=7, day=date(2026, 12, 15), messages=164, questions=45, arms=[memory, grown]))
    assert "| total | 0/1 (0%) | 1/2 (50%) |" in text
    assert "| **all** | **0/1 (0%)** | **2/3 (67%)** |" in text
    assert "| old data still there after the change | no | yes |" in text
    assert "| 2026-10-01 | spending | new | done 0.1.0 | 2 | 5.0 |" in text


# ---- the generic store ----------------------------------------------------------------------------------


@pytest.fixture
def rows(tmp_path):
    spec = importlib.util.spec_from_file_location("bench_store", STORE / "app" / "main.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    r = module.Rows(tmp_path)
    for day, amount, category in (
        ("2026-10-01", 120, "food"),
        ("2026-10-02", 90, "Coffee"),
        ("2026-10-09", 300, "food"),
    ):
        r.save("expenses", {"day": day, "amount": amount, "category": category})
    r.save("water", {"day": "2026-10-01", "ml": 500})
    return r


def test_the_store_filters_sums_and_groups(rows):
    food = rows.query({"table": "Expenses", "where": {"category": "FOOD"}, "sum": "amount"})
    assert (food["count"], food["sum"], food["largest"], food["smallest"]) == (2, 420, 300, 120)
    week = rows.query({"table": "expenses", "since": "2026-10-01", "until": "2026-10-07", "sum": "amount"})
    assert (week["count"], week["sum"]) == (2, 210)
    by = rows.query({"table": "expenses", "sum": "amount", "group_by": "category"})
    assert {g["category"]: (g["count"], g["sum"]) for g in by["groups"]} == {"food": (2, 420), "Coffee": (1, 90)}
    assert rows.query({"table": "expenses", "limit": 1})["more"] == 2
    assert rows.query({"table": "nothing"})["count"] == 0
    with pytest.raises(ValueError, match="YYYY-MM-DD"):
        rows.query({"table": "expenses", "since": "last week"})


def test_the_store_changes_and_takes_out_one_row(rows):
    first = rows.query({"table": "expenses", "where": {"day": "2026-10-01"}})["rows"][0]
    assert rows.update(first["id"], {"amount": 150}) == (
        "expenses",
        {"day": "2026-10-01", "amount": 150, "category": "food"},
    )
    assert rows.delete(first["id"]) and not rows.delete(first["id"])
    assert rows.query({"table": "expenses", "sum": "amount"})["sum"] == 390
    assert rows.tables() == [
        {"table": "expenses", "rows": 2, "fields": ["amount", "category", "day"]},
        {"table": "water", "rows": 1, "fields": ["day", "ml"]},
    ]
    with pytest.raises(ValueError, match="no row"):
        rows.update(999, {"amount": 1})


def test_the_store_describes_every_request_and_says_which_write():
    m = load_manifest(Path(STORE) / "manifest.yaml")
    assert set(m.requests) == {"save_row", "query_rows", "update_row", "delete_row", "tables"}
    assert not m.undescribed()
    assert {n: s.writes for n, s in m.request_specs.items()} == {
        "save_row": True,
        "query_rows": False,
        "update_row": True,
        "delete_row": True,
        "tables": False,
    }
