"use client";

// A chart block: bars for amounts by a name, a line or an area over time, a share or a pie (one whole split into
// its parts, as one bar or as a ring, with its own legend) or stacked bars (several numbers per name in one bar).
// A comparison (two periods side by side) is bars of two series; how far each name moved is printed by its bar. Two or more series get a legend (their
// colours are the chart palette, in a fixed order). Every chart has its table view, one click away: the same
// points as rows, for a value no label shows and for anyone the colours do not reach.

import { Table2 } from "lucide-react";
import { useState } from "react";
import { seriesColor } from "@/lib/blocks";
import type { ChartBlock } from "@/lib/schemas";
import { BarChart } from "./BarChart";
import { Frame } from "./Frame";
import { LineChart } from "./LineChart";
import { PieChart } from "./PieChart";
import { ShareBar } from "./ShareBar";
import { TableBody } from "./TableBody";

export function Chart({ block }: { block: ChartBlock }) {
  const [asTable, setAsTable] = useState(false);
  const shown = block.points.length;
  const ranked = block.chart === "bar" || block.chart === "stacked";
  const whole = block.chart === "share" || block.chart === "pie";
  const moved = block.points.some((p) => p.change); // a comparison: each name with how far it moved
  const byDate = block.x.format === "date"; // bars by date keep the latest, by name the largest
  const footer =
    block.total <= shown
      ? undefined
      : whole
        ? `The largest ${shown - 1} of ${block.total}, the rest as ${block.points[shown - 1]?.x.s ?? "Other"}`
        : ranked && !byDate
          ? `The largest ${shown} of ${block.total}`
          : `The latest ${shown} of ${block.total}`;
  // the table view has every number the chart prints: a stacked bar's sum is one of them
  const stacked = block.chart === "stacked";
  const none = { v: null, s: "—" };
  const extra = stacked ? [{ ...block.series[0], key: "total", label: "Total" }] : moved ? [{ key: "change", label: "Change", format: "percent" as const, prefix: "", suffix: "%" }] : [];
  const columns = [block.x, ...block.series, ...extra];
  const rows = block.points.map((p) => [p.x, ...p.y, ...(stacked ? [p.total ?? none] : moved ? [p.change ?? none] : [])]);
  const toggle = (
    <button
      type="button"
      aria-pressed={asTable}
      onClick={() => setAsTable(!asTable)}
      className="inline-flex h-7 shrink-0 items-center gap-1.5 rounded-row px-2 text-[12.5px] text-ink3 hover:bg-hover hover:text-ink aria-pressed:bg-sunken aria-pressed:text-ink"
    >
      <Table2 className="size-3.5" aria-hidden="true" />
      Table
    </button>
  );
  return (
    <Frame kind="chart" title={block.title} module={block.module} actions={toggle} footer={footer}>
      {block.series.length > 1 && !asTable && (
        <ul className="m-0 flex list-none flex-wrap gap-x-4 gap-y-1 px-4 pt-3 text-[12.5px] text-ink2" aria-label="Legend">
          {block.series.map((s, i) => (
            <li key={s.key + i} className="flex items-center gap-1.5">
              <span className={ranked ? "size-2.5 rounded-[3px]" : "h-0.5 w-3 rounded-full"} style={{ background: seriesColor(i, block.series.length) }} />
              {s.label}
            </li>
          ))}
        </ul>
      )}
      {asTable ? (
        <TableBody label={block.title || "Chart data"} columns={columns} rows={rows} />
      ) : block.chart === "pie" ? (
        <PieChart block={block} />
      ) : block.chart === "share" ? (
        <ShareBar block={block} />
      ) : ranked ? (
        <BarChart block={block} />
      ) : (
        <LineChart block={block} />
      )}
    </Frame>
  );
}
