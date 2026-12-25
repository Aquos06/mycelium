import { describe, expect, it } from "vitest";
import { fullRow, nearest, parts, rangesShown, nextSort, niceTicks, positions, seriesColor, sortRows, spread, tickLabel } from "@/lib/blocks";
import { blocksSchema, moduleViewsSchema, saySchema, type Cell } from "@/lib/schemas";

const n = (v: number | null): Cell => ({ v, s: v === null ? "—" : `NT$${v}` });
const t = (v: string): Cell => ({ v, s: v });

describe("the blocks' arithmetic", () => {
  it("sorts numbers by their value, text naturally, and a missing value last either way", () => {
    const rows = [[t("b"), n(85)], [t("a10"), n(1200)], [t("a9"), n(null)], [t("c"), n(350)]];
    expect(sortRows(rows, { col: 1, dir: "desc" }).map((r) => r[1].v)).toEqual([1200, 350, 85, null]);
    expect(sortRows(rows, { col: 1, dir: "asc" }).map((r) => r[1].v)).toEqual([85, 350, 1200, null]);
    expect(sortRows(rows, { col: 0, dir: "asc" }).map((r) => r[0].v)).toEqual(["a9", "a10", "b", "c"]);
    expect(sortRows(rows, null)).toBe(rows); // the data's own order
  });

  it("a header starts numbers with the largest, text from the start, and a third click clears", () => {
    expect([nextSort(null, 1, true), nextSort({ col: 1, dir: "desc" }, 1, true), nextSort({ col: 1, dir: "asc" }, 1, true)]).toEqual([
      { col: 1, dir: "desc" },
      { col: 1, dir: "asc" },
      null,
    ]);
    expect(nextSort({ col: 1, dir: "desc" }, 0, false)).toEqual({ col: 0, dir: "asc" });
  });

  it("an axis runs from zero past the top in round steps", () => {
    expect(niceTicks(900, 2100)).toEqual([0, 500, 1000, 1500, 2000, 2500]);
    expect(niceTicks(0, 3420)).toEqual([0, 1000, 2000, 3000, 4000]);
    expect(niceTicks(-120, 300)).toEqual([-200, -100, 0, 100, 200, 300]);
    expect(niceTicks(0, 0)).toEqual([0, 0.2, 0.4, 0.6, 0.8, 1]); // nothing but zero: an axis all the same
  });

  it("a tick reads in the series' units, in full under 10,000 and compact above", () => {
    const money = { prefix: "NT$", suffix: "" };
    expect([2000, 12500, 1_200_000, -500].map((v) => tickLabel(v, money))).toEqual(["NT$2,000", "NT$12.5K", "NT$1.2M", "-NT$500"]);
    expect(tickLabel(75, { prefix: "", suffix: "%" })).toBe("75%");
  });

  it("dates sit by time, anything else evenly; the pointer finds the nearest", () => {
    expect(positions([t("2026-11-01"), t("2026-11-02"), t("2026-11-05")])).toEqual([0, 0.25, 1]);
    expect(positions([t("food"), t("coffee"), t("rent")])).toEqual([0, 0.5, 1]);
    expect(positions([t("only")])).toEqual([0.5]);
    expect(nearest([0, 0.25, 1], 0.6)).toBe(1);
  });

  it("x labels go at an even step, with the first and the last", () => {
    expect(spread(3, 6)).toEqual([0, 1, 2]);
    expect(spread(7, 6)).toEqual([0, 2, 4, 6]);
    expect(spread(30, 6)).toEqual([0, 6, 12, 18, 24, 29]);
    expect(spread(26, 6)).toEqual([0, 5, 10, 15, 20, 25]);
  });

  it("a series alone is moss; two or more take the chart palette in order", () => {
    expect(seriesColor(0, 1)).toBe("var(--color-moss)");
    expect([0, 1].map((i) => seriesColor(i, 2))).toEqual(["var(--color-series-1)", "var(--color-series-2)"]);
  });
});

describe("a reply's blocks", () => {
  it("are read one by one: a kind this app does not know is left out, never the reply", () => {
    const stats = { kind: "stats", stats: [{ label: "Total", value: { v: 3420, s: "NT$3,420" } }] };
    expect(blocksSchema.parse([{ kind: "map", pins: [] }, stats, { kind: "table" }])).toEqual([{ ...stats, title: "", text: "", module: "" }]);
    const say = saySchema.parse({ id: "a1", channel: "web", thread: "web", text: "hi" });
    expect(say.blocks).toEqual([]);
  });

  it("a module page's view this app cannot read says so, and the others still show", () => {
    const page = moduleViewsSchema.parse({
      name: "spending",
      running: true,
      declared: true,
      views: [
        { id: "map", title: "Where", request: "places", block: { kind: "map", pins: [] } },
        { id: "week", title: "This week", request: "summary", block: { kind: "stats", stats: [{ label: "Total", value: { v: 1, s: "1" } }] } },
        { id: "slow", title: "Slow", request: "history", block: null, error: "spending.history did not answer (TimeoutError)" },
      ],
    });
    expect(page.views.map((v) => [v.id, v.block?.kind ?? null, v.error])).toEqual([
      ["map", null, "this app cannot show this kind of view yet"],
      ["week", "stats", null],
      ["slow", null, "spending.history did not answer (TimeoutError)"],
    ]);
  });
});

describe("a page of blocks, two to a row", () => {
  it("gives a table and stats the whole row, and pairs the rest", () => {
    expect(fullRow(["stats", "chart", "chart", "table"])).toEqual([true, false, false, true]);
    expect(fullRow(["chart", "meter", "details", "chart"])).toEqual([false, false, false, false]);
  });

  it("gives the whole row to one left without a neighbour", () => {
    expect(fullRow(["chart"])).toEqual([true]);
    expect(fullRow(["stats", "chart", "table", "chart", "meter", "chart"])).toEqual([true, true, true, false, false, true]);
    expect(fullRow([])).toEqual([]);
  });
});

describe("the range a page's views show", () => {
  it("is the one they all show, and none when each shows its own", () => {
    expect(rangesShown([{ range: null }, { range: "month" }, { range: "month" }])).toEqual({ shown: ["month"], shared: "month" });
    expect(rangesShown([{ range: "week" }, { range: "month" }])).toEqual({ shown: ["week", "month"], shared: null });
  });

  it("is nothing on a page with no view over a range", () => {
    expect(rangesShown([{ range: null }])).toEqual({ shown: [], shared: null });
    expect(rangesShown([])).toEqual({ shown: [], shared: null });
  });
});

describe("a share's parts", () => {
  const cell = (v: number) => ({ v, s: String(v) });
  const part = (name: string | null, v: number, other = false) => ({ x: { v: name, s: name ?? "—" }, y: [cell(v)], other });

  it("each has its slice of the whole and its colour by its place; Other is the neutral", () => {
    const got = parts([part("a", 50), part("b", 49.6), part("tiny", 0.4), part("none", 0), part(null, 0, true)]);
    expect(got.map((p) => p.percent)).toEqual(["50%", "50%", "<1%", "0%", "0%"]);
    expect(got.map((p) => p.color)).toEqual(["var(--color-series-1)", "var(--color-series-2)", "var(--color-series-3)", "var(--color-series-4)", "var(--color-series-other)"]);
    expect(got.map((p) => p.onDark)).toEqual([true, false, false, false, false]);
  });

  it("a part of the data with no name is still a part: only the folded tail is neutral", () => {
    const got = parts([part(null, 60), part("food", 30), part(null, 10, true)]);
    expect(got.map((p) => p.color)).toEqual(["var(--color-series-1)", "var(--color-series-2)", "var(--color-series-other)"]);
  });

  it("a whole of nothing has no shares", () => {
    expect(parts([part("a", 0)]).map((p) => [p.share, p.percent])).toEqual([[0, "0%"]]);
  });
});

describe("arcs", () => {
  it("lays a pie's parts round one ring, a gap between neighbours", async () => {
    const { arcs } = await import("@/lib/blocks");
    const ring = arcs([0.5, 0.3, 0.2, 0], 0.01);
    expect(ring.map((a) => Number(a.offset.toFixed(2)))).toEqual([0, 0.5, 0.8, 1]);
    expect(ring.map((a) => Number(a.length.toFixed(2)))).toEqual([0.49, 0.29, 0.19, 0]);
    expect(arcs([1, 0])[0]).toEqual({ length: 1, offset: 0 }); // alone: the whole ring, no gap to leave
    expect(arcs([0.999, 0.001], 0.01)[1].length).toBeGreaterThan(0); // smaller than the gap, still a sliver
  });
});
