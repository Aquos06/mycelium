"use client";

// Modules as a list: one row each, the same columns down the page, so twenty of them read as easily as three.
// Name · what it is for · what it is wired to · how alive it has been · its state. A row is one link to its page.
// Below md the columns fold away: the name, its purpose under it, and the state.

import { ChevronRight } from "lucide-react";
import Link from "next/link";
import type { ReactNode } from "react";
import type { CoreService } from "@/lib/core";
import { ROUTES } from "@/lib/nav";
import type { ModuleHealth, ModuleRow, StatusKind } from "@/lib/schemas";
import { statusOf } from "@/lib/status";
import { cn } from "@/lib/utils";
import { Chip, Pill, Spark, StatusDot } from "@/components/ui/Primitives";

const COLS = "md:grid-cols-[minmax(150px,1.1fr)_minmax(0,2.4fr)_128px_116px_16px] lg:grid-cols-[minmax(150px,1.1fr)_minmax(0,2fr)_minmax(0,1.5fr)_128px_116px_16px]";
const WIRES = 2; // chips a row has room for; the rest is a count

/** The list's frame and its column heads. */
export function Rows({ activity, children }: { activity: string; children: ReactNode }) {
  return (
    <div className="overflow-hidden rounded-card border border-line bg-surface shadow-card">
      <div className={cn("hidden h-8 items-center gap-4 border-b border-line bg-paper px-4 text-[11px] font-medium tracking-[0.04em] text-ink3 uppercase md:grid", COLS)} aria-hidden="true">
        <span>Name</span>
        <span>Purpose</span>
        <span className="hidden lg:block">Wiring</span>
        <span>{activity}</span>
        <span>State</span>
        <span />
      </div>
      {children}
    </div>
  );
}

function Row({
  name,
  sub,
  purpose,
  kind,
  pill,
  wires,
  activity,
  seed = false,
}: {
  name: string;
  sub: string;
  purpose: string;
  kind: StatusKind;
  pill: ReactNode;
  wires: { key: string; subject: string; text?: string }[];
  activity: ReactNode;
  seed?: boolean;
}) {
  return (
    <Link
      href={ROUTES.module(name)}
      data-module={name}
      className={cn(
        "group grid min-h-11 grid-cols-[minmax(0,1fr)_auto] items-center gap-x-4 gap-y-0.5 border-b border-line px-4 py-2 text-ink no-underline last:border-b-0 hover:bg-sidebar active:bg-sunken md:py-0",
        COLS,
        seed && "bg-paper",
      )}
    >
      <span className="flex min-w-0 items-center gap-2.5">
        <StatusDot kind={kind} />
        <span className={cn("truncate font-mono text-[13px] font-medium", seed && "text-ink2")}>{name}</span>
        <span className="shrink-0 text-[12px] text-ink3">{sub}</span>
      </span>
      <span className="order-3 col-span-2 truncate text-[13px] text-ink2 md:order-none md:col-span-1" title={purpose}>
        {purpose}
      </span>
      <span className="hidden min-w-0 items-center gap-[5px] overflow-hidden lg:flex">
        {wires.slice(0, WIRES).map((w) => (
          <Chip key={w.key} subject={w.subject} text={w.text} className="!block min-w-0 shrink truncate first:shrink-0" />
        ))}
        {wires.length > WIRES && <span className="shrink-0 text-[11.5px] text-ink3">+{wires.length - WIRES}</span>}
      </span>
      <span className="hidden min-w-0 items-center gap-2.5 md:flex">{activity}</span>
      <span className="justify-self-end md:justify-self-start">{pill}</span>
      <ChevronRight className="hidden size-3.5 text-ink4 transition-[translate,color] duration-150 group-hover:translate-x-0.5 group-hover:text-ink2 md:block" aria-hidden="true" />
    </Link>
  );
}

/** One grown module: its events on this page as a figure and seven days of them. */
export function GrownRow({ m, count, spark, health }: { m: ModuleRow; count: number; spark: number[]; health?: ModuleHealth }) {
  const kind = statusOf(m);
  const unhealthy = kind === "running" && health && !health.ok;
  const man = m.manifest;
  return (
    <Row
      name={m.name}
      sub={`v${m.version}`}
      purpose={man.purpose}
      kind={unhealthy ? "failed" : kind}
      seed={kind === "seed"}
      pill={unhealthy ? <Pill kind="failed" label="Unhealthy" /> : <Pill kind={kind} />}
      wires={[
        ...man.subscribes.map((w) => ({ key: `s-${w}`, subject: w })),
        ...man.emits.map((w) => ({ key: `e-${w}`, subject: `mod.${m.name}.${w}` })),
        ...man.requests.map((w) => ({ key: `r-${w}`, subject: "rpc", text: `rpc · ${w}` })),
      ]}
      activity={
        <>
          <Spark values={spark} small />
          <span className="text-[12.5px] text-ink2 tabular-nums" title={count === 1 ? "event seen" : "events seen"}>
            {count}
          </span>
        </>
      }
    />
  );
}

/** One core service: a probe for its state, and the one figure it has. */
export function CoreRow({ c, status, metric, metricLabel }: { c: CoreService; status: { kind: StatusKind; label: string }; metric: string; metricLabel: string }) {
  return (
    <Row
      name={c.name}
      sub={c.optional ? "optional" : "core"}
      purpose={c.purpose}
      kind={status.kind}
      pill={<Pill kind={status.kind} label={status.label} />}
      wires={[
        ...c.listens.map((w) => ({ key: `l-${w}`, subject: w.startsWith("rpc") ? "rpc" : w, text: w })),
        ...c.emits.map((w) => ({ key: `e-${w}`, subject: w })),
      ]}
      activity={
        <span className="truncate text-[12.5px] text-ink2" title={`${metric} ${metricLabel}`}>
          <span className="font-medium text-ink tabular-nums">{metric}</span> <span className="text-ink3">{metricLabel}</span>
        </span>
      }
    />
  );
}
