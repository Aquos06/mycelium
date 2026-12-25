"use client";

// Amounts by a name (largest first, as Main ranked them) or by a day, as horizontal bars from one baseline: thin
// (never past 24px), square at the baseline and rounded at the data end, the value at the tip in text ink. Every
// value is printed, so no tooltip hides one. Two to four series stack their bars per row, in the legend's order.
// A comparison's row (this period over the one before) says how far it moved, after the first bar's value.
// `stacked`: the series of a row sit end to end in one bar instead, a 2px gap of the surface between them, the
// row's sum at the tip; a segment says its own value on hover, and the table view has them all.

import type { CSSProperties } from "react";
import { num, seriesColor } from "@/lib/blocks";
import type { ChartBlock } from "@/lib/schemas";

const LABEL_ROOM = "6.5rem"; // what the value at a bar's tip needs beside the longest bar

export function BarChart({ block }: { block: ChartBlock }) {
  if (block.chart === "stacked") return <StackedBars block={block} />;
  return <Bars block={block} />;
}

function StackedBars({ block }: { block: ChartBlock }) {
  const sums = block.points.map((p) => p.y.reduce((a, c) => a + Math.max(0, num(c) ?? 0), 0));
  const top = Math.max(0, ...sums) || 1;
  const longest = Math.max(4, ...block.points.map((p) => p.x.s.length));
  const style = { "--label": `${Math.min(20, longest) + 1}ch` } as CSSProperties;
  return (
    <ul className="m-0 flex list-none flex-col gap-2.5 px-4 py-3" style={style} aria-label={block.title || `${block.series.map((s) => s.label).join(", ")} by ${block.x.label}`}>
      {block.points.map((p, pi) => {
        const drawn = block.series.map((s, si) => ({ s, si, v: Math.max(0, num(p.y[si]) ?? 0) })).filter((d) => d.v > 0);
        return (
          <li key={pi} className="grid grid-cols-[min(var(--label),40%)_1fr] items-center gap-3 text-[13px]">
            <span className="truncate text-ink2" title={p.x.s}>
              {p.x.s}
            </span>
            <span className="flex min-w-0 items-center gap-2">
              {/* never narrower than its segments and the gaps between them need: a short bar must not spill over its sum */}
              <span
                className="flex h-3.5 shrink-0 gap-0.5"
                style={{ width: sums[pi] ? `max(${drawn.length * 2 + Math.max(0, drawn.length - 1) * 2}px, calc(${sums[pi] / top} * (100% - ${LABEL_ROOM})))` : 0 }}
              >
                {drawn.map((d, i) => (
                  <span
                    key={d.s.key + d.si}
                    className={i === drawn.length - 1 ? "rounded-r-[4px]" : undefined}
                    style={{ flex: `${d.v} 1 0`, minWidth: 2, background: seriesColor(d.si, block.series.length) }}
                    title={`${d.s.label}: ${p.y[d.si]?.s ?? "—"}`}
                    aria-hidden="true"
                  />
                ))}
              </span>
              <span className="shrink-0 text-[12.5px] whitespace-nowrap tabular-nums text-ink1">
                <span className="sr-only">{block.series.map((s, si) => `${s.label}: ${p.y[si]?.s ?? "—"}`).join(", ")}; in all </span>
                {p.total?.s ?? "—"}
              </span>
            </span>
          </li>
        );
      })}
    </ul>
  );
}

function Bars({ block }: { block: ChartBlock }) {
  const top = Math.max(0, ...block.points.flatMap((p) => p.y.map((c) => num(c) ?? 0))) || 1;
  const many = block.series.length > 1;
  const room = block.points.some((p) => p.change) ? "10rem" : LABEL_ROOM; // a comparison prints how far it moved too
  // one label column for every row, as wide as the longest name (up to 40%), so the bars share their baseline
  const longest = Math.max(4, ...block.points.map((p) => p.x.s.length));
  const style = { "--label": `${Math.min(20, longest) + 1}ch` } as CSSProperties;
  return (
    <ul
      className="m-0 flex list-none flex-col gap-2.5 px-4 py-3"
      style={style}
      aria-label={block.title || `${block.series.map((s) => s.label).join(", ")} by ${block.x.label}`}
    >
      {block.points.map((p, pi) => (
        <li key={pi} className="grid grid-cols-[min(var(--label),40%)_1fr] items-center gap-3 text-[13px]">
          <span className="truncate text-ink2" title={p.x.s}>
            {p.x.s}
          </span>
          <span className="flex min-w-0 flex-col gap-0.5">
            {block.series.map((s, si) => {
              const v = Math.max(0, num(p.y[si]) ?? 0);
              return (
                <span key={s.key + si} className="flex min-w-0 items-center gap-2">
                  <span
                    className="shrink-0 rounded-r-[4px]"
                    style={{
                      width: v ? `max(2px, calc(${v / top} * (100% - ${room})))` : 0,
                      height: many ? 8 : 14,
                      background: seriesColor(si, block.series.length),
                    }}
                    aria-hidden="true"
                  />
                  <span className="shrink-0 text-[12.5px] whitespace-nowrap tabular-nums text-ink1">
                    {many && <span className="sr-only">{s.label}: </span>}
                    {p.y[si]?.s ?? "—"}
                  </span>
                  {si === 0 && p.change && (
                    <span className="shrink-0 text-[12px] whitespace-nowrap tabular-nums text-ink3" data-kind="change">
                      <span className="sr-only">, changed by </span>
                      {p.change.s}
                    </span>
                  )}
                </span>
              );
            })}
          </span>
        </li>
      ))}
    </ul>
  );
}
