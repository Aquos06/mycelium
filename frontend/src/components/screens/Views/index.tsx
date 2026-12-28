"use client";

// Views: the ways of seeing a module's data that were asked for in chat and kept with a tap. One row each, like
// Modules: its name, whose data it is, what it draws, over which period, and whether it can be shown now. A row
// opens in place to the view itself, drawn from what its module answers now, with how to ask for it again and a
// held button to take it away (its module keeps its data: only this way of seeing it goes).

import { AppWindow, ChartColumn, ChartLine, ChartPie, ChevronDown, Gauge, GitCompareArrows, List, RefreshCw, Sigma, Table2, type LucideIcon } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { Blocks } from "@/components/ui/blocks";
import { Button } from "@/components/ui/Button";
import { HoldConfirm } from "@/components/ui/HoldConfirm";
import { Empty, ErrorLine, Mono, Pill, Seg } from "@/components/ui/Primitives";
import { Page, PageInner, Right, Title, Topbar } from "@/components/ui/Topbar";
import { dayOf } from "@/lib/format";
import { useNow } from "@/lib/hooks";
import { ROUTES } from "@/lib/nav";
import { keptError, useDeleteKeptView, useKeptViewOver, useKeptViews, useRefreshKeptViews } from "@/lib/queries";
import type { KeptView, ViewRange } from "@/lib/schemas";
import { cn } from "@/lib/utils";

const COLS = "md:grid-cols-[minmax(160px,1.4fr)_minmax(110px,1fr)_minmax(120px,1fr)_minmax(196px,1fr)_104px_16px]";

const LOOKS: Record<string, { label: string; icon: LucideIcon }> = {
  pie: { label: "Pie", icon: ChartPie },
  share: { label: "Split bar", icon: ChartPie },
  bar: { label: "Bars", icon: ChartColumn },
  stacked: { label: "Stacked bars", icon: ChartColumn },
  line: { label: "Line", icon: ChartLine },
  area: { label: "Area", icon: ChartLine },
  table: { label: "Table", icon: Table2 },
  stats: { label: "Stats", icon: Sigma },
  details: { label: "Details", icon: List },
  meter: { label: "Meter", icon: Gauge },
  page: { label: "Page, written for it", icon: AppWindow },
};

const PERIOD: Record<string, [string, string]> = {
  week: ["This week", "vs last week"],
  month: ["This month", "vs last month"],
  year: ["This year", "vs last year"],
  all: ["All time", ""],
};

const RANGES: { id: ViewRange; label: string }[] = [
  { id: "week", label: "Week" },
  { id: "month", label: "Month" },
  { id: "year", label: "Year" },
  { id: "all", label: "All" },
];

const key = (v: KeptView) => `${v.module}.${v.id}`;

export function Views() {
  const q = useKeptViews();
  const refresh = useRefreshKeptViews();
  const [open, setOpen] = useState<string | null>(null);
  const views = q.data?.views ?? [];
  return (
    <>
      <Topbar>
        <Title>Views</Title>
        <Right>
          <Button size="sm" onClick={() => void refresh()} title="Draw them again from what the modules answer now">
            <RefreshCw className={cn("size-[13px]", q.isFetching && "animate-spin-fast")} /> Refresh
          </Button>
        </Right>
      </Topbar>
      <Page>
        <PageInner className="max-w-[1120px]">
          <section className="flex flex-col gap-3" aria-label="Kept views">
            <div className="flex items-baseline gap-2 px-1">
              <h2 className="m-0 text-[15px] font-semibold tracking-[-0.01em]">Kept</h2>
              {!q.isPending && !q.isError && <span className="text-[12.5px] text-ink3 tabular-nums">{views.length}</span>}
              <span className="text-[12.5px] text-ink3">{q.isPending ? "asking Main…" : "asked for in chat, drawn from what each module answers now"}</span>
            </div>
            {q.isError ? (
              <ErrorLine>{keptError(q.error)}</ErrorLine>
            ) : !q.isPending && views.length === 0 ? (
              <Empty>
                Nothing kept yet. Ask in <Link href={ROUTES.chat()}>chat</Link> for a view of a module&apos;s data, such as <Mono>save a pie of my spending by category</Mono> or{" "}
                <Mono>compare this month with last month</Mono>, and choose Save it on the card.
              </Empty>
            ) : (
              views.length > 0 && (
                <div className="overflow-hidden rounded-card border border-line bg-surface shadow-card">
                  <div className={cn("hidden h-8 items-center gap-4 border-b border-line bg-paper px-4 text-[11px] font-medium tracking-[0.04em] text-ink3 uppercase md:grid", COLS)} aria-hidden="true">
                    <span>Name</span>
                    <span>Module</span>
                    <span>Shows</span>
                    <span>Period</span>
                    <span>State</span>
                    <span />
                  </div>
                  {views.map((v) => (
                    <Row key={key(v)} v={v} open={open === key(v)} onToggle={() => setOpen(open === key(v) ? null : key(v))} />
                  ))}
                </div>
              )
            )}
          </section>
        </PageInner>
      </Page>
    </>
  );
}

function Row({ v: kept, open, onToggle }: { v: KeptView; open: boolean; onToggle: () => void }) {
  const now = useNow();
  const del = useDeleteKeptView();
  // a view over a range can be looked at over another, here only: what is kept stays as it was kept
  const [chosen, setChosen] = useState<ViewRange | null>(null);
  const picked = chosen !== null && chosen !== kept.range ? chosen : null;
  const over = useKeptViewOver(kept.module, kept.id, open ? picked : null);
  const v = picked && over.data ? over.data : kept;
  const look = LOOKS[v.look] ?? { label: v.look || "View", icon: ChartColumn };
  const Icon = kept.compare ? GitCompareArrows : look.icon;
  const [period, before] = kept.range ? PERIOD[kept.range] : ["", ""]; // the row says what was kept
  const panel = `view-${v.module}-${v.id}`;
  return (
    <div className="border-b border-line last:border-b-0" data-view={key(v)}>
      <button
        type="button"
        aria-expanded={open}
        aria-controls={panel}
        onClick={onToggle}
        className={cn(
          "group grid min-h-11 w-full grid-cols-[minmax(0,1fr)_auto] items-center gap-x-4 gap-y-0.5 px-4 py-2 text-left hover:bg-sidebar active:bg-sunken md:py-0",
          COLS,
          open && "bg-sidebar",
        )}
      >
        <span className="flex min-w-0 items-center gap-2.5">
          <Icon className="size-[15px] shrink-0 text-ink3" strokeWidth={1.8} aria-hidden="true" />
          <span className="truncate text-[13.5px] font-medium text-ink">{v.name}</span>
        </span>
        <span className="order-3 col-span-2 truncate font-mono text-[12.5px] text-ink2 md:order-none md:col-span-1">{v.module}</span>
        <span className="hidden truncate text-[13px] text-ink2 md:block">{kept.compare ? `${look.label}, two periods` : look.label}</span>
        <span className="hidden truncate text-[12.5px] text-ink2 md:block">
          {period || <span className="text-ink4">—</span>}
          {kept.compare && before && <span className="text-ink3"> {before}</span>}
        </span>
        <span className="justify-self-end md:justify-self-start">{v.block ? <Pill kind="running" label="Live" /> : <Pill kind="failed" label="Can't show" />}</span>
        <ChevronDown className={cn("hidden size-3.5 text-ink4 transition-[rotate,color] duration-150 group-hover:text-ink2 md:block", open && "rotate-180 text-ink2")} aria-hidden="true" />
      </button>
      {open && (
        <div id={panel} className="flex animate-rise flex-col gap-3 border-t border-line bg-paper px-4 py-4">
          {kept.range && (
            <div className="flex items-center gap-3">
              <Seg value={chosen ?? (kept.range as ViewRange)} options={RANGES} onChange={setChosen} label={`Period of ${kept.name}`} />
              {picked && over.isError && <ErrorLine>{keptError(over.error)}</ErrorLine>}
            </div>
          )}
          {picked && !over.data ? (
            // another period was picked and is not here: never the kept period's drawing under that pick
            over.isError ? null : <Empty>Asking {kept.module}…</Empty>
          ) : v.block ? (
            <Blocks blocks={[v.block]} />
          ) : (
            <ErrorLine>{v.error ?? "It cannot be shown right now."}</ErrorLine>
          )}
          <div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-[12.5px] text-ink3">
            <span>
              Ask for it in chat: <Mono>show my {v.name.toLowerCase()}</Mono>
            </span>
            <Link href={ROUTES.module(v.module)} className="text-ink2 underline-offset-2 hover:text-ink hover:underline">
              Open {v.module}
            </Link>
            {v.created && now !== null && <span>kept {dayOf(v.created, now)}</span>}
            <span className="ml-auto flex items-center gap-2">
              {del.isError && <ErrorLine>{keptError(del.error)}</ErrorLine>}
              <HoldConfirm tone="danger" label={`Delete the view ${v.name}`} title="Hold to delete this view" disabled={del.isPending} onConfirm={() => del.mutate({ module: v.module, id: v.id })}>
                Hold to delete
              </HoldConfirm>
            </span>
          </div>
        </div>
      )}
    </div>
  );
}
