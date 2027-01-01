"use client";

// Home: a greeting and the composer, what needs you, the kept views you put here, today on the bus, what is alive,
// which senses are on. Arrange Home puts a handle on each of them: drag it onto another to take its place, or use
// its arrows; its eye hides it (it stays in Arrange Home, greyed, to be shown again). Order and what is hidden are
// kept by Main (useHomeLayout), so Home is the same in every browser.

import BlurText from "@/components/reactbits/BlurText";
import { ArrowDown, ArrowUp, Eye, EyeOff, GripVertical } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useMemo, useState, type ReactNode } from "react";
import { useBus } from "@/lib/bus";
import { threads } from "@/lib/chat";
import { isNoise } from "@/lib/domains";
import { dayPart, plural, sparkline } from "@/lib/format";
import { useNow } from "@/lib/hooks";
import { ROUTES } from "@/lib/nav";
import { useFeedback, useHomeLayout, useKeptViews, useMissingKeys, useModules, useSendChat } from "@/lib/queries";
import type { Attachment, BusEvent } from "@/lib/schemas";
import { statusOf } from "@/lib/status";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/Button";
import { Composer } from "@/components/ui/Composer";
import { Logo } from "@/components/ui/Logo";
import { Empty, ErrorLine, Label, Spark } from "@/components/ui/Primitives";
import { Page, PageInner } from "@/components/ui/Topbar";
import { AttentionCard } from "./AttentionCard";
import { DRAG_TYPE, dropOn, ICON_BUTTON, Pinned, place } from "./Pinned";
import { Timeline } from "./Timeline";

const PROMPTS = ["What did I do yesterday?", "What is running right now?", "What do you remember about me?"];
const SENSES: { k: string; name: string; subject: string; off: string }[] = [
  { k: "chat", name: "Chat", subject: "sense.chat", off: "no messages yet" },
  { k: "voice", name: "Voice", subject: "sense.voice", off: "not set up" },
  { k: "screen", name: "Screen", subject: "sense.screen", off: "not set up" },
  { k: "camera", name: "Camera", subject: "sense.cam", off: "not set up" },
  { k: "iot", name: "Home", subject: "sense.iot", off: "not set up" },
];

// today and side share a row where there is room; the others take a whole one
const SECTIONS = {
  hero: { name: "Greeting and composer", width: "basis-full" },
  needs: { name: "Needs you", width: "basis-full" },
  views: { name: "Your views", width: "basis-full" },
  today: { name: "Today", width: "flex-[1_1_440px]" },
  side: { name: "Alive and senses", width: "min-w-[240px] flex-[0_1_280px]" },
} as const;
type SectionId = keyof typeof SECTIONS;
const SECTION_IDS = Object.keys(SECTIONS) as SectionId[];
const isSection = (s: string): s is SectionId => s in SECTIONS;

export function Home() {
  const router = useRouter();
  const { events, name } = useBus();
  const { modules } = useModules();
  const missingKeys = useMissingKeys();
  const send = useSendChat();
  const feedback = useFeedback();
  const now = useNow();
  const [raw, setRaw] = useState(false);
  const keptViews = useKeptViews();
  const kept = keptViews.data?.views.length ?? 0;
  const { layout, change, error: layoutError } = useHomeLayout();
  const setOrder = (sections: string[]) => change({ sections });
  const setOff = (hidden: string[]) => change({ hidden });
  const [arranging, setArranging] = useState(false);
  const [dragging, setDragging] = useState<SectionId | null>(null);
  const [dismissed, setDismissed] = useState<Set<string>>(() => new Set());

  const recent = useMemo(() => events.slice().reverse(), [events]);
  // the sweeps that found nothing to do (embedded 0 notes, nothing to consolidate) only clutter; raw shows them
  const shown = useMemo(() => (raw ? recent : recent.filter((e) => !isNoise(e))), [recent, raw]);
  const lastHour = now ? recent.filter((e) => now - new Date(e.received).getTime() < 3600_000).length : 0;
  const alive = modules.filter((m) => statusOf(m) === "running");

  const answered = useMemo(
    () => new Set(events.filter((e) => e.subject === "sense.feedback" && e.data.answer).map((e) => String(e.data.ref))),
    [events],
  );
  const asks = recent.filter((e) => e.subject === "out.ask" && !answered.has(String(e.data.ref ?? e.data.id))).slice(0, 4);
  const notes = recent.filter((e) => e.subject === "out.notify" && !dismissed.has(String(e.data.id ?? e.seq))).slice(0, 3);

  const summary = now
    ? `A ${lastHour > 20 ? "busy" : "quiet"} ${dayPart(new Date(now))}: ${[
        lastHour ? `${plural(lastHour, "thing")} happened on the bus in the last hour` : "nothing on the bus in the last hour",
        alive.length ? `${plural(alive.length, "module")} alive` : "no modules alive",
        asks.length ? `${plural(asks.length, "question")} waiting for you` : "nothing waiting for you",
      ].join(", ")}.`
    : "";

  const tiles = alive.slice(0, 4).map((m) => {
    const mine = events.filter((e) => e.subject.startsWith(`mod.${m.name}.`));
    return { m, count: mine.length, spark: sparkline(mine.map((e) => e.received), 7, now ?? 0) };
  });

  const senses = SENSES.map((s) => {
    const seen = events.filter((e) => e.subject === s.subject);
    const sources = [...new Set(seen.map((e) => String(e.data.channel ?? e.data.source ?? "")).filter(Boolean))];
    return { ...s, on: seen.length > 0, sub: seen.length ? sources.join(" · ") || "on" : s.off };
  });

  const say = async (text: string, attachments: Attachment[] = []) => {
    await send.mutateAsync({ text, thread: "web", attachments });
    threads.touch("web", text || attachments.map((a) => a.name).join(", "));
    router.push(ROUTES.chat("web"));
  };

  const answer = (e: BusEvent, choice: string) =>
    feedback.mutate({ ref: String(e.data.ref ?? e.data.id), thread: String(e.data.thread ?? "web"), answer: choice });

  const hasNeeds = asks.length > 0 || notes.length > 0 || missingKeys.length > 0;
  const off = layout.hidden; // the ones you hid
  const empty: Partial<Record<SectionId, boolean>> = { needs: !hasNeeds, views: kept === 0 && !(keptViews.isError && layout.views.length > 0) }; // nothing to show: no gap either (views that cannot be read say so)
  const order = [...layout.sections.filter(isSection), ...SECTION_IDS.filter((s) => !layout.sections.includes(s))];
  const arrange = { arranging, onArrange: () => setArranging((a) => !a) };

  const nodes: Record<SectionId, ReactNode> = {
    hero: (
    <section className="mx-auto flex w-full max-w-[720px] flex-col items-center gap-[18px] text-center">
      <Link href={ROUTES.voice} className="flex size-14 drop-shadow-[0_6px_18px_rgba(46,125,79,0.28)]" title="Talk (⌘J)" aria-label="Talk">
        <Logo draw />
      </Link>
      <div className="flex flex-col items-center gap-2">
        <h1 className="text-[28px] leading-[1.1] font-semibold tracking-[-0.03em] md:text-[34px]">
          <BlurText key={now ? "greeting" : "hello"} text={now ? `Good ${dayPart(new Date(now))}, ${name || "there"}` : `Hello, ${name || "there"}`} trigger="load" delay={70} blur={8} distance={10} />
        </h1>
        <span className="max-w-[560px] text-[15.5px] leading-normal text-pretty text-ink2">{summary}</span>
      </div>
      <Composer placeholder="Ask, log, or tell me something…" onSend={say} attach talkLabel className="mt-1.5 w-full pt-3.5" />
      <div className="flex flex-wrap justify-center gap-1.5">
        {PROMPTS.map((p) => (
          <button
            key={p}
            type="button"
            className="flex h-[30px] items-center rounded-full bg-sunken px-3 text-[13px] text-ink2 hover:bg-hover hover:text-ink active:scale-[0.97]"
            onClick={() => void say(p)}
          >
            {p}
          </button>
        ))}
      </div>
    </section>
    ),
    needs: hasNeeds ? (
    <section className="flex flex-col gap-3" aria-label="Needs you">
      <Label lg>Needs you</Label>
      <div className="grid grid-cols-[repeat(auto-fit,minmax(240px,1fr))] gap-3">
        {asks.map((e) => (
          <AttentionCard key={e.seq} subject="out.ask" glyph="?" title={String(e.data.text ?? "")} body={`Asked on ${String(e.data.channel ?? "the bus")}`} at={e.received}>
            <div className="flex flex-wrap items-center gap-2">
              {((e.data.choices as string[] | undefined) ?? []).map((c) => (
                <Button key={c} variant="primary" onClick={() => answer(e, c)} disabled={feedback.isPending}>
                  {c}
                </Button>
              ))}
            </div>
          </AttentionCard>
        ))}
        {notes.map((e) => (
          <AttentionCard key={e.seq} subject="out.notify" glyph="!" title={String(e.data.text ?? "")} body={`From ${String(e.data.source ?? "the bus")}`} at={e.received}>
            <div>
              <Button variant="primary" onClick={() => setDismissed((d) => new Set(d).add(String(e.data.id ?? e.seq)))}>
                Got it
              </Button>
            </div>
          </AttentionCard>
        ))}
        {missingKeys.map((env) => (
          <AttentionCard key={env} subject="sys.settings" glyph="k" title={`${env} is not set`} body="The active provider of a slot needs this key; its calls fail until the key is in .env.">
            <div>
              <Button variant="primary" onClick={() => router.push(ROUTES.settings("keys"))}>
                See keys
              </Button>
            </div>
          </AttentionCard>
        ))}
      </div>
    </section>
    ) : (
      <Empty>Nothing needs you right now. Questions and notices show here.</Empty>
    ),
    views: <Pinned {...arrange} on={layout.views} onChange={(views) => change({ views })} />,
    today: (
    <section className="flex flex-col gap-3.5" aria-label="Today">
      <div className="flex items-center gap-2">
        <Label lg>Today</Label>
        <span className="flex items-center gap-[5px] text-[12px] text-moss">
          <span className="size-1.5 animate-pulse-soft rounded-full bg-current" />
          live
        </span>
        <button
          type="button"
          aria-pressed={raw}
          className={cn("ml-auto flex h-6 items-center rounded-xl bg-sunken px-[9px] font-mono text-[11.5px] text-ink2", raw && "bg-ink text-on-ink")}
          onClick={() => setRaw((r) => !r)}
        >
          raw bus
        </button>
      </div>
      {shown.length === 0 || now === null ? (
        <Empty>
          {recent.length === 0
            ? "Nothing on the bus since the gateway started. Say something, or deploy a module."
            : "Only quiet sweeps so far. Say something, or turn on raw bus to see them."}
        </Empty>
      ) : (
        <Timeline events={shown.slice(0, 60)} raw={raw} now={now} />
      )}
    </section>
    ),
    side: (
    <aside className="flex flex-col gap-8">
      <div className="flex flex-col gap-1.5">
        <div className="flex items-center gap-2">
          <Label lg>Alive</Label>
          <Link href={ROUTES.modules} className="ml-auto text-[12.5px] text-ink2 no-underline hover:text-ink">
            All →
          </Link>
        </div>
        {tiles.length === 0 && <Empty>No module is running. Deploy one from Modules.</Empty>}
        {tiles.map(({ m, count, spark }) => (
          <Link
            key={m.name}
            href={ROUTES.module(m.name)}
            className="-mx-2.5 flex items-center gap-2.5 rounded-lg px-2.5 py-[9px] text-left text-ink no-underline hover:bg-sunken"
          >
            <span className="size-[7px] shrink-0 rounded-full bg-moss" />
            <span className="flex min-w-0 flex-1 flex-col leading-[1.3]">
              <span className="font-mono text-[13px] font-medium">{m.name}</span>
              <span className="text-[12px] text-ink3">
                {count} {count === 1 ? "event" : "events"} seen
              </span>
            </span>
            <Spark values={spark} small />
          </Link>
        ))}
      </div>
      <div className="flex flex-col gap-2.5">
        <Label lg>Senses</Label>
        <div className="flex flex-wrap gap-1.5">
          {senses.map((s) => (
            <span
              key={s.k}
              title={s.sub}
              className={cn(
                "inline-flex h-[30px] items-center gap-[7px] rounded-[15px] border border-line-strong bg-surface pr-3 pl-2.5 text-[13px] text-ink",
                !s.on && "border-dashed bg-transparent text-ink3",
              )}
            >
              <span className={cn("size-1.5 rounded-full", s.on ? "bg-moss" : "bg-line-strong")} />
              {s.name}
            </span>
          ))}
        </div>
        <span className="text-[12px] text-ink3">
          {senses.filter((s) => s.on).length === 0
            ? "A sense lights up once something arrives on its subject."
            : senses
                .filter((s) => s.on)
                .map((s) => `${s.name}: ${s.sub}`)
                .join(" · ")}
        </span>
      </div>
    </aside>
    ),
  };

  return (
    <Page paper>
      <PageInner className="max-w-[960px] px-4 pt-8 pb-12 md:px-10 md:pt-14 md:pb-20">
        <div className="stagger flex flex-wrap items-start gap-x-12 gap-y-8 md:gap-y-11">
          {order.map((id, i) =>
            (empty[id] || off.includes(id)) && !arranging ? null : (
              <div
                key={id}
                data-section={id}
                className={cn("flex min-w-0 flex-col gap-2", SECTIONS[id].width, arranging && "rounded-card outline-1 outline-offset-8 outline-line-strong outline-dashed", (dragging === id || off.includes(id)) && "opacity-50")}
                onDragOver={(e) => {
                  if (dragging) e.preventDefault(); // only a section's own handle drops here, never a view's card
                }}
                onDrop={(e) => {
                  if (!dragging) return;
                  e.preventDefault();
                  setOrder(dropOn(order, dragging, id));
                  setDragging(null);
                }}
              >
                {arranging && (
                  // the handle alone is dragged: a whole section that drags would take the composer's text selection with it
                  <div
                    draggable
                    onDragStart={(e) => {
                      e.dataTransfer?.setData(DRAG_TYPE, id); // Firefox starts no drag without data
                      setDragging(id);
                    }}
                    onDragEnd={() => setDragging(null)}
                    className="flex cursor-grab items-center gap-1 rounded-lg bg-sunken px-2 py-1 text-[12.5px] text-ink2"
                  >
                    <GripVertical className="size-3.5 text-ink4" aria-hidden="true" />
                    <span className="min-w-0 flex-1 truncate">{SECTIONS[id].name}</span>
                    <button type="button" className={ICON_BUTTON} aria-label={`Move ${SECTIONS[id].name} up`} disabled={i === 0} onClick={() => setOrder(place(order, id, order[i - 1]))}>
                      <ArrowUp className="size-3.5" />
                    </button>
                    <button type="button" className={ICON_BUTTON} aria-label={`Move ${SECTIONS[id].name} down`} disabled={i === order.length - 1} onClick={() => setOrder(place(order, id, order[i + 2] ?? null))}>
                      <ArrowDown className="size-3.5" />
                    </button>
                    <button
                      type="button"
                      className={ICON_BUTTON}
                      aria-label={`${off.includes(id) ? "Show" : "Hide"} ${SECTIONS[id].name}`}
                      onClick={() => setOff(off.includes(id) ? off.filter((o) => o !== id) : [...off, id])}
                    >
                      {off.includes(id) ? <EyeOff className="size-3.5" /> : <Eye className="size-3.5" />}
                    </button>
                  </div>
                )}
                {!off.includes(id) && nodes[id]}
              </div>
            ),
          )}
        </div>
        <div className="flex flex-wrap items-center justify-center gap-2">
          {layoutError && <ErrorLine>Not kept: {layoutError}</ErrorLine>}
          {arranging && (
            <Button size="sm" onClick={() => change({ sections: [...SECTION_IDS], hidden: [] })}>
              Back to how it was
            </Button>
          )}
          <Button size="sm" aria-pressed={arranging} onClick={arrange.onArrange}>
            {arranging ? "Done" : "Arrange Home"}
          </Button>
        </div>
      </PageInner>
    </Page>
  );
}
