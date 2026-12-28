"""Strava by its ordinary API (v3), reading only: who you are, your totals, your activities, one activity.

What comes back is cut down to what a person would ask about: an activity as Strava sends it carries a map, every
segment and every photo, which is far more than a reply can carry.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

API = "https://www.strava.com/api/v3"
PER_PAGE_MAX = 100
TIMEOUT_S = 20.0

SUMMARY = (
    "id name sport_type start_date_local timezone distance moving_time elapsed_time total_elevation_gain "
    "average_speed max_speed average_heartrate max_heartrate average_watts weighted_average_watts kilojoules "
    "average_cadence suffer_score pr_count achievement_count kudos_count trainer commute workout_type"
).split()
DETAIL = (
    *SUMMARY,
    "description",
    "calories",
    "device_name",
    "perceived_exertion",
    "average_temp",
    "elev_high",
    "elev_low",
)
LAP = "name distance moving_time elapsed_time total_elevation_gain average_speed average_heartrate max_heartrate lap_index".split()
SPLIT = "split distance moving_time elevation_difference average_speed average_heartrate pace_zone".split()
EFFORT = "name distance moving_time elapsed_time pr_rank".split()
ATHLETE = "id firstname lastname city country sex weight ftp measurement_preference created_at premium summit".split()
TOTALS = "count distance moving_time elapsed_time elevation_gain".split()


def _keep(d: Any, keys: Any) -> dict[str, Any]:
    return {k: d[k] for k in keys if isinstance(d, dict) and d.get(k) is not None}


def _epoch(day: str, what: str, zone: ZoneInfo, *, through: bool = False) -> int:
    """A day (2026-12-01) or a moment (2026-12-01T06:30:00) as the seconds Strava wants. A day is Hansen's day, in
    his zone, from its first second; `through`: to its last, since a span that names a day means all of it."""
    from mcp.server.mcpserver.exceptions import ToolError

    text = day.strip()
    try:
        at = datetime.fromisoformat(text)
    except ValueError:
        raise ToolError(f"{what} is a date like 2026-12-01, got {day!r}") from None
    at = at if at.tzinfo else at.replace(tzinfo=zone)
    if through and len(text) <= 10:  # a day alone, no time of day
        at += timedelta(days=1)
    return int(at.timestamp())


def server(token: Callable[[], Awaitable[str]], tz: str = "UTC") -> Any:
    """The MCP server. `token` gives an access token that is good now (the OAuth store refreshes it); `tz` is
    Hansen's zone, in which a day he names starts and ends."""
    import httpx2
    from mcp.server.mcpserver import MCPServer
    from mcp.server.mcpserver.exceptions import ToolError
    from mcp.types import ToolAnnotations

    zone = ZoneInfo(tz)
    reads = ToolAnnotations(read_only_hint=True)
    mcp = MCPServer("strava")

    async def get(path: str, **params: Any) -> Any:
        headers = {"Authorization": f"Bearer {await token()}", "Accept": "application/json"}
        async with httpx2.AsyncClient(timeout=TIMEOUT_S, headers=headers) as client:
            r = await client.get(f"{API}{path}", params={k: v for k, v in params.items() if v is not None})
        # ToolError: said to whoever asked, in these words. Anything else is a crash, and its text stays here
        if r.status_code in (401, 403):
            raise ToolError(f"Strava refused the sign-in ({r.status_code}): sign in again in Settings > Connectors")
        if r.status_code == 429:
            raise ToolError("Strava says too many requests for now (its limit is per 15 minutes and per day)")
        if r.status_code == 404:
            raise ToolError("Strava has nothing by that id, or it is not yours to see")
        if r.status_code != 200:
            raise ToolError(f"Strava answered {r.status_code}")
        return r.json()

    @mcp.tool(annotations=reads)
    async def get_athlete() -> dict[str, Any]:
        """Who is signed in at Strava: name, city, weight, FTP, and whether distances are in feet or metres."""
        return _keep(await get("/athlete"), ATHLETE)

    @mcp.tool(annotations=reads)
    async def get_stats() -> dict[str, Any]:
        """Totals for rides, runs and swims: the last 4 weeks, this year and all time (distances in metres, times
        in seconds), and the longest ride and biggest climb."""
        me = await get("/athlete")
        stats = await get(f"/athletes/{me['id']}/stats")
        out: dict[str, Any] = _keep(stats, ("biggest_ride_distance", "biggest_climb_elevation_gain"))
        for k, v in stats.items():
            if k.endswith("_totals"):
                out[k] = _keep(v, TOTALS)
        return out

    @mcp.tool(annotations=reads)
    async def list_activities(
        after: str = "", before: str = "", page: int = 1, per_page: int = 30
    ) -> list[dict[str, Any]]:
        """Your activities, newest first, each with its id, name, sport, start, distance (metres), times (seconds),
        climb, speed (m/s), heart rate and effort. `after` and `before` are dates like 2026-12-01 and narrow it to
        a span, both days included (with `after`, Strava gives the oldest first). `per_page` is at most 100; ask `page` 2 for more."""
        got = await get(
            "/athlete/activities",
            after=_epoch(after, "after", zone) if after.strip() else None,
            before=_epoch(before, "before", zone, through=True) if before.strip() else None,
            page=max(1, page),
            per_page=max(1, min(per_page, PER_PAGE_MAX)),
        )
        return [_keep(a, SUMMARY) for a in got]

    @mcp.tool(annotations=reads)
    async def get_activity(id: int) -> dict[str, Any]:
        """One activity by the id `list_activities` gave: its description, calories, laps, per-kilometre splits,
        best efforts and gear, besides what the list shows."""
        a = await get(f"/activities/{id}", include_all_efforts="false")
        out = _keep(a, DETAIL)
        out["laps"] = [_keep(x, LAP) for x in a.get("laps") or []]
        out["splits_metric"] = [_keep(x, SPLIT) for x in a.get("splits_metric") or []]
        out["best_efforts"] = [_keep(x, EFFORT) for x in a.get("best_efforts") or []]
        if isinstance(a.get("gear"), dict):
            out["gear"] = _keep(a["gear"], ("name", "distance"))
        return {k: v for k, v in out.items() if v not in ([], None)}

    return mcp
