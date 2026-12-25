// The arithmetic of the blocks Main shows under a reply (components/ui/blocks): sorting a table, the ticks of an
// axis and what they read, where a point goes. Pure, so each piece is tested on its own. The values themselves
// are never formatted here: Main sent each one as it reads (`Cell.s`); only an axis tick, which no value is,
// is written by the app.

import type { BlockColumn, Cell } from "@/lib/schemas";

export type Sort = { col: number; dir: "asc" | "desc" } | null;

export const isNumeric = (c: BlockColumn) => c.format === "number" || c.format === "money" || c.format === "percent";

/** A cell's value as a number, or null (text, a missing value). */
export const num = (c: Cell | undefined): number | null => (typeof c?.v === "number" && Number.isFinite(c.v) ? c.v : null);

function compare(a: Cell | undefined, b: Cell | undefined): number {
  const [x, y] = [a?.v ?? null, b?.v ?? null];
  if (x === null || y === null) return x === y ? 0 : x === null ? 1 : -1; // a missing value sorts last either way
  if (typeof x === "number" && typeof y === "number") return x - y;
  return String(x).localeCompare(String(y), undefined, { numeric: true, sensitivity: "base" });
}

/** The rows in `sort`'s order (the data's own when null); a row with no value there goes last, either way. */
export function sortRows(rows: Cell[][], sort: Sort): Cell[][] {
  if (!sort) return rows;
  const sign = sort.dir === "asc" ? 1 : -1;
  return rows
    .map((r, i) => ({ r, i }))
    .sort((a, b) => {
      const [x, y] = [a.r[sort.col], b.r[sort.col]];
      const missing = (x?.v ?? null) === null || (y?.v ?? null) === null;
      return (missing ? compare(x, y) : sign * compare(x, y)) || a.i - b.i;
    })
    .map(({ r }) => r);
}

/** A header's next sort: numbers start with the largest, text and dates from the start; a third click clears. */
export function nextSort(sort: Sort, col: number, numeric: boolean): Sort {
  const first = numeric ? "desc" : "asc";
  if (!sort || sort.col !== col) return { col, dir: first };
  return sort.dir === first ? { col, dir: first === "asc" ? "desc" : "asc" } : null;
}

/** Round axis ticks from 0 (or below, for negatives) past the data's top: 1, 2 or 5 times a power of ten. */
export function niceTicks(lo: number, hi: number, count = 5): number[] {
  const min = Math.min(0, lo);
  const max = hi > min ? hi : min + 1;
  const raw = (max - min) / count;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= raw) ?? raw;
  const start = Math.floor(min / step) * step;
  const ticks: number[] = [];
  for (let t = start; t < max + step * 0.999; t += step) ticks.push(Number(t.toPrecision(12)));
  return ticks;
}

/** An axis tick, in the series' own units: in full under 10,000, compact above (12.5K, 1.2M). */
export function tickLabel(n: number, c: Pick<BlockColumn, "prefix" | "suffix">): string {
  const abs = Math.abs(n);
  const body = abs >= 1e6 ? `${trim(abs / 1e6)}M` : abs >= 1e4 ? `${trim(abs / 1e3)}K` : abs.toLocaleString("en-US", { maximumFractionDigits: 2 });
  return `${n < 0 ? "-" : ""}${c.prefix}${body}${c.suffix}`;
}

const trim = (n: number) => String(Number(n.toFixed(1)));

/** Where each point sits along the x axis, 0..1: by time when every x is a date, else evenly in order. */
export function positions(xs: Cell[]): number[] {
  if (xs.length < 2) return xs.map(() => 0.5);
  const times = xs.map((c) => (typeof c.v === "string" ? Date.parse(c.v) : NaN));
  if (times.every(Number.isFinite)) {
    const [a, b] = [Math.min(...times), Math.max(...times)];
    if (b > a) return times.map((t) => (t - a) / (b - a));
  }
  return xs.map((_, i) => i / (xs.length - 1));
}

/** Of `positions`, the one nearest `at` (0..1). */
export function nearest(pos: number[], at: number): number {
  let best = 0;
  pos.forEach((p, i) => {
    if (Math.abs(p - at) < Math.abs(pos[best] - at)) best = i;
  });
  return best;
}

/** At most `n` of `count` indexes, one every few at an even step, the first and the last always in: the x labels
 *  a line has room for. The last replaces its neighbour when the two would crowd. */
export function spread(count: number, n: number): number[] {
  if (count <= n) return Array.from({ length: count }, (_, i) => i);
  const step = Math.ceil((count - 1) / Math.max(1, n - 1));
  const out: number[] = [];
  for (let i = 0; i < count; i += step) out.push(i);
  if (out[out.length - 1] !== count - 1) {
    if (count - 1 - out[out.length - 1] < step / 2) out.pop();
    out.push(count - 1);
  }
  return out;
}

/** A series' colour: moss when it is alone (the title names it), else the chart palette in its fixed order. */
export function seriesColor(i: number, count: number): string {
  return count === 1 ? "var(--color-moss)" : `var(--color-series-${i + 1})`;
}

/** On a page wide enough for two columns, which blocks take the whole row: a table and stats always (they want
 *  the width), and a chart, details or a meter left without a neighbour to share its row with. */
export function fullRow(kinds: string[]): boolean[] {
  const wide = (k: string) => k === "table" || k === "stats" || k === "page";
  const out = kinds.map(wide);
  let run: number[] = [];
  const close = () => {
    if (run.length % 2 === 1) out[run[run.length - 1]] = true;
    run = [];
  };
  kinds.forEach((k, i) => (wide(k) ? close() : run.push(i)));
  close();
  return out;
}

/** The ranges the views on a page show (those over a range), each once; and the one they all show, or null when
 *  each shows its own or none is over a range. */
export function rangesShown<R extends string>(views: { range: R | null }[]): { shown: R[]; shared: R | null } {
  const shown = [...new Set(views.flatMap((v) => (v.range ? [v.range] : [])))];
  return { shown, shared: shown.length === 1 ? shown[0] : null };
}

export interface Part {
  name: string;
  amount: string; // as the module's value reads
  value: number;
  share: number; // 0..1 of the whole
  percent: string; // "46%"; "<1%" for a part that is there but rounds to nothing
  color: string;
  onDark: boolean; // its fill takes white text; the others near-black
}

const PART_TEXT_WHITE = [true, false, false, false, false, true]; // by slot: blue and violet carry white
// written out, not built from the index: the stylesheet keeps only the theme colours it finds named in the source
const PART_COLORS = [
  "var(--color-series-1)",
  "var(--color-series-2)",
  "var(--color-series-3)",
  "var(--color-series-4)",
  "var(--color-series-5)",
  "var(--color-series-6)",
];

/** A share's parts as they are drawn: each with its slice of the whole, its colour by its place (the data's order,
 *  largest first), and the neutral for the folded tail (`other`). */
export function parts(points: { x: Cell; y: Cell[]; other?: boolean }[]): Part[] {
  const values = points.map((p) => Math.max(0, num(p.y[0]) ?? 0));
  const whole = values.reduce((a, b) => a + b, 0);
  return points.map((p, i) => {
    const share = whole > 0 ? values[i] / whole : 0;
    const rounded = Math.round(share * 100);
    const other = p.other === true; // said by the block, not guessed from a name: a part may have none
    return {
      name: p.x.s,
      amount: p.y[0]?.s ?? "—",
      value: values[i],
      share,
      percent: values[i] > 0 && rounded === 0 ? "<1%" : `${rounded}%`,
      color: other ? "var(--color-series-other)" : PART_COLORS[i % 6],
      onDark: !other && PART_TEXT_WHITE[i % 6],
    };
  });
}

export interface Arc {
  length: number; // of the ring's whole (0..1), the gap already taken off
  offset: number; // where it starts, 0..1 from the top, clockwise
}

/** A pie's parts as arcs of one ring, in order from the top: each as long as its share, less `gap` (a share of the
 *  ring) so two neighbours never touch. A part at zero draws nothing; a part smaller than the gap keeps a sliver;
 *  a part alone takes the whole ring, with no gap to leave. */
export function arcs(shares: number[], gap = 0.006): Arc[] {
  const drawn = shares.filter((s) => s > 0).length;
  let at = 0;
  return shares.map((share) => {
    const arc = { length: share <= 0 ? 0 : drawn === 1 ? 1 : Math.max(share - gap, Math.min(share, 0.002)), offset: at };
    at += Math.max(0, share);
    return arc;
  });
}
