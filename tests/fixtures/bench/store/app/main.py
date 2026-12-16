"""store: rows in named tables, with filters and totals. Not grown and not for use: the growing benchmark's
baseline, what an agent with one generic store tool has (scripts/bench_grow_run.py)."""

from __future__ import annotations

import json
import sqlite3
from datetime import date
from pathlib import Path
from typing import Any

from mycelium_sdk import Module

SHOWN = 50  # rows one answer carries unless `limit` says otherwise


def same(a: Any, b: Any) -> bool:
    """Equal as Hansen means it: 120 is "120", Food is food."""
    try:
        return float(a) == float(b)
    except (TypeError, ValueError):
        return str(a).strip().lower() == str(b).strip().lower()


def number(v: Any) -> float | None:
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def tidy(n: float) -> float | int:
    return int(n) if n == int(n) else round(n, 2)


def a_day(value: Any, name: str) -> str | None:
    if value in (None, ""):
        return None
    try:
        return date.fromisoformat(str(value)).isoformat()
    except ValueError as e:
        raise ValueError(f"{name} must be YYYY-MM-DD, got {value!r}") from e


class Rows:
    def __init__(self, data_dir: Path) -> None:
        data_dir.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(data_dir / "store.sqlite3")
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS rows (id INTEGER PRIMARY KEY AUTOINCREMENT, tbl TEXT NOT NULL, "
            "fields TEXT NOT NULL)"
        )
        self.db.commit()

    def save(self, table: str, fields: dict[str, Any]) -> int:
        cur = self.db.execute("INSERT INTO rows (tbl, fields) VALUES (?, ?)", (table, json.dumps(fields)))
        self.db.commit()
        return int(cur.lastrowid or 0)

    def of(self, table: str) -> list[dict[str, Any]]:
        found = self.db.execute("SELECT id, fields FROM rows WHERE tbl = ? ORDER BY id", (table,)).fetchall()
        return [{"id": i, **json.loads(f)} for i, f in found]

    def get(self, row_id: int) -> tuple[str, dict[str, Any]] | None:
        found = self.db.execute("SELECT tbl, fields FROM rows WHERE id = ?", (row_id,)).fetchone()
        return (found[0], json.loads(found[1])) if found else None

    def update(self, row_id: int, fields: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        kept = self.get(row_id)
        if kept is None:
            raise ValueError(f"no row with id {row_id}")
        table, old = kept
        new = {**old, **fields}
        self.db.execute("UPDATE rows SET fields = ? WHERE id = ?", (json.dumps(new), row_id))
        self.db.commit()
        return table, new

    def delete(self, row_id: int) -> bool:
        cur = self.db.execute("DELETE FROM rows WHERE id = ?", (row_id,))
        self.db.commit()
        return cur.rowcount > 0

    def tables(self) -> list[dict[str, Any]]:
        out = []
        for (table,) in self.db.execute("SELECT DISTINCT tbl FROM rows ORDER BY tbl").fetchall():
            rows = self.of(table)
            fields = sorted({k for r in rows for k in r if k != "id"})
            out.append({"table": table, "rows": len(rows), "fields": fields})
        return out

    def query(self, data: dict[str, Any]) -> dict[str, Any]:
        table = name_of(data.get("table"))
        where = data.get("where") or {}
        if not isinstance(where, dict):
            raise ValueError("where must be an object of field: value")
        since, until = a_day(data.get("since"), "since"), a_day(data.get("until"), "until")
        rows = [r for r in self.of(table) if all(k in r and same(r[k], v) for k, v in where.items())]
        if since or until:
            rows = [
                r
                for r in rows
                if r.get("day") and (not since or str(r["day"]) >= since) and (not until or str(r["day"]) <= until)
            ]
        out: dict[str, Any] = {"table": table, "count": len(rows)}
        field = data.get("sum")
        if field:
            values = [n for r in rows if (n := number(r.get(field))) is not None]
            out["sum"] = tidy(sum(values))
            if values:
                out["largest"], out["smallest"] = tidy(max(values)), tidy(min(values))
        by = data.get("group_by")
        if by:
            groups: dict[str, dict[str, Any]] = {}
            for r in rows:
                g = groups.setdefault(str(r.get(by)), {by: r.get(by), "count": 0, "sum": 0.0})
                g["count"] += 1
                g["sum"] += (number(r.get(field)) or 0.0) if field else 0.0
            out["groups"] = [
                {**g, "sum": tidy(g["sum"])} if field else {by: g[by], "count": g["count"]} for g in groups.values()
            ]
        limit = int(number(data.get("limit")) or SHOWN)
        out["rows"] = rows[:limit]
        if len(rows) > limit:
            out["more"] = len(rows) - limit  # the count and the sum are of all of them, not only the rows shown
        return out


def name_of(value: Any) -> str:
    table = str(value or "").strip().lower()
    if not table:
        raise ValueError("table is required")
    return table


def fields_of(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict) or not value:
        raise ValueError("fields must be an object with at least one field")
    if "day" in value:
        value = {**value, "day": a_day(value["day"], "fields.day")}
    return value


def build(**kwargs) -> Module:
    mod = Module(**kwargs)
    rows = Rows(mod.data_dir)

    @mod.on_request("save_row")
    async def save_row(data):
        table = name_of(data.get("table"))
        return {"id": rows.save(table, fields_of(data.get("fields"))), "table": table}

    @mod.on_request("query_rows")
    async def query_rows(data):
        return rows.query(data)

    @mod.on_request("update_row")
    async def update_row(data):
        row_id = int(data.get("id") or 0)
        table, fields = rows.update(row_id, fields_of(data.get("fields")))
        return {"id": row_id, "table": table, "fields": fields}

    @mod.on_request("delete_row")
    async def delete_row(data):
        row_id = int(data.get("id") or 0)
        return {"id": row_id, "deleted": rows.delete(row_id)}

    @mod.on_request("tables")
    async def tables(data):
        return {"tables": rows.tables()}

    return mod


if __name__ == "__main__":
    build().run()
