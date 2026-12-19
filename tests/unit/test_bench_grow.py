"""scripts/bench_grow.py: the month is the same each time, its truth follows from what was said, and a reply is
graded by the number it gives."""

import pytest
from bench_grow import BUDGET, CHANGE_DAY, Kind, Scenario, crossings, grade, numbers_in, replay, scenario


@pytest.fixture(scope="module")
def month() -> Scenario:
    return scenario()


def test_the_same_seed_is_the_same_month_and_another_seed_another(month):
    assert scenario().model_dump() == month.model_dump()
    assert [s.text for s in scenario(8).said] != [s.text for s in month.said]


def test_the_truth_is_what_the_messages_say_when_replayed_in_order(month):
    assert replay(month.said) == month.truth
    seen = set()
    for said in month.said:
        if said.kind is Kind.EXPENSE:
            seen.add(said.expense.id)
        elif said.expense is not None:
            assert said.expense.id in seen  # a correction is said after the entry it corrects


def test_a_part_of_the_month_replays_to_what_was_true_then(month):
    before = [s for s in month.said if s.day < CHANGE_DAY]
    then = replay(before)
    assert then.expenses and all(e.day < CHANGE_DAY and e.card is None for e in then.expenses)
    assert len(then.expenses) < len(month.truth.expenses)


def test_every_kind_of_message_is_in_the_month_and_a_correction_changes_something(month):
    kinds = [s.kind for s in month.said]
    assert {k: kinds.count(k) for k in (Kind.SETUP, Kind.CHANGE, Kind.FIX, Kind.REMOVE, Kind.MOVE)} == {
        Kind.SETUP: 1,
        Kind.CHANGE: 1,
        Kind.FIX: 4,
        Kind.REMOVE: 2,
        Kind.MOVE: 2,
    }
    first = {s.expense.id: s.expense for s in month.said if s.kind is Kind.EXPENSE}
    for s in month.said:
        if s.kind is Kind.FIX:
            assert s.expense.amount != first[s.expense.id].amount and s.expense.amount > 0
            assert f"was {s.expense.amount}, not {first[s.expense.id].amount}" in s.text
        if s.kind is Kind.MOVE:
            assert s.expense.day != first[s.expense.id].day


def test_a_card_is_said_only_from_the_day_it_was_asked_for(month):
    for s in month.said:
        if s.kind is Kind.EXPENSE:
            assert (s.expense.card is not None) == (s.day >= CHANGE_DAY)
            assert ("paid by" in s.text) == (s.day >= CHANGE_DAY)


def test_the_questions_are_of_every_kind_with_ids_and_texts_of_their_own(month):
    qs = month.questions
    assert {q.kind for q in qs} == {"total", "across", "corrected", "changed", "water"}
    assert len({q.id for q in qs}) == len(qs) == len({q.text for q in qs}) >= 40
    assert next(q.answer for q in qs if q.text.startswith("How much did I spend in October in all")) == sum(
        e.amount for e in month.truth.expenses
    )


@pytest.mark.parametrize(
    "reply, answer, right",
    [
        ("16055", 16055, True),
        ("You spent NT$16,055 in October.", 16055, True),
        ("On October 12 it was 420.", 420, True),  # the day is not a number said
        ("2026-10-12: 420", 420, True),
        ("16,050", 16055, False),
        ("About 16 thousand.", 16055, False),
        ("food 8880, coffee 3125, transport 1935, books 2115: 16055 in all", 16055, False),  # every figure listed
        ("", 0, False),
        ("0", 0, True),
    ],
)
def test_a_reply_is_right_when_it_says_the_number_and_not_many(reply, answer, right):
    assert grade(reply, answer) is right


def test_a_date_in_a_reply_is_not_one_of_its_numbers():
    assert numbers_in("Oct 5 and 10/07: 1,155.50 then 3") == [1155.5, 3.0]


def test_no_two_messages_of_a_day_are_the_same(month):
    said = [(s.day, s.text) for s in month.said]
    assert len(said) == len(set(said))


def test_a_day_is_due_a_notice_when_an_entry_said_that_day_takes_it_over(month):
    due = crossings(month.said)
    assert len(due) >= 3 and f"over {BUDGET} TWD" in month.said[0].text
    for day, i in due.items():
        took = month.said[i]
        assert took.kind is Kind.EXPENSE and took.day == day
        then = sum(e.amount for e in replay(month.said[: i + 1]).expenses if e.day == day)
        assert then > BUDGET >= then - took.expense.amount
