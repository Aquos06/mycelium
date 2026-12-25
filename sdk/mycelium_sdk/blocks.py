"""A module's data as a block: a table, a chart, stats, details or a meter. Main shows one under a reply (`show`),
a module page shows its views (views.py), and both build them here, from the module's own reply.

A BlockSpec says how to see the data: which kind, where in the reply (`path`), which fields, a title. `build` turns
a reply into the block, or raises BlockError with what does not fit, in words a model can act on. Each value goes
out twice, as data (`v`: to sort and to plot) and as it reads (`s`: "NT$350", "Nov 7"), so only this formats and
every reader says the same. `text` is the block in plain monospace lines, for a channel that shows only text.

    table    rows: a list of records, a map of name -> number (or -> record)
    chart    bar (amounts by a name, largest first; by a date, in order), line or area (over time); 1-4 series
             share or pie (one whole split into its parts, the largest first, the tail as Other; one series: a
             share is one split bar, a pie a ring),
             stacked (two to four numbers per name in one bar, the largest sum first)
             A view that compares (views.py `compare`) is bars of two series, this period and the one before,
             each name with how far it moved (`compared`).
    stats    a few headline numbers of one record
    details  one record, every field labelled
    meter    one number against a goal (a field of the record, or a goal given)

One more block is not made from a BlockSpec: a page (`page`), for what none of the above can draw. It carries an
HTML document written for it once and the module's data as it is; the web app runs the document in a locked frame
(no network, no way to the app or the session) and hands it the data. Only a view Hansen kept has one (views.py).
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Mapping
from datetime import date, datetime, tzinfo
from enum import StrEnum
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .text import cut

MAX_ROWS = 100  # a table's rows; `total` says how many the data had
MAX_BARS = 12  # a bar chart's bars, largest first
MAX_POINTS = 90  # a line's points, the latest kept
MAX_SERIES = 4  # a chart's series: the colours that stay apart for everyone
MAX_PARTS = 6  # a share's parts: more are the largest five and Other
OTHER = "Other"
THE_REST = "The rest"  # when a part of the data is itself called Other
MAX_FIGURES = 6  # stats; details take MAX_DETAILS
MAX_DETAILS = 12
MAX_COLUMNS = 6  # a table's columns when `show` names none
MAX_AUTO = 4  # blocks made from one reply's shape (auto)
# Both as the bus carries them (JSON, a character outside ASCII is six): twelve kept pages go to the web app in one
# reply and four blocks can stand under another, and a message on the bus is 1 MB at most.
MAX_HTML = 60_000  # a page's document
MAX_PAGE_DATA = 120_000  # the data a page is handed


def carried(value: Any) -> int:
    """How much of a message `value` takes on the bus."""
    return len(json.dumps(value, default=str))


TEXT_ROWS = 15  # rows in a table's text: a phone shows no more
TEXT_MAX = 3500  # a block's text: one Telegram message, with its title
BAR_WIDTH = 16  # characters of the longest bar in a chart's text
CELL_WIDTH = 24  # characters of a cell in a table's text

ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
ISO_TIME = re.compile(r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}")
CURRENCIES = {  # symbol, decimals
    "TWD": ("NT$", 0),
    "USD": ("$", 2),
    "EUR": ("€", 2),
    "GBP": ("£", 2),
    "JPY": ("¥", 0),
    "CNY": ("CN¥", 2),
    "HKD": ("HK$", 2),
    "SGD": ("S$", 2),
    "IDR": ("Rp", 0),
    "KRW": ("₩", 0),
}


class Kind(StrEnum):
    TABLE = "table"
    CHART = "chart"
    STATS = "stats"
    DETAILS = "details"
    METER = "meter"


class ChartType(StrEnum):
    BAR = "bar"
    LINE = "line"
    AREA = "area"
    SHARE = "share"  # one whole, split into its parts
    PIE = "pie"  # the same whole and parts, drawn as a ring
    STACKED = "stacked"  # several numbers per name, in one bar


class Format(StrEnum):
    AUTO = "auto"  # what the values look like
    TEXT = "text"
    NUMBER = "number"
    MONEY = "money"
    PERCENT = "percent"
    DATE = "date"
    BOOL = "bool"


NUMERIC = {Format.NUMBER, Format.MONEY, Format.PERCENT}


class BlockError(ValueError):
    """The data cannot be shown that way; the message says why, in words a model can act on."""


# ---- the blocks, as they go out ---------------------------------------------------------------------------


class Cell(BaseModel):
    v: float | str | bool | None = None  # the value: a number, an ISO date, text; a percent in points (75 for 75%)
    s: str = ""  # as it reads


class Column(BaseModel):
    key: str
    label: str
    format: Format  # never auto
    prefix: str = ""  # an axis tick's: "NT$" for money
    suffix: str = ""  # "%" for a percent

    @property
    def numeric(self) -> bool:
        return self.format in NUMERIC


class Figure(BaseModel):
    """One labelled value: a stat, a detail."""

    label: str
    value: Cell


class Point(BaseModel):
    x: Cell
    y: list[Cell]  # one per series
    total: Cell | None = None  # a stacked bar's: the sum of its series, as it reads
    other: bool = False  # a share's folded tail: no part of the data, whatever it is called
    change: Cell | None = None  # a comparison's: how far the first series moved from the second ("+12%", "new")


class TableBlock(BaseModel):
    kind: Literal[Kind.TABLE] = Kind.TABLE
    title: str = ""
    columns: list[Column]
    rows: list[list[Cell]]  # a cell per column
    total: int  # rows in the data; `rows` holds at most MAX_ROWS
    text: str = ""
    module: str = ""  # whose data it is, when Main showed it in a chat: the block can open that module's page


class ChartBlock(BaseModel):
    kind: Literal[Kind.CHART] = Kind.CHART
    chart: ChartType
    title: str = ""
    x: Column
    series: list[Column] = Field(min_length=1, max_length=MAX_SERIES)
    points: list[Point]
    total: int  # points in the data; a bar chart keeps the largest MAX_BARS, a line the latest MAX_POINTS
    text: str = ""
    module: str = ""  # whose data it is, when Main showed it in a chat: the block can open that module's page


class StatsBlock(BaseModel):
    kind: Literal[Kind.STATS] = Kind.STATS
    title: str = ""
    stats: list[Figure] = Field(min_length=1, max_length=MAX_FIGURES)
    text: str = ""
    module: str = ""  # whose data it is, when Main showed it in a chat: the block can open that module's page


class DetailsBlock(BaseModel):
    kind: Literal[Kind.DETAILS] = Kind.DETAILS
    title: str = ""
    items: list[Figure] = Field(min_length=1, max_length=MAX_DETAILS)
    text: str = ""
    module: str = ""  # whose data it is, when Main showed it in a chat: the block can open that module's page


class MeterBlock(BaseModel):
    kind: Literal[Kind.METER] = Kind.METER
    title: str = ""
    label: str
    value: Cell
    max: Cell
    text: str = ""
    module: str = ""  # whose data it is, when Main showed it in a chat: the block can open that module's page


class PageBlock(BaseModel):
    """A page written for a view none of the blocks can draw: its document, and the module's data it is handed."""

    kind: Literal["page"] = "page"
    title: str = ""
    html: str = Field(min_length=1)  # one self-contained document; the app runs it locked away
    data: Any = None  # the module's reply (at the view's path), as it came: the document reads it as `DATA`
    text: str = ""
    module: str = ""  # whose data it is, when Main showed it in a chat: the block can open that module's page


Block = Annotated[
    TableBlock | ChartBlock | StatsBlock | DetailsBlock | MeterBlock | PageBlock, Field(discriminator="kind")
]


def page(html: str, reply: Mapping[str, Any], path: str = "", title: str = "", source: str = "the module") -> PageBlock:
    """The page block of a document and what `source` answered now (at `path`). BlockError when the data is not
    there, or is more than a page is handed."""
    try:
        data = _get({k: v for k, v in reply.items() if k != "ok"}, path)
    except KeyError as e:
        fields = ", ".join(k for k in reply if k != "ok") or "none"
        raise BlockError(f"no {e.args[0]!r} in the reply of {source}; its fields: {fields}") from None
    size = carried(data)
    if size > MAX_PAGE_DATA:
        raise BlockError(f"the reply of {source} is too much for a page ({size:,} characters): ask it for less")
    title = title.strip()
    text = f"{title or 'A page'}: a page made for this, shown in the web app"
    return PageBlock(title=title, html=html, data=data, text=text)


# ---- what `show` asks for ---------------------------------------------------------------------------------


class FieldArg(BaseModel):
    key: str = Field(min_length=1, max_length=80, description="the field in the data, as the module's reply names it")
    label: str = Field(default="", max_length=40, description="how it reads; the key when empty")
    format: Format = Field(
        default=Format.AUTO, description="money for amounts, percent, date, number, text, bool; auto guesses"
    )

    @model_validator(mode="before")
    @classmethod
    def _bare_key(cls, data: Any) -> Any:
        """`amount` for `{key: amount}`: how a manifest writes most fields."""
        return {"key": data} if isinstance(data, str) else data


class BlockSpec(BaseModel):
    """How to see a module's reply: the kind of block, where in the reply its data is, which fields, a title."""

    kind: Kind = Field(
        description=(
            "table: a list of entries · chart: numbers by a name or over time · stats: a few headline numbers · "
            "details: one record · meter: one number against a goal"
        )
    )
    path: str = Field(
        default="",
        max_length=120,
        description="where the data is in the reply, as dotted keys: expenses, by_category; empty for the whole reply",
    )
    title: str = Field(default="", max_length=80, description="a short title")
    fields: list[FieldArg] = Field(
        default_factory=list,
        max_length=8,
        description=(
            "table: its columns, in order · chart: the name or date field first, then 1 to 4 number fields · "
            "stats, details: the values to show · meter: the value, then the goal's field if the data has one. "
            "Empty: the data's own fields"
        ),
    )
    chart: ChartType = Field(
        default=ChartType.BAR,
        description=(
            "chart only: bar for amounts by name · line or area for over time · share or pie for how one total "
            "splits into its parts (pie when a pie or a donut is asked for) · stacked for two to four numbers per "
            "name in one bar (what each total is made of)"
        ),
    )
    goal: float | None = Field(default=None, description="meter only: the goal when the data has none (2000 for 2 l)")

    @model_validator(mode="before")
    @classmethod
    def _show(cls, data: Any) -> Any:
        """`show: table` for `kind: table`: how a manifest's view reads."""
        if isinstance(data, dict) and "show" in data and "kind" not in data:
            return {**{k: v for k, v in data.items() if k != "show"}, "kind": data["show"]}
        return data


# ---- formatting --------------------------------------------------------------------------------------------


class Formatter(BaseModel):
    """How Main writes a value: its currency for money, its zone for times."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    currency: str = "TWD"
    zone: tzinfo | None = None
    today: date | None = None  # a date this year reads without its year
    money: bool = False  # the data speaks of money (money_around): a `total` in it is money too

    def resolve(self, fmt: Format, values: list[Any], key: str = "") -> Format:
        """`auto`, from the values (all numbers: number; all ISO dates: date; ...) and, for money, the key."""
        if fmt != Format.AUTO:
            return fmt
        present = [v for v in values if v is not None and v != ""]
        if not present:
            return Format.TEXT
        if all(isinstance(v, bool) for v in present):
            return Format.BOOL
        if all(_number(v) is not None and not isinstance(v, bool) for v in present):
            return Format.MONEY if _moneyish(key, self.money) else Format.NUMBER
        if all(isinstance(v, str) and (ISO_DATE.match(v) or ISO_TIME.match(v)) for v in present):
            return Format.DATE
        return Format.TEXT

    def affix(self, fmt: Format) -> tuple[str, str]:
        if fmt == Format.MONEY:
            symbol, _ = CURRENCIES.get(self.currency.upper(), (f"{self.currency} ", 2))
            return symbol, ""
        return ("", "%") if fmt == Format.PERCENT else ("", "")

    def cell(self, value: Any, fmt: Format) -> Cell:
        if value is None or value == "":
            return Cell(v=None, s="—")
        match fmt:
            case Format.NUMBER | Format.MONEY | Format.PERCENT:
                n = _number(value)
                if n is None:
                    return Cell(v=str(value), s=str(value))
                if fmt == Format.PERCENT:
                    n = n * 100 if abs(n) <= 1 else n  # 0.75 and 75 are both 75%
                    return Cell(v=n, s=f"{_digits(n, 1)}%")
                if fmt == Format.MONEY:
                    symbol, decimals = CURRENCIES.get(self.currency.upper(), (f"{self.currency} ", 2))
                    sign = "-" if n < 0 else ""
                    return Cell(v=n, s=f"{sign}{symbol}{_digits(abs(n), decimals, keep=decimals > 0 and n % 1 != 0)}")
                return Cell(v=n, s=_digits(n, 2))
            case Format.DATE:
                return Cell(v=str(value), s=self.when(str(value)))
            case Format.BOOL:
                yes = value if isinstance(value, bool) else str(value).lower() in ("true", "yes", "1")
                return Cell(v=bool(yes), s="yes" if yes else "no")
            case _:
                return Cell(v=_plain(value), s=_plain(value))

    def when(self, iso: str) -> str:
        """ "Nov 7", "Nov 7, 2025", "Nov 7 14:05": a date, or a time in Main's zone."""
        try:
            if ISO_DATE.match(iso):
                d, clock = date.fromisoformat(iso), ""
            else:
                t = datetime.fromisoformat(iso.replace("Z", "+00:00"))
                if t.tzinfo and self.zone:
                    t = t.astimezone(self.zone)
                d, clock = t.date(), f" {t:%H:%M}"
        except ValueError:
            return iso
        year = "" if self.today is None or d.year == self.today.year else f", {d.year}"
        return f"{d:%b} {d.day}{year}{clock}"


def _number(v: Any) -> float | None:
    if isinstance(v, bool):
        return None
    if isinstance(v, int | float):
        return float(v) if math.isfinite(v) else None
    if isinstance(v, str):
        try:
            n = float(v.replace(",", "").strip())
        except ValueError:
            return None
        return n if math.isfinite(n) else None
    return None


MONEY = re.compile(r"(amount|cost|price|spent|spend|paid|balance|fee|income|budget|revenue|salary|expense|currency)")
SUM = re.compile(r"(total|sum|subtotal)")


def _moneyish(key: str, money_around: bool) -> bool:
    """`amount`, `price`: money. `total`: money only where the data speaks of money (an `amount` beside it, a
    `currency`): hello's total is a count of messages."""
    k = key.lower()
    return bool(MONEY.search(k)) or (money_around and bool(SUM.search(k)))


def money_around(data: Any) -> bool:
    """Whether a reply speaks of money anywhere: one of its keys, or a key of the first rows of a list in it."""
    keys: list[str] = []
    if isinstance(data, Mapping):
        keys += [str(k) for k in data]
        for v in data.values():
            if isinstance(v, list):
                keys += [str(k) for r in v[:3] if isinstance(r, Mapping) for k in r]
    return any(MONEY.search(k.lower()) for k in keys)


def _digits(n: float, decimals: int, keep: bool = False) -> str:
    """1234.5 -> "1,234.5"; trailing zeros dropped unless `keep` (money with cents keeps both)."""
    text = f"{n:,.{decimals}f}"
    if decimals and not keep:
        text = text.rstrip("0").rstrip(".")
    return text


def _plain(v: Any) -> str:
    if isinstance(v, list):
        return ", ".join(_plain(x) for x in v)
    if isinstance(v, dict):
        return ", ".join(f"{k}: {_plain(x)}" for k, x in v.items())
    return str(v)


def _label(key: str) -> str:
    """`by_category` -> "Category", `total_ml` -> "Total ml"."""
    words = key.split(".")[-1].removeprefix("by_").replace("_", " ").replace("-", " ").strip()
    return (words[:1].upper() + words[1:]) or key


def _get(data: Any, path: str) -> Any:
    """`a.b.0.c` into dicts and lists."""
    at = data
    for part in [p for p in path.split(".") if p]:
        if isinstance(at, Mapping) and part in at:
            at = at[part]
        elif isinstance(at, list) and part.isdigit() and int(part) < len(at):
            at = at[int(part)]
        else:
            raise KeyError(part)
    return at


# ---- data -> rows, a record ------------------------------------------------------------------------------


def _rows(data: Any, names: tuple[str, str]) -> list[dict[str, Any]]:
    """A list of records; a list of values (one field, `value`); a map of name -> value or -> record, as rows with
    the name under names[0] and a value under names[1]."""
    if isinstance(data, list):
        if not data:
            return []
        if all(isinstance(r, Mapping) for r in data):
            return [dict(r) for r in data]
        return [{names[1]: r} for r in data]
    if isinstance(data, Mapping) and data:
        if all(isinstance(v, Mapping) for v in data.values()):
            return [{names[0]: k, **v} for k, v in data.items()]
        return [{names[0]: k, names[1]: v} for k, v in data.items()]
    raise BlockError("that data is not a list of entries or a map of names to values")


def _record(data: Any) -> dict[str, Any]:
    if isinstance(data, Mapping):
        return {k: v for k, v in data.items() if k != "ok"}
    if isinstance(data, list) and len(data) == 1 and isinstance(data[0], Mapping):
        return dict(data[0])
    raise BlockError("that data is not one record (an object of named values)")


def _value(row: Mapping[str, Any], key: str) -> Any:
    try:
        return _get(row, key)
    except KeyError:
        return None


def _keys(rows: list[dict[str, Any]]) -> list[str]:
    seen: dict[str, None] = {}
    for r in rows[:50]:
        for k, v in r.items():
            if not isinstance(v, Mapping | list):
                seen.setdefault(k, None)
    return list(seen)


def _fields(asked: list[FieldArg], keys: list[str], names: tuple[str, str] | None = None) -> list[FieldArg]:
    """The fields `show` named, matched to the data; a map's two (its name, its value) take the first two names
    given, whatever they are called. None named: the data's own."""
    if not asked:
        return [FieldArg(key=k) for k in keys]
    out = []
    for i, f in enumerate(asked):
        if f.key in keys or "." in f.key:
            out.append(f)
        elif names is not None and i < 2:
            out.append(f.model_copy(update={"key": names[i], "label": f.label or _label(f.key)}))
        else:
            raise BlockError(f"no field {f.key!r} in that data; its fields: {', '.join(keys) or 'none'}")
    return out


def places(reply: Mapping[str, Any], kind: Kind) -> dict[str, list[str]]:
    """Where in a module's reply a block of `kind` can find its data, by `path` ("" for the reply itself), with the
    fields there as `build` names them: for a table or a chart each list (of records or of values) and each map
    (names to values, or to records); for stats, details or a meter each object of named values, or a list of one.
    At the top of the reply, and one level into an object that is none of those (a wrapper: {"week": {"total": 3,
    "days": [...]}}). A key with a dot cannot be a path, so it is never offered."""
    out: dict[str, list[str]] = {}

    def add(path: str, value: Any) -> None:
        if fields := _fields_at(path, value, kind):
            out[path] = fields

    data = {k: v for k, v in reply.items() if k != "ok"}
    if not (len(data) == 1 and isinstance(next(iter(data.values())), Mapping | list)):  # not a wrapper: {"days": ...}
        add("", data)
    for key, value in data.items():
        if "." in key:
            continue
        add(key, value)
        if isinstance(value, Mapping) and key not in out:
            for inner, deeper in value.items():
                if "." not in inner:
                    add(f"{key}.{inner}", deeper)
    return out


def _fields_at(path: str, value: Any, kind: Kind) -> list[str]:
    """The fields a block of `kind` would find in `value` at `path`; [] when it is not data for one. The first 50
    entries tell, as they do in `_keys`."""
    if not value:
        return []
    if kind in (Kind.TABLE, Kind.CHART):
        if isinstance(value, list):
            head: Any = value[:50]
            items = head
        elif isinstance(value, Mapping):
            head = dict(list(value.items())[:50])
            items = list(head.values())
        else:
            return []
        if all(isinstance(v, Mapping) for v in items) or not any(isinstance(v, Mapping | list) for v in items):
            return _keys(_rows(head, _names(BlockSpec(kind=kind, path=path), value)))
        return []
    if isinstance(value, list) and len(value) == 1:
        value = value[0]  # one record, as `_record` takes it
    if isinstance(value, Mapping):
        return [k for k, v in value.items() if k != "ok" and not isinstance(v, Mapping | list)]
    return []


# ---- building a block -------------------------------------------------------------------------------------


def build(
    args: BlockSpec, reply: Mapping[str, Any], fmt: Formatter, source: str = "the module"
) -> TableBlock | ChartBlock | StatsBlock | DetailsBlock | MeterBlock:
    """The block `args` asks for, from `reply` (the answer of `source`, a module's request: expenses.summary).
    BlockError when the data does not fit it."""
    fmt = fmt.model_copy(update={"money": money_around(reply)})
    try:
        data = _get({k: v for k, v in reply.items() if k != "ok"}, args.path)
    except KeyError as e:
        fields = ", ".join(k for k in reply if k != "ok") or "none"
        raise BlockError(f"no {e.args[0]!r} in the reply of {source}; its fields: {fields}") from None
    title = args.title.strip()
    match args.kind:
        case Kind.TABLE:
            block = _table(args, data, fmt, title)
        case Kind.CHART:
            block = _chart(args, data, fmt, title)
        case Kind.STATS:
            block = _figures(args, data, fmt, title, stats=True)
        case Kind.DETAILS:
            block = _figures(args, data, fmt, title, stats=False)
        case _:
            block = _meter(args, data, fmt, title)
    return block.model_copy(update={"text": text_of(block)})


def _column(f: FieldArg, rows: list[dict[str, Any]], fmt: Formatter) -> Column:
    resolved = fmt.resolve(f.format, [_value(r, f.key) for r in rows], f.key)
    prefix, suffix = fmt.affix(resolved)
    return Column(key=f.key, label=f.label or _label(f.key), format=resolved, prefix=prefix, suffix=suffix)


def _names(args: BlockSpec, data: Any) -> tuple[str, str]:
    """What a map's two columns are called: its path's name ("category" for by_category), and "value"."""
    base = args.path.split(".")[-1].removeprefix("by_") if args.path and isinstance(data, Mapping) else ""
    return base or "name", "value"


def _table(args: BlockSpec, data: Any, fmt: Formatter, title: str) -> TableBlock:
    names = _names(args, data)
    rows = _rows(data, names)
    keys = _keys(rows)
    fields = _fields(args.fields, keys, names if isinstance(data, Mapping) else None)
    if not args.fields:
        fields = fields[:MAX_COLUMNS]
    if not fields:
        raise BlockError("that data has no fields to show")
    columns = [_column(f, rows, fmt) for f in fields]
    cells = [[fmt.cell(_value(r, c.key), c.format) for c in columns] for r in rows[:MAX_ROWS]]
    return TableBlock(title=title, columns=columns, rows=cells, total=len(rows))


def _chart(args: BlockSpec, data: Any, fmt: Formatter, title: str) -> ChartBlock:
    names = _names(args, data)
    rows = _rows(data, names)
    if not rows:
        raise BlockError("that data is empty: nothing to chart")
    fields = _chart_fields(args, data, rows, names)
    if len(fields) < 2:
        raise BlockError("a chart needs a name or date field, then one to four number fields")
    if len(fields) > MAX_SERIES + 1:
        raise BlockError(f"a chart shows at most {MAX_SERIES} series: name fewer number fields")
    x = _column(fields[0], rows, fmt)
    series = [_column(f, rows, fmt) for f in fields[1:]]
    if not all(s.numeric for s in series):
        bad = ", ".join(s.key for s in series if not s.numeric)
        raise BlockError(f"a chart's series are numbers; not these: {bad}")
    over_time = x.format == Format.DATE  # a line by name keeps the data's order
    points = [
        Point(x=fmt.cell(_value(r, x.key), x.format), y=[fmt.cell(_value(r, s.key), s.format) for s in series])
        for r in rows
    ]
    total = len(points)
    if over_time:
        points.sort(key=lambda p: str(p.x.v))
    match args.chart:
        case ChartType.SHARE | ChartType.PIE:
            points = _parts(points, series, fmt, args.chart.value)
        case ChartType.STACKED:
            points = _stacks(points, series, fmt, {f.key: f.format for f in fields[1:]})
            if not over_time:
                points.sort(key=lambda p: -_sum(p))
                points = points[:MAX_BARS]
            else:
                points = points[-MAX_BARS:]
        case ChartType.BAR:
            if not over_time:  # ranked: the largest first
                points.sort(key=lambda p: -(p.y[0].v if isinstance(p.y[0].v, float) else -math.inf))
                points = points[:MAX_BARS]
            else:
                points = points[-MAX_BARS:]
        case _:
            points = points[-MAX_POINTS:]
    return ChartBlock(chart=args.chart, title=title, x=x, series=series, points=points, total=total)


def _chart_fields(args: BlockSpec, data: Any, rows: list[dict[str, Any]], names: tuple[str, str]) -> list[FieldArg]:
    """A chart's fields: the ones named, or the data's own (the first field that is not a number names each point;
    the first number is the series)."""
    keys = _keys(rows)
    if args.fields:
        return _fields(args.fields, keys, names if isinstance(data, Mapping) else None)
    numbers = [k for k in keys if all(_number(_value(r, k)) is not None for r in rows if _value(r, k) is not None)]
    labels = [k for k in keys if k not in numbers]
    if not numbers:
        raise BlockError("that data has no numbers to chart")
    # a stacked chart is of several numbers: all the data has, up to the series a chart takes
    taken = numbers[:MAX_SERIES] if args.chart == ChartType.STACKED else numbers[:1]
    return [FieldArg(key=(labels or [names[0]])[0]), *(FieldArg(key=k) for k in taken)]


NOW, BEFORE = "now", "before"  # a comparison's two series, as its rows name them
NEW = "new"  # a name the period before did not have


def compared(
    args: BlockSpec,
    now: Mapping[str, Any],
    before: Mapping[str, Any],
    fmt: Formatter,
    labels: tuple[str, str],
    source: str = "the module",
) -> ChartBlock:
    """One number by a name, for two periods side by side: bars of two series (`labels`: This month, Last month),
    the largest now first, each with how far it moved. `now` and `before` are the same request's replies for the
    two periods; a name only one of them has still shows, the other side empty. BlockError when the data is not
    amounts by a name (over days there is nothing to line up: a line chart shows that)."""
    if args.kind != Kind.CHART or args.chart != ChartType.BAR:
        raise BlockError("a comparison is a bar chart: `kind: chart`, `chart: bar`")
    fmt = fmt.model_copy(update={"money": money_around(now) or money_around(before)})
    sides: list[dict[str, Any]] = []
    order: dict[str, None] = {}
    found: tuple[FieldArg, FieldArg] | None = None
    values: list[Any] = []
    for reply in (now, before):
        try:
            data = _get({k: v for k, v in reply.items() if k != "ok"}, args.path)
        except KeyError:
            data = None  # a period with nothing in it may leave the place out
        names = _names(args, data)
        rows = _rows(data, names) if data else []
        if not rows:
            sides.append({})
            continue
        fields = _chart_fields(args, data, rows, names)
        if len(fields) != 2:
            raise BlockError("a comparison is of one number by a name: name the name field, then one number field")
        found = found or (fields[0], fields[1])
        if fmt.resolve(fields[0].format, [_value(r, fields[0].key) for r in rows], fields[0].key) == Format.DATE:
            raise BlockError("a comparison lines up names (categories, places), not days: use a line chart over time")
        side = {str(_value(r, fields[0].key)): _value(r, fields[1].key) for r in rows}
        values += list(side.values())
        order.update(dict.fromkeys(side))
        sides.append(side)
    if found is None:
        raise BlockError(f"{source} has nothing for either period: nothing to compare")
    x, y = found
    kind = fmt.resolve(y.format, values, y.key)  # by the field's own name: `amount` is money, `now` would not be
    if kind not in NUMERIC:
        raise BlockError(f"a comparison's values are numbers; not {y.key}")
    rows = [{x.key: name, NOW: sides[0].get(name), BEFORE: sides[1].get(name)} for name in order]
    spec = BlockSpec(
        kind=Kind.CHART,
        title=args.title,
        fields=[
            x.model_copy(update={"format": Format.TEXT}),
            FieldArg(key=NOW, label=labels[0], format=kind),
            FieldArg(key=BEFORE, label=labels[1], format=kind),
        ],
    )
    block = _chart(spec, rows, fmt, args.title.strip())
    points = [p.model_copy(update={"change": _change(p.y[0], p.y[1])}) for p in block.points]
    block = block.model_copy(update={"points": points})
    return block.model_copy(update={"text": text_of(block)})


def _change(now: Cell, before: Cell) -> Cell | None:
    """How far a value moved from the one before, in percent of the one before: "+12%", "-40%", "new" where there
    was none. None when neither side has a number."""
    a = now.v if isinstance(now.v, float) else None
    b = before.v if isinstance(before.v, float) else None
    if a is None and b is None:
        return None
    if not b:
        return Cell(v=None, s=NEW) if a else None
    pct = float(round(((a or 0.0) - b) / abs(b) * 100))
    return Cell(v=pct, s=f"{'+' if pct > 0 else ''}{pct:,.0f}%" if pct else "0%")


def _amount(c: Cell) -> float:
    return c.v if isinstance(c.v, float) else 0.0


def _sum(p: Point) -> float:
    return sum(_amount(c) for c in p.y)


def _added(n: float, fmt: Formatter, kind: Format) -> Cell:
    """A sum of values already read (a percent already in points), written as they are: never scaled again."""
    if kind == Format.PERCENT:
        return Cell(v=n, s=f"{_digits(n, 1)}%")
    return fmt.cell(n, kind)


def _stacks(points: list[Point], series: list[Column], fmt: Formatter, asked: dict[str, Format]) -> list[Point]:
    """Each point with the sum of its series, written as the first one reads. BlockError when they do not add up
    to one bar: a single series, numbers of different kinds, an amount below zero. Kinds differ when the fields
    were given different formats (`asked`: money and a count), or a percent sits beside something else; a kind
    only guessed from a field's name (`food` beside `coffee`) does not count."""
    if len(series) < 2:
        raise BlockError(
            "a stacked chart needs two to four number fields: name them in `fields` after the name or date field "
            "(one number per name is `bar`)"
        )
    said = {asked.get(s.key, Format.AUTO) for s in series} - {Format.AUTO}
    percents = sum(s.format == Format.PERCENT for s in series)
    if len(said) > 1 or 0 < percents < len(series):
        told = ", ".join(f"{s.key} ({s.format.value})" for s in series)
        raise BlockError(f"a stacked chart adds its numbers, so they must be of one kind; these are not: {told}")
    if any(_amount(c) < 0 for p in points for c in p.y):
        raise BlockError("a stacked chart needs amounts of zero or more; these go below zero: use `bar`")
    return [p.model_copy(update={"total": _added(_sum(p), fmt, series[0].format)}) for p in points]


def _parts(points: list[Point], series: list[Column], fmt: Formatter, what: str = "share") -> list[Point]:
    """A whole's parts, the largest first: at most MAX_PARTS, the tail folded into one more (`other`: it is no part
    of the data; called Other, or The rest when a part already has that name). BlockError when the data is not one
    whole: several series, an amount below zero, nothing above it."""
    if len(series) != 1:
        raise BlockError(f"a {what} splits one total: name one number field (several per name is `stacked`)")
    if any(_amount(p.y[0]) < 0 for p in points):
        raise BlockError(f"a {what} needs amounts of zero or more; these go below zero: use `bar`")
    if not any(_amount(p.y[0]) > 0 for p in points):
        raise BlockError(f"a {what} needs an amount above zero: these are all zero")
    points = sorted(points, key=lambda p: -_amount(p.y[0]))
    if len(points) <= MAX_PARTS:
        return points
    kept, tail = points[: MAX_PARTS - 1], points[MAX_PARTS - 1 :]
    rest = _added(sum(_amount(p.y[0]) for p in tail), fmt, series[0].format)
    name = THE_REST if any(p.x.s.strip().lower() == OTHER.lower() for p in kept) else OTHER
    return [*kept, Point(x=Cell(v=None, s=name), y=[rest], other=True)]


def _figures(args: BlockSpec, data: Any, fmt: Formatter, title: str, stats: bool) -> StatsBlock | DetailsBlock:
    record = _record(data)
    keys = [k for k, v in record.items() if not isinstance(v, Mapping | list)]
    if stats and not args.fields:
        keys = [k for k in keys if _number(record[k]) is not None]
    fields = _fields(args.fields, list(record) if args.fields else keys)
    limit = MAX_FIGURES if stats else MAX_DETAILS
    if not fields:
        raise BlockError("that record has no numbers to show as stats" if stats else "that record has no fields")
    figures = []
    for f in fields[:limit]:
        value = _value(record, f.key)
        resolved = fmt.resolve(f.format, [value], f.key)
        figures.append(Figure(label=f.label or _label(f.key), value=fmt.cell(value, resolved)))
    if stats:
        return StatsBlock(title=title, stats=figures)
    return DetailsBlock(title=title, items=figures)


def _gauge(record: Mapping[str, Any], goal: float | None) -> list[FieldArg]:
    """A meter with no fields named: the record's one value, or its one number beside its goal (a number whose name
    says goal or target: ml and goal_ml). A `goal` given wins over the data's: then only the value is taken."""
    if len(record) == 1:
        return [FieldArg(key=next(iter(record)))]
    numbers = [k for k, v in record.items() if _number(v) is not None]
    goals = [k for k in numbers if "goal" in k.lower() or "target" in k.lower()]
    values = [k for k in numbers if k not in goals]
    if len(values) != 1 or len(goals) > 1:
        raise BlockError("a meter needs `fields`: the value, then the goal's field (or `goal`)")
    return [FieldArg(key=values[0]), *(FieldArg(key=g) for g in goals if goal is None)]


def _meter(args: BlockSpec, data: Any, fmt: Formatter, title: str) -> MeterBlock:
    record = _record(data) if not isinstance(data, int | float) else {"value": data}
    fields = _fields(args.fields, list(record)) if args.fields else _gauge(record, args.goal)
    value_field = fields[0]
    value = _number(_value(record, value_field.key))
    if value is None:
        raise BlockError(f"{value_field.key!r} is not a number")
    if len(fields) > 1:
        goal = _number(_value(record, fields[1].key))
        if goal is None:
            raise BlockError(f"{fields[1].key!r} is not a number")
    elif args.goal is not None:
        goal = args.goal
    else:
        raise BlockError("a meter needs a goal: a second field holding it, or `goal`")
    if goal <= 0:
        raise BlockError("a meter's goal is above zero")
    resolved = fmt.resolve(value_field.format, [value], value_field.key)
    return MeterBlock(
        title=title,
        label=value_field.label or _label(value_field.key),
        value=fmt.cell(value, resolved),
        max=fmt.cell(goal, resolved),
    )


def auto(
    reply: Mapping[str, Any], fmt: Formatter, name: str
) -> list[TableBlock | ChartBlock | StatsBlock | DetailsBlock | MeterBlock]:
    """Blocks from a reply's own shape, for a module that declares no views: its numbers as stats (a record without
    numbers as details), each map of numbers as bars, each list as a table. `name` titles the overview."""
    data = {k: v for k, v in reply.items() if k != "ok"}
    specs: list[BlockSpec] = []
    numbers = [k for k, v in data.items() if not isinstance(v, bool) and _number(v) is not None]
    scalars = [k for k, v in data.items() if not isinstance(v, Mapping | list)]
    if numbers:
        specs.append(
            BlockSpec(kind=Kind.STATS, title=_title(name), fields=[FieldArg(key=k) for k in numbers[:MAX_FIGURES]])
        )
    elif scalars:
        specs.append(
            BlockSpec(kind=Kind.DETAILS, title=_title(name), fields=[FieldArg(key=k) for k in scalars[:MAX_DETAILS]])
        )
    for k, v in data.items():
        if isinstance(v, Mapping) and v and all(not isinstance(x, bool) and _number(x) is not None for x in v.values()):
            specs.append(BlockSpec(kind=Kind.CHART, title=_title(k), path=k))
        elif isinstance(v, list) and v:
            specs.append(BlockSpec(kind=Kind.TABLE, title=_title(k), path=k))
    out = []
    for spec in specs[:MAX_AUTO]:
        try:
            out.append(build(spec, reply, fmt, name))
        except BlockError:
            continue
    return out


def _title(name: str) -> str:
    """`by_category` -> "By category", `history` -> "History"."""
    text = name.replace("_", " ").replace("-", " ").strip()
    return text[:1].upper() + text[1:]


def summary(block: TableBlock | ChartBlock | StatsBlock | DetailsBlock | MeterBlock | PageBlock) -> str:
    """What the planner is told it showed, so it does not write it out again."""
    match block:
        case PageBlock():
            return f"a page made for it: {block.title or 'untitled'}"
        case TableBlock():
            more = f" (the first {len(block.rows)})" if block.total > len(block.rows) else ""
            return f"a table of {block.total} rows{more}: {', '.join(c.label for c in block.columns)}"
        case ChartBlock():
            return f"a {block.chart} chart of {', '.join(s.label for s in block.series)} by {block.x.label}, {len(block.points)} points"
        case StatsBlock():
            return "stats: " + ", ".join(f"{f.label} {f.value.s}" for f in block.stats)
        case DetailsBlock():
            return f"the details of one record: {', '.join(f.label for f in block.items)}"
        case _:
            return f"a meter: {block.label} {block.value.s} of {block.max.s}"


# ---- as text ------------------------------------------------------------------------------------------------


def text_of(block: TableBlock | ChartBlock | StatsBlock | DetailsBlock | MeterBlock) -> str:
    """The block in monospace lines."""
    match block:
        case TableBlock():
            lines = _grid(
                [c.label for c in block.columns],
                [[c.s for c in r] for r in block.rows[:TEXT_ROWS]],
                [c.numeric for c in block.columns],
            )
            if block.total > TEXT_ROWS:
                lines.append(f"… {block.total - TEXT_ROWS} more")
        case ChartBlock() if block.chart in (ChartType.BAR, ChartType.SHARE, ChartType.PIE, ChartType.STACKED):
            lines = _bars(block)
        case ChartBlock():
            lines = _sparks(block)
        case StatsBlock():
            lines = _pairs([(f.label, f.value.s) for f in block.stats])
        case DetailsBlock():
            lines = _pairs([(f.label, f.value.s) for f in block.items])
        case _:
            v, m = block.value.v, block.max.v
            ratio = v / m if isinstance(v, float) and isinstance(m, float) and m else 0.0
            filled = max(0, min(10, round(ratio * 10)))
            lines = [
                f"{block.label}  {'▓' * filled}{'░' * (10 - filled)}  {block.value.s} / {block.max.s} ({round(ratio * 100)}%)"
            ]
    return cut("\n".join(lines), TEXT_MAX)


def _grid(head: list[str], rows: list[list[str]], right: list[bool]) -> list[str]:
    cells = [[cut(c, CELL_WIDTH) for c in r] for r in [head, *rows]]
    widths = [max(len(r[i]) for r in cells) for i in range(len(head))]

    def line(r: list[str]) -> str:
        return "  ".join(
            c.rjust(w) if right[i] else c.ljust(w) for i, (c, w) in enumerate(zip(r, widths, strict=True))
        ).rstrip()

    return [line(cells[0]), "  ".join("─" * w for w in widths), *(line(r) for r in cells[1:])]


def _pairs(pairs: list[tuple[str, str]]) -> list[str]:
    width = max(len(k) for k, _ in pairs)
    return [f"{k.ljust(width)}  {v}" for k, v in pairs]


def _bars(block: ChartBlock) -> list[str]:
    stacked, share = block.chart == ChartType.STACKED, block.chart in (ChartType.SHARE, ChartType.PIE)
    firsts = [p.y[0].v if isinstance(p.y[0].v, float) else 0.0 for p in block.points]
    values = [_sum(p) for p in block.points] if stacked else firsts  # a stacked bar is as long as its sum
    top = max((abs(v) for v in values), default=0.0) or 1.0
    whole = sum(values) if share else 0.0
    names = [cut(p.x.s, 14) for p in block.points]
    width = max((len(n) for n in names), default=0)
    lines = []
    for p, n, v in zip(block.points, names, values, strict=True):
        bar = "█" * max(1 if v else 0, round(abs(v) / top * BAR_WIDTH))
        rest = " · ".join(c.s for c in p.y[1:])
        if whole:  # a part's share of the whole; one that is there never reads as nothing
            pct = round(v / whole * 100)
            rest = "<1%" if v > 0 and pct == 0 else f"{pct}%"
        elif p.total is not None:
            rest = f"{rest} = {p.total.s}"  # a stacked bar's sum
        elif p.change is not None:
            rest = f"{rest} ({p.change.s})"  # a comparison: the period before, and how far it moved
        lines.append(f"{n.ljust(width)}  {bar.ljust(BAR_WIDTH)}  {p.y[0].s}{f' · {rest}' if rest else ''}")
    if len(block.series) > 1:
        lines.append(" · ".join(s.label for s in block.series))
    if block.total > len(block.points):
        if share:
            lines.append(f"(the largest {len(block.points) - 1} of {block.total}, the rest as {block.points[-1].x.s})")
        else:  # by date the latest were kept, by name the largest
            which = "latest" if block.x.format == Format.DATE else "largest"
            lines.append(f"(the {which} {len(block.points)} of {block.total})")
    return lines


SPARK = "▁▂▃▄▅▆▇█"


def _sparks(block: ChartBlock) -> list[str]:
    first, last = block.points[0].x.s, block.points[-1].x.s
    lines = [f"{first} → {last}"]
    for i, s in enumerate(block.series):
        cells = [p.y[i] for p in block.points]
        values = [c.v if isinstance(c.v, float) else None for c in cells]
        known = [v for v in values if v is not None]
        if not known:
            continue
        lo, hi = min(known), max(known)
        spark = "".join(
            " " if v is None else SPARK[0 if hi == lo else round((v - lo) / (hi - lo) * (len(SPARK) - 1))]
            for v in values
        )
        high = cells[values.index(hi)].s
        lines.append(f"{s.label}  {spark[-40:]}  last {cells[-1].s}, high {high}")
    return lines
