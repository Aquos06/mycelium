// A conversation, assembled from the bus: what you said (sense.chat), what Main planned (trace.plan),
// what it said back (out.say) or asked (out.ask), and your answers (sense.feedback). Everything on
// channel "web" for one thread. The gateway only buffers the recent past, so each thread is also kept in
// localStorage and merged back in. A job Main follows for you (a build) is one item that changes in place.

import {
  askSchema,
  planTraceSchema,
  progressSchema,
  saySchema,
  senseChatSchema,
  type Attachment,
  type Block,
  type BusEvent,
  type Connect,
  type Json,
  type BuildRecord,
  type PlanTrace,
  type Progress,
  type ProgressStep,
} from "@/lib/schemas";
import { hhmm } from "@/lib/format";
import { readStored, writeStored } from "@/lib/storage";

export type ChatItem =
  | { kind: "user"; id: string; ts: string; text: string; pending?: boolean; attachments?: Attachment[] }
  | { kind: "assistant"; id: string; ts: string; text: string; cause: string | null; blocks?: Block[]; open?: string; connect?: Connect } // open: a module's page this reply opens; connect: a connector to add, with a form
  | {
      kind: "ask";
      id: string;
      ts: string;
      text: string;
      choices: string[];
      ref: string;
      cause: string | null;
      answered: string | null;
      blocks?: Block[]; // what the question is about: a module's data (none in a thread stored before blocks)
      open?: string; // a module's page this card opens, as on a reply
      connect?: Connect; // a connector to add, with its form, as on a reply
    }
  | { kind: "trace"; id: string; ts: string; cause: string | null; trace: PlanTrace }
  | {
      kind: "progress";
      id: string; // "progress:<ref>": one item per job, whatever the updates' own ids
      ts: string; // when it first showed: the card stays where the job began
      updated?: string; // when its newest update was sent (none in a thread stored before it was kept)
      cause: string | null;
      title: string;
      state: Progress["state"];
      steps: ProgressStep[];
      seq: number;
      note?: string; // how it ended, when the app missed its last update and asked the builder (settle)
    };

export type ProgressItem = Extract<ChatItem, { kind: "progress" }>;

/** The job a card follows: a build's id. */
export const jobOf = (p: ProgressItem): string => p.id.replace(/^progress:/, "");

/** When a card last changed. */
export const updatedAt = (p: ProgressItem): string => p.updated ?? p.ts;

/** Of two versions of one job's card, the one to show: a finished one, else the higher seq, else the later. */
export function newer(a: ProgressItem, b: ProgressItem): ProgressItem {
  const rank = (p: ProgressItem) => (p.state === "running" ? 0 : 1);
  const pick = rank(b) !== rank(a) ? (rank(b) > rank(a) ? b : a) : b.seq >= a.seq ? b : a;
  const [ua, ub] = [updatedAt(a), updatedAt(b)];
  return { ...pick, ts: a.ts < b.ts ? a.ts : b.ts, updated: ua > ub ? ua : ub };
}

/** A running card whose end the app missed (its last update left the gateway's buffer while the app was shut),
 *  ended the way the builder's record says the build did. The step it was on ends with it; the ones still to
 *  come are done if it was built, and stay to come if it failed. A build still going leaves the card as it is. */
export function settle(item: ProgressItem, build: BuildRecord): ProgressItem {
  if (item.state !== "running" || (build.status !== "done" && build.status !== "failed")) return item;
  const done = build.status === "done";
  const steps = item.steps.map((s): ProgressStep => {
    if (s.state === "active") return { ...s, state: done ? "done" : "failed", since: null };
    return s.state === "pending" && done ? { ...s, state: "done" } : s;
  });
  const when = build.finished ? ` at ${hhmm(build.finished)}` : "";
  const note = done
    ? `Finished${when}${build.version ? `: v${build.version} is running` : ""}.`
    : `Stopped${when}${build.stage ? ` (${build.stage})` : ""}: ${build.error ?? "no reason given"}`;
  return { ...item, state: build.status, steps, note };
}

export interface Thread {
  id: string;
  title: string;
  ts: string; // last activity
}

export const CHANNEL = "web";
export const DEFAULT_THREAD = "web";
export const THREADS_KEY = "mycelium.threads";
const MAX_STORED = 400;
const NO_THREADS: Thread[] = [];

export const byRecent = (a: Thread, b: Thread) => (a.ts < b.ts ? 1 : -1);

export const threads = {
  all: (): Thread[] => readStored<Thread[]>(THREADS_KEY, NO_THREADS).slice().sort(byRecent),
  touch(id: string, firstText: string): Thread[] {
    const list = readStored<Thread[]>(THREADS_KEY, NO_THREADS).map((t) => ({ ...t }));
    const now = new Date().toISOString();
    const existing = list.find((t) => t.id === id);
    if (existing) existing.ts = now;
    else list.push({ id, title: firstText.replace(/\s+/g, " ").slice(0, 60), ts: now });
    const sorted = list.sort(byRecent).slice(0, 30);
    writeStored(THREADS_KEY, sorted);
    return sorted;
  },
  fresh: (): string => `web-${Date.now().toString(36)}`,
};

export const stored = {
  key: (thread: string) => `mycelium.chat.${thread}`,
  load: (thread: string): ChatItem[] => readStored<ChatItem[]>(stored.key(thread), NO_ITEMS),
  save: (thread: string, items: ChatItem[]) =>
    writeStored(
      stored.key(thread),
      items.filter((i) => !(i.kind === "user" && i.pending)).slice(-MAX_STORED),
    ),
};
const NO_ITEMS: ChatItem[] = [];

const onThread = (d: Json, thread: string) => d.channel === CHANNEL && String(d.thread) === thread;

/** The items the bus holds for `thread`, in conversation order (a turn: you, the plan, the reply). */
export function fromEvents(events: BusEvent[], thread: string): ChatItem[] {
  const items: ChatItem[] = [];
  const answers = new Map<string, string>(); // ask ref -> answer
  const jobs = new Map<string, ProgressItem>(); // progress ref -> its card, newest content
  for (const e of events) {
    const d = e.data;
    if (!onThread(d, thread)) continue;
    switch (e.subject) {
      case "sense.chat": {
        const m = senseChatSchema.safeParse(d);
        if (m.success && (m.data.text || m.data.attachments.length))
          items.push({
            kind: "user",
            id: m.data.id,
            ts: m.data.ts ?? e.received,
            text: m.data.text,
            ...(m.data.attachments.length ? { attachments: m.data.attachments } : {}),
          });
        break;
      }
      case "sense.feedback":
        if (typeof d.answer === "string" && d.ref) answers.set(String(d.ref), d.answer);
        break;
      case "out.say": {
        const m = saySchema.safeParse(d);
        if (m.success)
          items.push({
            kind: "assistant",
            id: m.data.id,
            ts: m.data.ts ?? e.received,
            text: m.data.text,
            cause: m.data.cause,
            blocks: m.data.blocks,
            ...(m.data.open ? { open: m.data.open } : {}),
            ...(m.data.connect ? { connect: m.data.connect } : {}),
          });
        break;
      }
      case "out.ask": {
        const m = askSchema.safeParse(d);
        if (m.success)
          items.push({
            kind: "ask",
            id: m.data.id,
            ts: m.data.ts ?? e.received,
            text: m.data.text,
            choices: m.data.choices,
            ref: m.data.ref ?? m.data.id,
            cause: m.data.cause,
            answered: null,
            blocks: m.data.blocks,
            ...(m.data.open ? { open: m.data.open } : {}),
            ...(m.data.connect ? { connect: m.data.connect } : {}),
          });
        break;
      }
      case "out.progress": {
        const m = progressSchema.safeParse(d);
        if (!m.success) break;
        const p = m.data;
        const item: ProgressItem = {
          kind: "progress",
          id: `progress:${p.ref}`,
          ts: p.ts ?? e.received,
          updated: p.ts ?? e.received,
          cause: p.cause,
          title: p.title,
          state: p.state,
          steps: p.steps,
          seq: p.seq,
        };
        const seen = jobs.get(item.id);
        jobs.set(item.id, seen ? newer(seen, item) : item);
        break;
      }
      case "trace.plan": {
        if (d.checkin) break; // a check-in's look is not part of the talk: only its message is, as out.say
        const m = planTraceSchema.safeParse(d);
        if (m.success) items.push({ kind: "trace", id: m.data.id, ts: m.data.ts ?? e.received, cause: m.data.cause, trace: m.data });
        break;
      }
    }
  }
  for (const i of items) if (i.kind === "ask" && answers.has(i.ref)) i.answered = answers.get(i.ref)!;
  return order([...items, ...jobs.values()]);
}

/** Stored items and bus items as one list, by id; the newest version of an item wins (an ask gets answered, a
 *  job's card moves on). */
export function merge(a: ChatItem[], b: ChatItem[]): ChatItem[] {
  const byId = new Map<string, ChatItem>();
  for (const i of [...a, ...b]) {
    const prev = byId.get(i.id);
    if (prev?.kind === "progress" && i.kind === "progress") byId.set(i.id, newer(prev, i));
    else byId.set(i.id, prev && prev.kind === "ask" && i.kind === "ask" ? { ...i, answered: i.answered ?? prev.answered } : i);
  }
  return order([...byId.values()]);
}

const RANK: Record<ChatItem["kind"], number> = { user: 0, trace: 1, assistant: 2, ask: 2, progress: 2 };

/** Conversation order: chronological, with a turn's plan and reply kept right after the message they answer. */
export function order(items: ChatItem[]): ChatItem[] {
  const chrono = items.slice().sort((x, y) => (x.ts < y.ts ? -1 : x.ts > y.ts ? 1 : 0));
  const anchor = new Map<string, number>();
  chrono.forEach((i, idx) => {
    if (i.kind === "user") anchor.set(i.id, idx);
  });
  const keyed = chrono.map((i, idx) => {
    const cause = i.kind === "user" ? null : i.cause;
    const at = cause !== null && anchor.has(cause) ? anchor.get(cause)! : idx;
    return { i, at, rank: RANK[i.kind], idx };
  });
  keyed.sort((x, y) => x.at - y.at || x.rank - y.rank || x.idx - y.idx);
  return keyed.map((k) => k.i);
}

/** The id of your last message when Main has not planned or replied to it yet (and it is fresh), else null.
 *  That id is the `cause` a reply being written streams under. */
export function pendingTurn(items: ChatItem[], now = Date.now()): string | null {
  const last = items[items.length - 1];
  if (!last || last.kind !== "user" || last.pending) return null;
  return now - new Date(last.ts).getTime() < 180_000 ? last.id : null;
}

// What this page sent, and in each thread the last reply whose page it opened: kept for the page's life, not a
// component's, so a panel you closed stays closed when you leave the chat and come back.
const sentHere = new Set<string>();
const openedHere = new Map<string, string>();

export const here = {
  /** A message sent from this page: only a reply to one of these opens a module's page by itself. */
  sent: (id: string) => void sentHere.add(id),
  /** The reply whose page this thread last opened, or null. */
  opened: (thread: string): string | null => openedHere.get(thread) ?? null,
  keep: (thread: string, reply: string) => void openedHere.set(thread, reply),
  reset() {
    sentHere.clear();
    openedHere.clear();
  },
};

/** The reply or card that opens a module's page by itself: the thread's last one that names a module, when it
 *  answers a message sent from this page. No clock decides it: one read back from the bus or from an older talk
 *  (another tab, a reload) opens nothing, and keeps its button. */
export function opening(items: ChatItem[], mine: (id: string) => boolean = (id) => sentHere.has(id)): { id: string; module: string } | null {
  for (let i = items.length - 1; i >= 0; i--) {
    const it = items[i];
    if ((it.kind !== "assistant" && it.kind !== "ask") || !it.open) continue;
    return it.cause !== null && mine(it.cause) ? { id: it.id, module: it.open } : null;
  }
  return null;
}

/** True when the last thing in the thread is you, and Main has not planned or replied yet. */
export function waiting(items: ChatItem[], now = Date.now()): boolean {
  return pendingTurn(items, now) !== null;
}
