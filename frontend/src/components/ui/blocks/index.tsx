"use client";

// What Main shows under a reply (out.say / out.ask `blocks`): a module's data as a table, a chart, stats, details
// or a meter, each in its own card, in the order Main sent them. Values arrive formatted (lib/schemas: Cell), so
// nothing here decides how a number reads; it only lays the numbers out. On a module's page (`grid`) they sit two
// to a row where there is room.

import { fullRow } from "@/lib/blocks";
import type { Block } from "@/lib/schemas";
import { cn } from "@/lib/utils";
import { Chart } from "./Chart";
import { Details, Meter, Stats } from "./Figures";
import { Frame } from "./Frame";
import { PageCard } from "./PageCard";
import { TableBody } from "./TableBody";

export function Blocks({ blocks, className, grid = false }: { blocks: Block[] | undefined; className?: string; grid?: boolean }) {
  if (!blocks?.length) return null;
  if (!grid)
    return (
      <div className={cn("flex min-w-0 flex-col gap-3", className)}>
        {blocks.map((b, i) => (
          <OneBlock key={i} block={b} />
        ))}
      </div>
    );
  // a page of them: two columns where there is room (a module's page; not its narrow panel), by the room, not the window
  const full = fullRow(blocks.map((b) => b.kind));
  return (
    <div className={cn("@container min-w-0", className)}>
      <div className="grid grid-cols-1 items-start gap-3 @2xl:grid-cols-2">
        {blocks.map((b, i) => (
          <div key={i} className={cn("min-w-0", full[i] && "@2xl:col-span-2")}>
            <OneBlock block={b} />
          </div>
        ))}
      </div>
    </div>
  );
}

function OneBlock({ block }: { block: Block }) {
  switch (block.kind) {
    case "table": {
      const footer = block.total > block.rows.length ? `The first ${block.rows.length} of ${block.total}` : undefined;
      return (
        <Frame kind="table" title={block.title} module={block.module} footer={footer}>
          <TableBody label={block.title || "Table"} columns={block.columns} rows={block.rows} />
        </Frame>
      );
    }
    case "chart":
      return <Chart block={block} />;
    case "stats":
      return <Stats block={block} />;
    case "details":
      return <Details block={block} />;
    case "meter":
      return <Meter block={block} />;
    case "page":
      return <PageCard block={block} />;
  }
}
