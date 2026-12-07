"use client";

// Memory: what Main remembers. Notes by kind (filtered as you type), the day, week and month summaries the nightly
// review writes, and a search that returns what Main would be handed for a message. Editing is on a note's own page.

import Link from "next/link";
import { Search } from "lucide-react";
import { useState, type FormEvent } from "react";
import { byKind, matching, periodTitle, recalled } from "@/lib/memory";
import { ROUTES } from "@/lib/nav";
import { memoryError, useNotes, useRecall, useSummaries } from "@/lib/queries";
import type { NoteRow, RecallItem, SummaryPeriod } from "@/lib/schemas";
import { plural } from "@/lib/format";
import { Button } from "@/components/ui/Button";
import { Empty, ErrorLine, Label, Mono, Seg, Spinner, Tag } from "@/components/ui/Primitives";
import { Page, PageInner, Right, Title, Topbar } from "@/components/ui/Topbar";
import { LinkedText } from "./LinkedText";

type View = "notes" | "days" | "search";

const FIELD = "h-[30px] rounded-btn border border-line-strong bg-surface px-2.5 text-[13px] outline-none";

export function Memory() {
  const [view, setView] = useState<View>("notes");
  return (
    <>
      <Topbar>
        <Title>Memory</Title>
        <Right>
          <Seg
            value={view}
            onChange={setView}
            options={[
              { id: "notes", label: "Notes" },
              { id: "days", label: "Days" },
              { id: "search", label: "Search" },
            ]}
          />
        </Right>
      </Topbar>
      <Page>
        <PageInner className="max-w-[880px]">
          {view === "notes" && <Notes />}
          {view === "days" && <Days />}
          {view === "search" && <SearchView />}
        </PageInner>
      </Page>
    </>
  );
}

function Notes() {
  const notes = useNotes();
  const [filter, setFilter] = useState("");
  const all = notes.data?.notes ?? [];
  const shown = matching(all, filter);
  const groups = byKind(shown);
  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-wrap items-center gap-3">
        <input
          value={filter}
          onChange={(e) => setFilter(e.target.value)}
          placeholder="Filter by name, alias or what it says"
          aria-label="Filter notes"
          className={`${FIELD} min-w-0 flex-[1_1_240px]`}
        />
        <span className="text-[12.5px] text-ink3">
          {notes.isPending ? "asking memory…" : filter ? `${shown.length} of ${plural(all.length, "note")}` : plural(all.length, "note")}
        </span>
      </div>
      {notes.error && <ErrorLine>{memoryError(notes.error)}</ErrorLine>}
      {!notes.isPending && !notes.error && all.length === 0 && (
        <Empty>Nothing yet. Notes appear as you tell Main about people, places, plans and what you spend.</Empty>
      )}
      {all.length > 0 && shown.length === 0 && <Empty>No note has all of “{filter}”.</Empty>}
      {groups.map((g) => (
        <section key={g.type} className="flex flex-col gap-1.5" aria-label={g.title}>
          <div className="flex items-baseline gap-2">
            <h2 className="m-0 text-[15px] font-semibold">{g.title}</h2>
            <span className="text-[12.5px] text-ink3">{g.notes.length}</span>
          </div>
          <ul className="m-0 flex list-none flex-col p-0">
            {g.notes.map((n) => (
              <NoteLine key={n.path} n={n} />
            ))}
          </ul>
        </section>
      ))}
    </div>
  );
}

function NoteLine({ n }: { n: NoteRow }) {
  const others = n.aliases.filter((a) => a !== n.name);
  return (
    <li className="border-b border-sidebar">
      <Link href={ROUTES.note(n.name)} className="grid grid-cols-[minmax(0,1fr)_auto] items-baseline gap-x-4 gap-y-0.5 py-2.5 text-ink no-underline hover:bg-paper">
        <span className="flex min-w-0 flex-wrap items-baseline gap-x-2">
          <Mono className="text-[13.5px] font-medium">{n.name}</Mono>
          {others.length > 0 && <span className="truncate text-[12.5px] text-ink3">{others.join(", ")}</span>}
        </span>
        <span className="text-right text-[12px] whitespace-nowrap text-ink3">
          {plural(n.facts, "fact")}
          {n.last_day && ` · ${periodTitle("day", n.last_day).slice(4)}`}
        </span>
        {n.summary && (
          <span className="col-span-2 line-clamp-2 text-[13px] text-pretty text-ink2">
            <LinkedText text={n.summary} plain />
          </span>
        )}
      </Link>
    </li>
  );
}

function Days() {
  const [period, setPeriod] = useState<SummaryPeriod>("day");
  const sums = useSummaries(period);
  const rows = sums.data?.summaries ?? [];
  const what = { day: "days", week: "weeks", month: "months" }[period];
  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center gap-3">
        <Seg
          value={period}
          onChange={setPeriod}
          options={[
            { id: "day", label: "Days" },
            { id: "week", label: "Weeks" },
            { id: "month", label: "Months" },
          ]}
        />
        <span className="text-[12.5px] text-ink3">
          {sums.isPending ? "asking memory…" : sums.data && sums.data.total > rows.length ? `the newest ${rows.length} of ${sums.data.total}` : "written each night from what happened"}
        </span>
      </div>
      {sums.error && <ErrorLine>{memoryError(sums.error)}</ErrorLine>}
      {!sums.isPending && !sums.error && rows.length === 0 && <Empty>No {what} summarised yet: the nightly review writes one for each day that had something in it.</Empty>}
      <ul className="m-0 flex list-none flex-col p-0" aria-label={`${what} summaries`}>
        {rows.map((s) => (
          <li key={s.path} className="border-b border-sidebar">
            <Link href={ROUTES.summary(period, s.key)} className="flex flex-col gap-0.5 py-2.5 text-ink no-underline hover:bg-paper">
              <span className="text-[13.5px] font-medium">{periodTitle(period, s.key)}</span>
              <span className="line-clamp-2 text-[13px] text-pretty text-ink2">
                <LinkedText text={s.preview} plain />
              </span>
            </Link>
          </li>
        ))}
      </ul>
    </div>
  );
}

function SearchView() {
  const [typed, setTyped] = useState("");
  const [query, setQuery] = useState("");
  const pack = useRecall(query);
  const submit = (e: FormEvent) => {
    e.preventDefault();
    setQuery(typed.trim());
  };
  const items = pack.data?.items ?? [];
  const used = pack.data?.used;
  return (
    <div className="flex flex-col gap-4">
      <form onSubmit={submit} className="flex flex-wrap items-center gap-2" role="search">
        <input
          value={typed}
          onChange={(e) => setTyped(e.target.value)}
          placeholder="Ask as you would ask Main: what did I do last weekend?"
          aria-label="Search memory"
          className={`${FIELD} min-w-0 flex-[1_1_280px]`}
        />
        <Button type="submit" variant="primary" disabled={!typed.trim() || pack.isFetching}>
          {pack.isFetching ? <Spinner ink /> : <Search className="size-[13px]" />} Search
        </Button>
      </form>
      <span className="text-[12.5px] text-pretty text-ink3">
        The same recall Main runs for each message: names and aliases, dates, linked notes and what is near in meaning. This is what it would be handed.
      </span>
      {pack.error && <ErrorLine>{memoryError(pack.error)}</ErrorLine>}
      {pack.data && (
        <div className="flex flex-col gap-3" aria-label="Recalled">
          <div className="flex flex-wrap items-center gap-1.5 text-[12.5px] text-ink3">
            <span>{items.length === 0 ? "Nothing in memory for that." : `${items.length} opened`}</span>
            {pack.data.budget && items.length > 0 && <span>of {pack.data.budget.max} at most</span>}
            {used?.names.map((n) => (
              <Tag key={`n-${n}`}>{n}</Tag>
            ))}
            {used?.dates.map((d) => (
              <Tag key={`d-${d}`}>{d}</Tag>
            ))}
            {used?.periods.map((p) => (
              <Tag key={`p-${p}`}>{p}</Tag>
            ))}
            {used?.embedding && <Tag variant="dashed">by meaning</Tag>}
          </div>
          <ol className="m-0 flex list-none flex-col p-0">
            {items.map((item) => (
              <Recalled key={item.note} item={item} />
            ))}
          </ol>
        </div>
      )}
    </div>
  );
}

function Recalled({ item }: { item: RecallItem }) {
  const at = recalled(item.note);
  const href = at === null ? null : at.kind === "note" ? ROUTES.note(at.name) : ROUTES.summary(at.period, at.key);
  const title = at === null ? item.note : at.kind === "note" ? at.name : periodTitle(at.period, at.key);
  const body = (
    <>
      <span className="flex flex-wrap items-baseline gap-x-2">
        {at?.kind === "summary" ? <span className="text-[13.5px] font-medium">{title}</span> : <Mono className="text-[13.5px] font-medium">{title}</Mono>}
        <Label>{item.why}</Label>
      </span>
      {item.excerpt && (
        <span className="line-clamp-3 text-[13px] text-pretty text-ink2">
          <LinkedText text={item.excerpt} plain />
        </span>
      )}
    </>
  );
  return (
    <li className="border-b border-sidebar">
      {href ? (
        <Link href={href} className="flex flex-col gap-0.5 py-2.5 text-ink no-underline hover:bg-paper">
          {body}
        </Link>
      ) : (
        <div className="flex flex-col gap-0.5 py-2.5">{body}</div>
      )}
    </li>
  );
}

