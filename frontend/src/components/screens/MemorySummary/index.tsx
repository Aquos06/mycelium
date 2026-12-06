"use client";

// One day, week or month as the nightly review wrote it, the notes it names, and for a day what each note got
// that day: the summary is the story, the facts are what stayed.

import Link from "next/link";
import { periodTitle, sourceWord } from "@/lib/memory";
import { ROUTES } from "@/lib/nav";
import { memoryError, useSummary } from "@/lib/queries";
import type { SummaryPeriod } from "@/lib/schemas";
import { Empty, ErrorLine, Label, Mono } from "@/components/ui/Primitives";
import { Crumb, Page, PageInner, Sep, Title, Topbar } from "@/components/ui/Topbar";
import { LinkedText } from "@/components/screens/Memory/LinkedText";

export function MemorySummary({ period, id }: { period: SummaryPeriod; id: string }) {
  const sum = useSummary(period, id);
  const s = sum.data;
  const title = periodTitle(period, id);
  return (
    <>
      <Topbar>
        <span className="contents max-sm:hidden">
          <Crumb href={ROUTES.memory}>Memory</Crumb>
          <Sep />
        </span>
        <Title className="min-w-0 truncate">{title}</Title>
      </Topbar>
      <Page>
        <PageInner className="max-w-[1080px] flex-row flex-wrap items-start gap-10 md:pt-8">
          {!s ? (
            <div className="flex-1">
              {sum.isPending && <Empty>Asking memory…</Empty>}
              {sum.error && <ErrorLine>{memoryError(sum.error)}</ErrorLine>}
            </div>
          ) : (
            <>
              <div className="flex min-w-0 flex-[1_1_520px] flex-col gap-8">
                <div className="flex flex-col gap-3">
                  <h1 className="m-0 text-[26px] font-medium tracking-[-0.02em]">{title}</h1>
                  {s.text.split(/\n{2,}|\n/).map((para, i) => (
                    <p key={i} className="m-0 max-w-[640px] text-[15px] text-pretty text-ink1">
                      <LinkedText text={para} refs={s.links} />
                    </p>
                  ))}
                </div>
                {period === "day" && (
                  <section className="flex flex-col gap-1.5" aria-label="What the notes got">
                    <Label className="pb-1">What the notes got that day</Label>
                    {s.facts.length === 0 && <Empty>No note got a fact dated that day.</Empty>}
                    <ol className="m-0 list-none p-0">
                      {s.facts.map((f, i) => (
                        <li key={`${f.note}|${i}`} className="grid grid-cols-[160px_minmax(0,1fr)] gap-3 border-b border-sidebar py-2 text-[13.5px] max-sm:grid-cols-1 max-sm:gap-0.5">
                          {f.path ? (
                            <Link href={ROUTES.note(f.note)} className="font-mono text-[13px] text-ink no-underline hover:underline">
                              {f.note}
                            </Link>
                          ) : (
                            <Mono className="text-[13px] text-ink2">{f.note}</Mono>
                          )}
                          <span className="flex min-w-0 flex-col gap-0.5">
                            <span className="text-pretty text-ink1">
                              <LinkedText text={f.text} plain />
                            </span>
                            {sourceWord(f.source) && <span className="text-[12px] text-ink3">{sourceWord(f.source)}</span>}
                          </span>
                        </li>
                      ))}
                    </ol>
                  </section>
                )}
              </div>
              <aside className="flex min-w-[240px] flex-[0_1_280px] flex-col gap-0.5 md:border-l md:border-sunken md:pl-6" aria-label="Names">
                <Label className="pb-1.5">Names</Label>
                {s.links.length === 0 && <span className="text-[12.5px] text-ink3">It names no note.</span>}
                {s.links.map((r) =>
                  r.path ? (
                    <Link key={r.name} href={ROUTES.note(r.name)} className="py-1 font-mono text-[13px] text-ink no-underline hover:underline">
                      {r.name}
                    </Link>
                  ) : (
                    <span key={r.name} className="py-1 font-mono text-[13px] text-ink2">
                      {r.name}
                    </span>
                  ),
                )}
              </aside>
            </>
          )}
        </PageInner>
      </Page>
    </>
  );
}
