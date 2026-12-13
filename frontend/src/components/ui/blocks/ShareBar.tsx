"use client";

// One whole split into its parts (at most six, the tail as Other): a tall segmented bar, widths by the amounts,
// a 2px gap of the surface between the parts, each part's share printed on it where it fits (a narrow part prints
// none), and a legend that names the parts in the bar's order with their amounts. Hovering a part, or the legend,
// gives its name, amount and share; the table view has them all.

import { parts } from "@/lib/blocks";
import type { ChartBlock } from "@/lib/schemas";

export function ShareBar({ block }: { block: ChartBlock }) {
  const all = parts(block.points);
  const drawn = all.filter((p) => p.value > 0); // a part at zero draws nothing; the legend still names it
  const said = all.map((p) => `${p.name} ${p.amount} (${p.percent})`).join(", ");
  return (
    <div className="flex flex-col gap-3 px-4 py-3">
      <div className="flex h-7 w-full gap-0.5" role="img" aria-label={`${block.title || block.series[0].label} by ${block.x.label}: ${said}`}>
        {drawn.map((p, i) => (
          <span
            key={p.name + i}
            className="@container flex h-full min-w-0 items-center rounded-[4px]"
            style={{ flex: `${p.value} 1 0`, minWidth: 3, background: p.color }}
            title={`${p.name}: ${p.amount} (${p.percent})`}
          >
            <span className={`hidden pl-2 text-[12px] font-medium tabular-nums @min-[3rem]:inline ${p.onDark ? "text-white" : "text-night"}`} aria-hidden="true">
              {p.percent}
            </span>
          </span>
        ))}
      </div>
      <ul className="m-0 flex list-none flex-wrap gap-x-5 gap-y-1.5 p-0 text-[12.5px]" aria-label="Legend">
        {all.map((p, i) => (
          <li key={p.name + i} className="flex min-w-0 items-center gap-1.5" title={`${p.name}: ${p.amount} (${p.percent})`}>
            <span className="size-2.5 shrink-0 rounded-[3px]" style={{ background: p.color }} aria-hidden="true" />
            <span className="truncate text-ink2">{p.name}</span>
            <span className="shrink-0 tabular-nums text-ink1">{p.amount}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}
