"use client";

// One note: what it is now, every fact it holds by day (newest first, with where each came from), the notes it
// names and the notes that name it. Memory's file is the truth, and this is that file as it is now. It can be put
// right here: the state and other names (Head), a fact fixed or removed (FactRow), the note merged or deleted (Change).

import Link from "next/link";
import { kindWord } from "@/lib/memory";
import { ROUTES } from "@/lib/nav";
import { memoryError, useNote } from "@/lib/queries";
import type { NoteRef } from "@/lib/schemas";
import { plural } from "@/lib/format";
import { Empty, ErrorLine, Label, Mono } from "@/components/ui/Primitives";
import { Crumb, Page, PageInner, Sep, Title, Topbar } from "@/components/ui/Topbar";
import { Change } from "./Change";
import { FactRow } from "./FactRow";
import { Head } from "./Head";

export function MemoryNote({ name }: { name: string }) {
  const note = useNote(name);
  const n = note.data;
  return (
    <>
      <Topbar>
        <span className="contents max-sm:hidden">
          <Crumb href={ROUTES.memory}>Memory</Crumb>
          <Sep />
        </span>
        <Title mono className="min-w-0 truncate">
          {name}
        </Title>
      </Topbar>
      <Page>
        <PageInner className="max-w-[1080px] flex-row flex-wrap items-start gap-10 md:pt-8">
          {!n ? (
            <div className="flex-1">
              {note.isPending && <Empty>Asking memory…</Empty>}
              {note.error && <ErrorLine>{memoryError(note.error)}</ErrorLine>}
            </div>
          ) : (
            <>
              <div className="flex min-w-0 flex-[1_1_520px] flex-col gap-8">
                <Head key={n.name} n={n} />

                <section className="flex flex-col gap-1.5" aria-label="Facts">
                  <Label className="pb-1">{plural(n.facts.length, "fact")}, newest first</Label>
                  {n.facts.length === 0 && <Empty>Nothing has happened to it yet.</Empty>}
                  <ol className="m-0 list-none p-0">
                    {n.facts.map((f, i) => (
                      <FactRow key={`${f.day}|${f.text}|${i}`} note={n.name} fact={f} refs={n.links} />
                    ))}
                  </ol>
                </section>
              </div>

              <aside className="flex min-w-[240px] flex-[0_1_280px] flex-col gap-6 md:border-l md:border-sunken md:pl-6" aria-label="Links">
                <Refs title="Names" empty="It names no other note." refs={n.links} />
                <Refs title="Named by" empty="No other note names it." refs={n.backlinks} />
                <div className="flex flex-col gap-0.5">
                  <Label className="pb-1.5">File</Label>
                  <Mono className="text-[12.5px] wrap-break-word text-ink2">{n.path}</Mono>
                </div>
                <Change n={n} />
              </aside>
            </>
          )}
        </PageInner>
      </Page>
    </>
  );
}

function Refs({ title, empty, refs }: { title: string; empty: string; refs: NoteRef[] }) {
  return (
    <section className="flex flex-col gap-0.5" aria-label={title}>
      <Label className="pb-1.5">{title}</Label>
      {refs.length === 0 && <span className="text-[12.5px] text-ink3">{empty}</span>}
      {refs.map((r) =>
        r.path ? (
          <Link key={r.name} href={ROUTES.note(r.name)} className="flex items-baseline gap-2 py-1 text-[13px] text-ink no-underline hover:underline">
            <Mono>{r.name}</Mono>
            {r.type && <span className="text-[12px] text-ink3">{kindWord(r.type)}</span>}
          </Link>
        ) : (
          <span key={r.name} className="flex items-baseline gap-2 py-1 text-[13px] text-ink2">
            <Mono>{r.name}</Mono>
            <span className="text-[12px] text-ink3">no note yet</span>
          </span>
        ),
      )}
    </section>
  );
}
