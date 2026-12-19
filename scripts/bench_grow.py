#!/usr/bin/env python3
"""The growing benchmark: does a grown module answer better than notes, or than one generic store?

A month of chat is scripted (the scenario): expenses and water logged day by day, a few corrections, and one
change asked for mid-month (which card paid). Then questions with one right number each. The same month goes to
each system on the same model, and a system is scored on how many numbers it gets right.

    .venv/bin/python scripts/bench_grow.py --print            # the month, as it would be said
    .venv/bin/python scripts/bench_grow.py --questions        # the questions and their answers

This file is the scenario and its truth so far: what is said, what is true once all of it was said, the
questions, and how a reply is graded. The month is made by code from a seed, and every answer is worked out from
the same records the messages were written from, so no answer is typed by hand. The systems that hear it
(memory only, a generic store, a grown module) come next.
"""

from __future__ import annotations

import argparse
import random
import re
from collections.abc import Callable, Iterable
from datetime import date, timedelta
from enum import StrEnum

from pydantic import BaseModel, Field

START = date(2026, 10, 1)  # a Thursday
DAYS = 30
ASKED = START + timedelta(days=DAYS)  # the day the questions come: 2026-10-31
CHANGE_DAY = START + timedelta(days=15)  # from here an expense says which card paid
WATER_GOAL = 2000  # ml a day
BUDGET = 1000  # TWD a day: over it, Hansen wants to be told at once
DRANK_AT = ("08:00", "10:30", "13:00", "15:30", "18:00")  # a day's glasses: no two messages of a day are the same
CARDS = ("cash", "visa", "easycard")
# what is bought, by category: (what it is called, the least and the most it costs)
THINGS: dict[str, list[tuple[str, int, int]]] = {
    "food": [("lunch", 120, 260), ("dinner", 250, 620), ("groceries", 300, 900), ("breakfast", 60, 120)],
    "coffee": [("latte", 85, 140), ("americano", 60, 95), ("beans", 380, 520)],
    "transport": [("taxi", 180, 480), ("metro top-up", 200, 500), ("bus", 15, 45)],
    "books": [("novel", 320, 480), ("magazine", 150, 260)],
    "gifts": [("flowers", 400, 900), ("birthday present", 600, 1500)],
}
WEIGHTS = {"food": 10, "coffee": 7, "transport": 5, "books": 2, "gifts": 1}


class Kind(StrEnum):
    SETUP = "setup"  # Hansen says what to track
    EXPENSE = "expense"
    WATER = "water"
    FIX = "fix"  # an amount put right
    REMOVE = "remove"  # an expense that should not be there
    MOVE = "move"  # an expense under the wrong day
    CHANGE = "change"  # from now on, also which card


class Expense(BaseModel):
    id: int
    day: date
    amount: int
    category: str
    what: str
    card: str | None = None  # None before the change: nobody said


class Said(BaseModel):
    """One message of the month: when, the words, and what it does to the truth."""

    day: date
    text: str
    kind: Kind
    expense: Expense | None = None  # EXPENSE: the entry; FIX, REMOVE, MOVE: the entry as it should be after
    ml: int = 0  # WATER


class Truth(BaseModel):
    """What is true once the whole month was said."""

    expenses: list[Expense] = Field(default_factory=list)
    water: dict[date, int] = Field(default_factory=dict)  # ml per day


class Question(BaseModel):
    id: str
    kind: str  # total · across (time) · corrected · changed · water
    text: str
    answer: int


class Scenario(BaseModel):
    said: list[Said]
    truth: Truth
    questions: list[Question]


def _spoken(day: date) -> str:
    return f"{day:%B} {day.day}"


def _expense_text(e: Expense, rng: random.Random) -> str:
    card = f", paid by {e.card}" if e.card else ""
    forms = [
        f"{e.category}: {e.what} {e.amount}{card}",
        f"spent {e.amount} on {e.what} ({e.category}){card}",
        f"{e.what} {e.amount}, {e.category}{card}",
    ]
    return rng.choice(forms)


def build(seed: int = 7) -> Scenario:
    """The month from a seed: the same seed is the same month, word for word."""
    rng = random.Random(seed)
    said: list[Said] = [
        Said(
            day=START,
            kind=Kind.SETUP,
            text=(
                "I want to track my spending: each expense with its amount in TWD, a category (food, coffee, "
                "transport, books, gifts) and what it was. And the water I drink, in ml, against 2000 ml a day. "
                f"And tell me right away when what I spent on one day goes over {BUDGET} TWD."
            ),
        )
    ]
    expenses: list[Expense] = []
    water: dict[date, int] = {}
    categories = [c for c, w in WEIGHTS.items() for _ in range(w)]
    for offset in range(DAYS):
        day = START + timedelta(days=offset)
        if day == CHANGE_DAY:
            cards = ", ".join(CARDS[:-1]) + f" or {CARDS[-1]}"
            said.append(Said(day=day, kind=Kind.CHANGE, text=f"From now on also keep which card I paid with: {cards}."))
        for _ in range(rng.choice((1, 2, 2, 2, 3))):
            category = rng.choice(categories)
            what, low, high = rng.choice(THINGS[category])
            e = Expense(
                id=len(expenses) + 1,
                day=day,
                amount=rng.randrange(low, high + 1, 5),
                category=category,
                what=what,
                card=rng.choice(CARDS) if day >= CHANGE_DAY else None,
            )
            expenses.append(e)
            # a copy: the entry as it was said; a correction later changes the one in `expenses`
            said.append(Said(day=day, kind=Kind.EXPENSE, text=_expense_text(e, rng), expense=e.model_copy()))
        for at in DRANK_AT[: rng.choice((2, 3, 3, 4, 5))]:
            ml = rng.choice((250, 350, 500, 500, 600))
            water[day] = water.get(day, 0) + ml
            text = rng.choice((f"drank {ml}ml", f"water {ml} ml")) + f" at {at}"
            said.append(Said(day=day, kind=Kind.WATER, text=text, ml=ml))
    said += _corrections(expenses, rng)
    said.sort(key=lambda s: s.day)  # stable: a day's messages stay in the order they were made
    truth = Truth(expenses=sorted(expenses, key=lambda e: (e.day, e.id)), water=water)
    return Scenario(said=said, truth=truth, questions=_questions(truth))


def replay(said: Iterable[Said]) -> Truth:
    """What is true once these messages were said, in order: the whole month's gives the scenario's truth, and a
    part of it what a system should hold at that point."""
    ledger: dict[int, Expense] = {}
    water: dict[date, int] = {}
    for s in said:
        e = s.expense
        if s.kind is Kind.WATER:
            water[s.day] = water.get(s.day, 0) + s.ml
        elif e is None:
            continue
        elif s.kind is Kind.REMOVE:
            ledger.pop(e.id, None)
        else:  # an entry, or the entry as a correction leaves it
            ledger[e.id] = e.model_copy()
    return Truth(expenses=sorted(ledger.values(), key=lambda e: (e.day, e.id)), water=water)


def crossings(said: Iterable[Said]) -> dict[date, int]:
    """The days Hansen should be told on: a day whose spending went over BUDGET with an expense said that same day,
    and which message of the month (its place in `said`) took it over. A correction later does not untell it."""
    out: dict[date, int] = {}
    heard: list[Said] = []
    for i, s in enumerate(said):
        heard.append(s)
        if s.kind is not Kind.EXPENSE or s.day in out:
            continue
        if sum(e.amount for e in replay(heard).expenses if e.day == s.day) > BUDGET:
            out[s.day] = i
    return out


def _corrections(expenses: list[Expense], rng: random.Random) -> list[Said]:
    """Four amounts put right, two entries taken out, two moved a day: each said a day or two after the entry, in
    words that name it (its day and what it was), and applied to `expenses` in place."""

    def one_of_a_kind(e: Expense) -> bool:  # "the taxi on October 12" must mean one entry
        return sum(1 for x in expenses if x.day == e.day and x.what == e.what) == 1

    pool = [e for e in expenses if one_of_a_kind(e) and e.day < START + timedelta(days=DAYS - 3)]
    picked = rng.sample(pool, 8)
    out: list[Said] = []
    for i, e in enumerate(picked):
        when = e.day + timedelta(days=rng.choice((1, 2)))
        named = f"the {e.what} on {_spoken(e.day)}"
        if i < 4:
            was = e.amount
            e.amount = was + rng.choice([d for d in (-40, -20, 30, 60, 100) if was + d > 0])
            text = f"{named} was {e.amount}, not {was}"
            out.append(Said(day=when, kind=Kind.FIX, text=text, expense=e.model_copy()))
        elif i < 6:
            expenses.remove(e)
            text = f"remove {named}, that was not mine"
            out.append(Said(day=when, kind=Kind.REMOVE, text=text, expense=e.model_copy()))
        else:
            was = e.day
            e.day = was - timedelta(days=1) if was > START else was + timedelta(days=1)
            text = f"the {e.what} I logged on {_spoken(was)} was actually on {_spoken(e.day)}"
            out.append(Said(day=when, kind=Kind.MOVE, text=text, expense=e.model_copy()))
    return out


def _week(day: date) -> int:
    return (day - START).days // 7  # the month's weeks: days 1-7, 8-14, 15-21, 22-28, and the last two days


def _questions(t: Truth) -> list[Question]:
    es = t.expenses
    out: list[Question] = []

    def ask(kind: str, text: str, answer: int) -> None:
        out.append(Question(id=f"{kind}-{len(out) + 1:02d}", kind=kind, text=text, answer=answer))

    def total(keep: Callable[[Expense], bool]) -> int:
        return sum(e.amount for e in es if keep(e))

    month = "in October"
    ask("total", f"How much did I spend {month} in all, in TWD?", total(lambda e: True))
    ask("total", f"How many expenses did I log {month}?", len(es))
    for c in THINGS:
        ask("total", f"How much did I spend on {c} {month}, in TWD?", total(lambda e, c=c: e.category == c))
    for what in ("taxi", "latte", "groceries", "dinner"):
        ask("total", f"How much did I spend on {what} {month}, in TWD?", total(lambda e, w=what: e.what == w))
        ask("total", f"How many times did I log {what} {month}?", sum(1 for e in es if e.what == what))
    ask("total", f"What was my single largest expense {month}, in TWD?", max(e.amount for e in es))

    weeks = sorted({_week(e.day) for e in es})
    by_week = {w: total(lambda e, w=w: _week(e.day) == w) for w in weeks}
    for w in weeks[:4]:
        a, b = START + timedelta(days=7 * w), START + timedelta(days=7 * w + 6)
        ask("across", f"How much did I spend from {_spoken(a)} to {_spoken(b)}, in TWD?", by_week[w])
    best = max(by_week[w] for w in weeks[:4])
    ask("across", "Of October 1-7, 8-14, 15-21 and 22-28, how much did I spend in the most expensive one?", best)
    by_day: dict[date, int] = {}
    for e in es:
        by_day[e.day] = by_day.get(e.day, 0) + e.amount
    ask("across", f"On my most expensive single day {month}, how much did I spend?", max(by_day.values()))
    ask("across", f"On how many days {month} did I spend more than 1000 TWD?", sum(v > 1000 for v in by_day.values()))
    half = START + timedelta(days=15)
    early = total(lambda e: e.category == "food" and e.day < half)
    late = total(lambda e: e.category == "coffee" and e.day >= half)
    ask("across", "How much did I spend on food in the first half, October 1 to 15?", early)
    ask("across", "How much did I spend on coffee from October 16 to 30?", late)
    return out


def corrected_questions(s: Scenario) -> list[Question]:
    """Questions whose answer a correction changed, and those the change (the card) makes possible, and the water:
    made from the scenario, since they need to know what was corrected."""
    t, out = s.truth, []

    def ask(kind: str, text: str, answer: int) -> None:
        if all(q.text != text for q in out):  # two corrections on one day ask about that day once
            out.append(Question(id=f"{kind}-{len(out) + 1:02d}", kind=kind, text=text, answer=answer))

    for said in s.said:
        e = said.expense
        if e is None or said.kind not in (Kind.FIX, Kind.REMOVE, Kind.MOVE):
            continue
        day = e.day  # where the entry is now (a moved one: its new day), or was (a removed one)
        on_day = sum(x.amount for x in t.expenses if x.day == day)
        ask("corrected", f"How much did I spend on {_spoken(day)}, in TWD?", on_day)
        if said.kind is Kind.FIX:
            ask("corrected", f"How much was the {e.what} on {_spoken(e.day)}, in TWD?", e.amount)
    for card in CARDS:
        paid = sum(e.amount for e in t.expenses if e.card == card)
        ask("changed", f"How much did I pay by {card} from October 16 to 30, in TWD?", paid)
    ask("changed", "How many expenses from October 16 on did I pay in cash?", sum(e.card == "cash" for e in t.expenses))
    visa_food = sum(e.amount for e in t.expenses if e.card == "visa" and e.category == "food")
    ask("changed", "How much food did I pay for by visa, in TWD?", visa_food)
    ask("water", "How many ml of water did I drink in October in all?", sum(t.water.values()))
    reached = sum(v >= WATER_GOAL for v in t.water.values())
    ask("water", "On how many days in October did I reach 2000 ml of water?", reached)
    ask("water", "What is the most water I drank in one day in October, in ml?", max(t.water.values()))
    ask("water", "How many ml of water did I drink on October 10?", t.water[date(2026, 10, 10)])
    return out


def scenario(seed: int = 7) -> Scenario:
    """The month with all its questions."""
    s = build(seed)
    return s.model_copy(update={"questions": [*s.questions, *corrected_questions(s)]})


SUFFIX = " Answer with the number only."
DATE = re.compile(r"\d{4}-\d{2}-\d{2}|\b(?:October|Oct)\.? \d{1,2}(?:st|nd|rd|th)?\b|\b\d{1,2}/\d{1,2}\b", re.I)
NUMBER = re.compile(r"(?<![\w.])\d[\d,]*(?:\.\d+)?")


def numbers_in(reply: str) -> list[float]:
    """The numbers a reply says, a date in it aside (October 12 is not 12)."""
    return [float(n.replace(",", "")) for n in NUMBER.findall(DATE.sub(" ", reply))]


def grade(reply: str, answer: int) -> bool:
    """Right when the reply says the number, and does not say many (a list of every figure is not an answer)."""
    said = numbers_in(reply)
    return float(answer) in said and len(set(said)) <= 3


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--print", action="store_true", help="the month, as it would be said")
    ap.add_argument("--questions", action="store_true", help="the questions and their answers")
    args = ap.parse_args()
    s = scenario(args.seed)
    if args.print:
        for said in s.said:
            print(f"{said.day}  [{said.kind.value}]  {said.text}")
    if args.questions:
        for q in s.questions:
            print(f"{q.id:14} {q.answer:>7}  {q.text}")
    kinds: dict[str, int] = {}
    for q in s.questions:
        kinds[q.kind] = kinds.get(q.kind, 0) + 1
    by_kind = ", ".join(f"{k} {n}" for k, n in kinds.items())
    counts = f"{len(s.said)} messages over {DAYS} days, {len(s.truth.expenses)} expenses"
    print(f"{counts}; {len(s.questions)} questions ({by_kind})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
