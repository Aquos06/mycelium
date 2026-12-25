"use client";

// One whole split into its parts, as a ring: the same parts a share draws as one bar (at most six, the tail as
// Other), each an arc as long as its share, a hair of the surface between neighbours. The largest part's share
// reads in the middle until another is pointed at; the legend beside it names every part with its amount and its
// share, so no value hides behind a hover. Beside the ring where there is room, under it where there is not.

import { useState } from "react";
import { arcs, parts } from "@/lib/blocks";
import type { ChartBlock } from "@/lib/schemas";
import { cn } from "@/lib/utils";

const R = 42; // the ring's radius in a 100-wide box; its stroke is the ring's thickness
const STROKE = 14;
const ROUND = 2 * Math.PI * R;

export function PieChart({ block }: { block: ChartBlock }) {
  const all = parts(block.points);
  const ring = arcs(all.map((p) => p.share));
  const [pointed, setPointed] = useState<number | null>(null);
  const lead = all.reduce((best, p, i) => (p.value > all[best].value ? i : best), 0);
  const centre = all[pointed ?? lead];
  const said = all.map((p) => `${p.name} ${p.amount} (${p.percent})`).join(", ");
  return (
    <div className="flex flex-col items-center gap-4 px-4 py-4 @md:flex-row @md:gap-6">
      <div className="relative size-36 shrink-0">
        <svg viewBox="0 0 100 100" className="size-full -rotate-90" role="img" aria-label={`${block.title || block.series[0].label} by ${block.x.label}: ${said}`}>
          {all.map((p, i) =>
            ring[i].length > 0 ? (
              <circle
                key={p.name + i}
                cx="50"
                cy="50"
                r={R}
                fill="none"
                strokeWidth={STROKE}
                strokeDasharray={`${ring[i].length * ROUND} ${ROUND}`}
                strokeDashoffset={-ring[i].offset * ROUND}
                className="transition-opacity duration-150"
                style={{ stroke: p.color, opacity: pointed === null || pointed === i ? 1 : 0.35 }}
                onPointerEnter={() => setPointed(i)}
                onPointerLeave={() => setPointed(null)}
              >
                <title>{`${p.name}: ${p.amount} (${p.percent})`}</title>
              </circle>
            ) : null,
          )}
        </svg>
        {centre && (
          <div className="pointer-events-none absolute inset-0 flex flex-col items-center justify-center px-7 text-center" aria-hidden="true">
            <span className="text-[19px] leading-none font-semibold tracking-[-0.02em] tabular-nums text-ink">{centre.percent}</span>
            <span className="mt-1 max-w-full truncate text-[11.5px] text-ink3">{centre.name}</span>
          </div>
        )}
      </div>
      <ul className="m-0 flex w-full max-w-[22rem] min-w-0 list-none flex-col gap-1 p-0 text-[12.5px]" aria-label="Legend">
        {all.map((p, i) => (
          <li
            key={p.name + i}
            className={cn("flex min-w-0 items-center gap-2 rounded-row px-1.5 py-0.5", pointed === i && "bg-hover")}
            onPointerEnter={() => setPointed(i)}
            onPointerLeave={() => setPointed(null)}
          >
            <span className="size-2.5 shrink-0 rounded-[3px]" style={{ background: p.color }} aria-hidden="true" />
            <span className="min-w-0 flex-1 truncate text-ink2">{p.name}</span>
            <span className="shrink-0 tabular-nums text-ink1">{p.amount}</span>
            <span className="w-9 shrink-0 text-right tabular-nums text-ink3">{p.percent}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}
