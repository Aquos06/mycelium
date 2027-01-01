// Fixtures, so the app runs with no gateway (NEXT_PUBLIC_MOCK=1) and so Playwright has a stable world.
//
// **Nothing outside `lib/api/*`'s `mock:` thunks, `lib/bus.tsx` and `__tests__` may import this**: every
// one of those is a lazy `await import("@/lib/mock")`, which keeps the fixtures out of the real bundle.
// A design law pins it.
//
// The world: Hansen's stack an hour into an evening. One module running (hello, hand-written), one growing
// (budget), one paused (garden, which can be deleted); a telegram turn that happened earlier, a question Main asked and
// nobody answered yet, a notification, the nightly consolidation. The bus ticks: hello counts a
// message every few seconds, and a chat turn typed here gets a plan and a reply in under a second.

import { ApiError, getToken, mockLockedRequested, unauthorized } from "@/lib/api/client";
import { mockMemory } from "./memory";

export * from "./connectors";
import { MOCK_CALENDAR_HTML, mockCalendarData } from "./page";
import type {
  Attachment,
  BusEvent,
  CoderList,
  ConfigReply,
  KeyStatus,
  ModelInfo,
  ModelsReply,
  EventsPage,
  Health,
  Json,
  KeptViews,
  DeletedView,
  ListReply,
  ModuleRow,
  ModuleViews,
  ViewRange,
  Reply,
  Sent,
  LiveStep,
  StreamDelta,
  UsageReply,
} from "@/lib/schemas";

export const MOCK_NAME = "Hansen";
/** What the locked mock gateway accepts (see `mockLockedRequested`). */
export const MOCK_TOKEN = "mycelium";

/** The fixture clock: a fixed instant when NEXT_PUBLIC_MOCK_NOW is set (so relative times never flake). */
export function now(): number {
  const pinned = process.env.NEXT_PUBLIC_MOCK_NOW;
  return pinned ? new Date(pinned).getTime() : Date.now();
}

export function mockLocked(): boolean {
  return mockLockedRequested();
}

/** Open, or locked and holding the right token. The mock's version of the gateway's token gate. */
export function mockAuthorized(): boolean {
  return !mockLocked() || getToken() === MOCK_TOKEN;
}

const minutesAgo = (m: number) => new Date(now() - m * 60_000).toISOString();

let ids = 0;
const id = () => `mock-${(++ids).toString(36).padStart(4, "0")}`;

function env(source: string, cause: string | null = null): Json {
  return { id: id(), ts: new Date(now()).toISOString(), source, cause, hops: 0 };
}

// ---- the bus -------------------------------------------------------------------------------

type Listener = (e: BusEvent) => void;
type StreamListener = (d: StreamDelta) => void;
type StepListener = (d: LiveStep) => void;

class MockBus {
  private events: BusEvent[] = [];
  private listeners = new Set<Listener>();
  private streamListeners = new Set<StreamListener>();
  private stepListeners = new Set<StepListener>();
  private seq = 0;
  private ticking: ReturnType<typeof setInterval> | null = null;

  constructor() {
    this.seed();
  }

  all(): BusEvent[] {
    return this.events.slice();
  }

  page(after: number, limit: number): EventsPage {
    const rows = this.events.filter((e) => e.seq > after);
    return { ok: true, seq: this.seq, events: rows.slice(-limit) };
  }

  subscribe(fn: Listener): () => void {
    this.listeners.add(fn);
    if (!this.ticking) this.ticking = setInterval(() => this.tick(), 9_000);
    return () => {
      this.listeners.delete(fn);
      if (this.listeners.size === 0 && this.ticking) {
        clearInterval(this.ticking);
        this.ticking = null;
      }
    };
  }

  publish(subject: string, data: Json, received = new Date(now()).toISOString()): BusEvent {
    const e: BusEvent = { seq: ++this.seq, subject, data, received };
    this.events.push(e);
    for (const l of this.listeners) l(e);
    return e;
  }

  /** Live frames: a reply as it is written. Never kept, exactly like the gateway's stream.llm. */
  subscribeStream(fn: StreamListener): () => void {
    this.streamListeners.add(fn);
    return () => {
      this.streamListeners.delete(fn);
    };
  }

  stream(d: StreamDelta): void {
    for (const l of this.streamListeners) l(d);
  }

  /** What Main is doing for a message, live: Main's stream.step. */
  subscribeSteps(fn: StepListener): () => void {
    this.stepListeners.add(fn);
    return () => {
      this.stepListeners.delete(fn);
    };
  }

  step(d: LiveStep): void {
    for (const l of this.stepListeners) l(d);
  }

  private tick() {
    const count = this.events.filter((e) => e.subject === "mod.hello.message.counted").length + 1;
    this.publish("mod.hello.message.counted", { ...env("hello"), count });
  }

  private seed() {
    const at = (m: number, subject: string, data: Json) => this.publish(subject, data, minutesAgo(m));
    at(58, "sys.reconciled", { ...env("supervisor"), modules: ["hello", "garden"] });
    at(57, "sys.module.deployed", { ...env("supervisor"), name: "hello", image: "mycelium/mod-hello:dev" });
    at(52, "trace.consolidate", { ...env("memory"), day: "2026-10-25", ok: true, facts: 14 });
    at(44, "mod.hello.message.counted", { ...env("hello"), count: 1 });
    const said = env("telegram");
    at(31, "sense.chat", { ...said, channel: "telegram", thread: "tg-1", text: "dinner with Mei at 7, remind me at 6" });
    at(31, "trace.llm", { ...env("gateway", String(said.id)), slot: "planner", provider: "claude", model: "claude-sonnet-5-5", ok: true, latency_ms: 1840, cost_usd: 0.0031 });
    const reply = env("main", String(said.id));
    at(30, "trace.plan", {
      ...env("main", String(said.id)),
      channel: "telegram",
      thread: "tg-1",
      input: "dinner with Mei at 7, remind me at 6",
      modules: ["hello"],
      tools: [{ name: "memory.remember", ok: true }],
      cost_usd: 0.0031,
      rounds: 1,
      reply_id: reply.id,
      error: null,
      latency_ms: 2210,
    });
    at(30, "out.say", { ...reply, channel: "telegram", thread: "tg-1", text: "Noted: dinner with Mei at 7. I will remind you at 6." });
    at(22, "mod.hello.message.counted", { ...env("hello"), count: 2 });
    at(18, "sys.module.deployed", { ...env("supervisor"), name: "budget", image: null });
    at(12, "out.notify", { ...env("memory"), text: "Yesterday's notes are consolidated: 14 facts, 3 people.", channel: "web" });
    const ask = env("main");
    at(6, "out.ask", { ...ask, channel: "web", thread: "web", text: "Should I keep the Friday reminder for the garden watering?", choices: ["Keep it", "Drop it", "Ask me Friday"], ref: ask.id });
    at(2, "mod.hello.message.counted", { ...env("hello"), count: 3 });
  }
}

export const mockBus = new MockBus();

// ---- the gateway ---------------------------------------------------------------------------

export function mockHealth(): Health {
  if (!mockAuthorized()) {
    unauthorized();
    throw new ApiError(401, "a bearer token is required (WEB_TOKEN)");
  }
  return { ok: true, name: MOCK_NAME, channel: "web", version: "0.1.0", events: mockBus.all().length, clients: 1, auth: mockLocked() };
}

export function mockEventsPage(after: number, limit: number): EventsPage {
  return mockBus.page(after, limit);
}

/** How a mock reply arrives: a line of thinking, the text in four pieces, one every STREAM_STEP_MS, then the plan
 *  and the reply. Streamed as the vLLM planner: only a reasoning model's stream carries thinking. */
export const STREAM_STEP_MS = 280;

export const MOCK_BUILD_IT = "Build it";

/** "track my water": Main offers a module, a card with Build it / Not now (services/main/tools/propose.py). */
function mockPropose(text: string, thread: string, cause: string) {
  setTimeout(() => {
    const plan = env("main", cause);
    const card = env("main", cause);
    mockBus.publish("trace.plan", { ...plan, channel: "web", thread, input: text, tools: [{ name: "propose_module", ok: true }], rounds: 1, cost_usd: 0, error: null, latency_ms: STREAM_STEP_MS });
    mockBus.publish("out.ask", {
      ...card,
      channel: "web",
      thread,
      ref: card.id,
      choices: [MOCK_BUILD_IT, "Not now"],
      text: "Nothing tracks that yet. I can grow a module for it.\n\nA new module, water: Tracks the glasses of water you drink and totals them per day\n- one entry holds: glasses and day\n- `today` answers how many glasses so far\nNothing is built until you choose.",
    });
  }, STREAM_STEP_MS);
}

// ---- views kept in chat (services/main/views.py, services/web/views) ------------------------------------------

export const MOCK_SAVE_IT = "Save it";
const num0 = (v: number) => ({ v, s: v.toLocaleString("en-US") });

/** hello's messages by channel as a ring: what "a pie of my messages" draws, and what is kept of it. */
const MOCK_PIE_BLOCK: Json = {
  kind: "chart",
  chart: "pie",
  title: "Messages by channel",
  x: { key: "channel", label: "Channel", format: "text", prefix: "", suffix: "" },
  series: [{ key: "count", label: "Messages", format: "number", prefix: "", suffix: "" }],
  points: [
    ["web", 214],
    ["telegram", 151],
    ["voice", 47],
  ].map(([c, n]) => ({ x: { v: c, s: String(c) }, y: [num0(Number(n))] })),
  total: 3,
  text: "",
  module: "hello",
};

/** The same by channel, this month beside the one before: bars of two series, each with how far it moved. */
const MOCK_COMPARE_BLOCK: Json = {
  kind: "chart",
  chart: "bar",
  title: "By channel · this month vs last month",
  x: { key: "channel", label: "Channel", format: "text", prefix: "", suffix: "" },
  series: [
    { key: "now", label: "This month", format: "number", prefix: "", suffix: "" },
    { key: "before", label: "Last month", format: "number", prefix: "", suffix: "" },
  ],
  points: [
    ["web", 214, 165, "+30%"],
    ["telegram", 151, 188, "-20%"],
    ["voice", 47, null, "new"],
  ].map(([c, a, b, d]) => ({ x: { v: c, s: String(c) }, y: [num0(Number(a)), b === null ? { v: null, s: "—" } : num0(Number(b))], change: { v: null, s: String(d) } })),
  total: 3,
  text: "",
  module: "hello",
};

/** hello's messages as a calendar: a page written for it (`offer_page`), handed the days as they are now. */
const mockPageBlock = (module = ""): Json => ({ kind: "page", title: "Message calendar", html: MOCK_CALENDAR_HTML, data: mockCalendarData(new Date(now())), text: "", module });

type MockKept = KeptViews["views"][number];
const seedKept = (): MockKept[] => [
  { id: "by_channel", name: "By channel", module: "hello", look: "bar", compare: true, range: "month", created: minutesAgo(60 * 26), title: "By channel · this month vs last month", block: { ...MOCK_COMPARE_BLOCK, module: "" } as MockKept["block"], error: null }, // on a page, a block names no module: it is already there
  { id: "beds", name: "Beds watered", module: "garden", look: "table", compare: false, range: null, created: minutesAgo(60 * 24 * 9), title: "Beds watered", block: null, error: "garden is not running: there is no one to ask" },
];
let mockKept: MockKept[] = seedKept();
let mockLayout: { sections: string[]; hidden: string[]; views: string[] } = { sections: [], hidden: [], views: [] }; // rpc.main.layout
const mockOffers = new Map<string, MockKept>(); // a card's id -> the view it offers

/** The kept views as they started: tests that keep or delete one begin from the same place. */
export function resetMockViews(): void {
  mockKept = seedKept();
  mockLayout = { sections: [], hidden: [], views: [] };
  mockOffers.clear();
}

export function mockKeptViews(): KeptViews {
  return { views: mockKept.slice() };
}

/** One kept view over a picked range: the same drawing, titled for that range (a mock module has one answer). */
export function mockKeptView(module: string, id: string, range: ViewRange): MockKept {
  const v = mockKept.find((k) => k.module === module && k.id === id);
  if (!v) throw new ApiError(404, `no kept view ${module}.${id}`);
  if (!v.range) return v;
  const words = range === "all" ? "all time" : v.compare ? `this ${range} vs last ${range}` : `this ${range}`;
  const title = `${v.name} · ${words}`;
  return { ...v, range, title, block: v.block && ({ ...v.block, title } as MockKept["block"]) };
}

export function mockDeleteKeptView(module: string, id: string): DeletedView {
  if (!mockKept.some((v) => v.module === module && v.id === id)) throw new ApiError(404, `no kept view ${module}.${id}`);
  mockKept = mockKept.filter((v) => !(v.module === module && v.id === id));
  return { module, id };
}

/** "save a pie of my messages": Main draws it and asks whether to keep it (services/main/tools/view.py). */
function mockOfferView(text: string, thread: string, cause: string) {
  setTimeout(() => {
    const card = env("main", cause);
    mockBus.publish("trace.plan", { ...env("main", cause), channel: "web", thread, input: text, modules: ["hello"], tools: [{ name: "offer_view", ok: true }], rounds: 1, cost_usd: 0.0012, error: null, latency_ms: STREAM_STEP_MS });
    mockOffers.set(String(card.id), { id: "messages_pie", name: "Messages pie", module: "hello", look: "pie", compare: false, range: null, created: new Date(now()).toISOString(), title: "Messages by channel", block: { ...MOCK_PIE_BLOCK, module: "" } as MockKept["block"], error: null });
    mockBus.publish("out.ask", {
      ...card,
      channel: "web",
      thread,
      ref: card.id,
      choices: [MOCK_SAVE_IT, "Not now"],
      text: 'Web is a bit over half of your messages.\n\nKeep this as "Messages pie"? Then you can ask for it by name, and it stays under Views.',
      blocks: [MOCK_PIE_BLOCK],
    });
  }, STREAM_STEP_MS);
}

/** "connect my GitHub": Main names the connector and a form goes under its reply (services/main/tools/connector.py).
 *  Notion signs in on its own page; anything else here takes a token. */
function mockAddConnector(text: string, thread: string, cause: string) {
  const notion = /notion/i.test(text);
  const connect = notion ? { name: "notion", url: "https://mcp.notion.com/mcp", auth: "oauth" } : { name: "github", url: "https://api.githubcopilot.com/mcp/", auth: "token" };
  setTimeout(() => {
    mockBus.publish("trace.plan", { ...env("main", cause), channel: "web", thread, input: text, modules: [], tools: [{ name: "add_connector", ok: true }], rounds: 2, cost_usd: 0.0031, error: null, latency_ms: STREAM_STEP_MS });
    mockBus.publish("out.say", {
      ...env("main", cause),
      channel: "web",
      thread,
      text: notion ? "The form for Notion is below: sign in on Notion's own page and it is connected." : "The form for GitHub is below. Paste a token there, not here in the chat: it goes straight to where it is kept.",
      blocks: [],
      open: "",
      connect,
    });
  }, STREAM_STEP_MS);
}

/** "a calendar of my messages": no block draws that, so a page is written for it (services/main/tools/page.py). */
function mockOfferPage(text: string, thread: string, cause: string) {
  setTimeout(() => {
    const card = env("main", cause);
    mockBus.publish("trace.plan", { ...env("main", cause), channel: "web", thread, input: text, modules: ["hello"], tools: [{ name: "offer_page", ok: true }], rounds: 1, cost_usd: 0.021, error: null, latency_ms: STREAM_STEP_MS });
    mockOffers.set(String(card.id), { id: "message_calendar", name: "Message calendar", module: "hello", look: "page", compare: false, range: null, created: new Date(now()).toISOString(), title: "Message calendar", block: mockPageBlock() as MockKept["block"], error: null });
    mockBus.publish("out.ask", {
      ...card,
      channel: "web",
      thread,
      ref: card.id,
      choices: [MOCK_SAVE_IT, "Not now"],
      text: 'Your messages by day, as a calendar.\n\nKeep this as "Message calendar"? Then you can ask for it by name, and it stays under Views.',
      blocks: [mockPageBlock("hello")],
    });
  }, STREAM_STEP_MS);
}

/** A tap on that card: Save it keeps the view (it is under Views from then on); anything else leaves it. */
function mockAnswerOffer(ref: string, thread: string, answer: string, cause: string): boolean {
  const offered = mockOffers.get(ref);
  if (!offered) return false;
  mockOffers.delete(ref);
  const saved = answer === MOCK_SAVE_IT && !mockKept.some((v) => v.module === offered.module && v.id === offered.id);
  if (saved) mockKept = [...mockKept, offered];
  setTimeout(() => {
    const text = saved ? `Saved "${offered.name}". Ask me for it by name any time; it is under Views and on ${offered.module}'s page.` : "OK, not saved. Ask me again whenever you want to keep one.";
    mockBus.publish("out.say", { ...env("main", cause), channel: "web", thread, text, blocks: [], open: "" });
  }, STREAM_STEP_MS);
  return true;
}

type Step = { text: string; state: "done" | "failed" | "active" | "pending"; since?: string };

/** The builder's records, as rpc.build.get answers them: every build the mock ran, and any a test puts here. */
export const mockBuilds = new Map<string, Json>();

/** A build after Build it, as Main tells it (services/main/progress.py): round 1 fails a test, round 2 passes. */
function mockBuild(thread: string, cause: string) {
  const buildId = id();
  mockBuilds.set(buildId, { id: buildId, name: "water", status: "building", stage: "coder" });
  const failed = "Round 1: tests failed: 1 failed, 4 passed; test_today_counts: assert 0 == 2 · 1 min";
  const passed = "Round 2: the tests pass (5 passed) · 1 min";
  const after = (at: number): Step[] =>
    ["Save it", "Start it"].map((text, i) => ({ text, state: i < at ? "done" : i === at ? "active" : "pending", since: i === at ? new Date(now()).toISOString() : undefined }));
  const active = (text: string): Step => ({ text, state: "active", since: new Date(now()).toISOString() });
  const frames: { stage: string; round: number; steps: () => Step[] }[] = [
    { stage: "coder", round: 1, steps: () => [active("Round 1 of 6: writing the module"), ...after(-1)] },
    { stage: "verify", round: 1, steps: () => [active("Round 1 of 6: building it and running its tests"), ...after(-1)] },
    { stage: "coder", round: 2, steps: () => [{ text: failed, state: "failed" }, active("Round 2 of 6: fixing what failed"), ...after(-1)] },
    { stage: "verify", round: 2, steps: () => [{ text: failed, state: "failed" }, active("Round 2 of 6: building it and running its tests"), ...after(-1)] },
    { stage: "promote", round: 2, steps: () => [{ text: failed, state: "failed" }, { text: passed, state: "done" }, ...after(0)] },
    { stage: "deploy", round: 2, steps: () => [{ text: failed, state: "failed" }, { text: passed, state: "done" }, ...after(1)] },
  ];
  const progress = (seq: number, title: string, state: string, steps: Step[], stageCause: string) => {
    const text = [title, ...steps.map((s) => `${{ done: "✅", failed: "❌", active: "⏳", pending: "▫️" }[s.state]} ${s.text}`)].join("\n");
    mockBus.publish("out.progress", { ...env("main", stageCause), channel: "web", thread, ref: buildId, seq, title, state, steps, text });
  };
  mockBus.publish("out.say", { ...env("main", cause), channel: "web", thread, text: "Building water. I'll tell you here when it's ready." });
  mockBus.publish("build.started", { ...env("builder", cause), build_id: buildId, name: "water", coder: "mycelium", mode: "new", channel: "web", thread, max_rounds: 6 });
  frames.forEach((f, i) => {
    setTimeout(() => {
      const stage = env("builder", cause);
      mockBus.publish("build.stage", { ...stage, build_id: buildId, name: "water", coder: "mycelium", mode: "new", channel: "web", thread, stage: f.stage, round: f.round, max_rounds: 6, seq: i + 1, since: stage.ts });
      progress(i + 1, "Building water", "running", f.steps(), String(stage.id));
    }, STREAM_STEP_MS * 2 * (i + 1));
  });
  setTimeout(() => {
    const done = env("builder", cause);
    mockBus.publish("build.done", { ...done, build_id: buildId, name: "water", coder: "mycelium", mode: "new", channel: "web", thread, version: "0.1.0", rounds: 2, seconds: 140 });
    mockBuilds.set(buildId, { id: buildId, name: "water", status: "done", stage: null, version: "0.1.0", finished: done.ts });
    mockBus.publish("out.say", { ...env("main", String(done.id)), channel: "web", thread, text: "water is built and running (version 0.1.0). Ask me about it any time." });
    progress(frames.length + 1, "Built water v0.1.0", "done", [{ text: failed, state: "failed" }, { text: passed, state: "done" }, { text: "Save it", state: "done" }, { text: "Start it", state: "done" }], String(done.id));
  }, STREAM_STEP_MS * 2 * (frames.length + 1));
}

// ---- what Main shows under a reply (services/main/blocks.py), for a question about spending or water ----------

const money = (n: number) => ({ v: n, s: `NT$${n.toLocaleString("en-US")}` });
const day = (iso: string) => ({ v: iso, s: new Date(`${iso}T00:00:00`).toLocaleDateString("en-US", { month: "short", day: "numeric" }) });
const txt = (s: string) => ({ v: s, s });
const col = (key: string, label: string, format: string, prefix = "") => ({ key, label, format, prefix, suffix: "" });

export const MOCK_SPENDING_BLOCKS: Json[] = [
  { kind: "stats", title: "This week", stats: [{ label: "Total", value: money(3420) }, { label: "Entries", value: { v: 6, s: "6" } }, { label: "Biggest day", value: txt("Oct 31") }], text: "" },
  {
    kind: "chart",
    chart: "bar",
    title: "By category",
    x: col("category", "Category", "text"),
    series: [col("total", "Total", "money", "NT$")],
    points: [
      ["food", 1820],
      ["coffee", 740],
      ["transport", 520],
      ["other", 340],
    ].map(([c, n]) => ({ x: txt(String(c)), y: [money(Number(n))] })),
    total: 4,
    text: "",
  },
  {
    kind: "table",
    title: "Entries",
    columns: [col("day", "Day", "date"), col("description", "What", "text"), col("category", "Category", "text"), col("amount", "Amount", "money", "NT$")],
    rows: [
      ["2026-11-02", "dinner", "food", 350],
      ["2026-11-02", "groceries", "food", 470],
      ["2026-11-01", "latte", "coffee", 85],
      ["2026-10-31", "taxi", "transport", 520],
      ["2026-10-31", "hotpot", "food", 460],
      ["2026-10-30", "haircut", "other", 240],
    ].map(([d, w, c, a]) => [day(String(d)), txt(String(w)), txt(String(c)), money(Number(a))]),
    total: 6,
    text: "",
  },
];

/** How the spending splits: one whole's parts (the tail as Other), then the months with their categories stacked. */
export const MOCK_SPLIT_BLOCKS: Json[] = [
  {
    kind: "chart",
    chart: "share",
    title: "Where it went",
    x: col("category", "Category", "text"),
    series: [col("total", "Total", "money", "NT$")],
    points: [
      ...[
        ["food", 1820],
        ["coffee", 740],
        ["transport", 520],
        ["books", 210],
        ["gifts", 90],
      ].map(([c, n]) => ({ x: txt(String(c)), y: [money(Number(n))] })),
      { x: { v: null, s: "Other" }, y: [money(40)], other: true }, // the tail, folded: no part of the data
    ],
    total: 8,
    text: "",
  },
  {
    kind: "chart",
    chart: "stacked",
    title: "By month",
    x: col("month", "Month", "text"),
    series: [col("food", "Food", "money", "NT$"), col("coffee", "Coffee", "money", "NT$"), col("transport", "Transport", "money", "NT$")],
    points: [
      ["October", 5200, 1900, 1400],
      ["September", 4300, 2100, 800],
      ["November", 1820, 740, 520],
    ].map(([m, f, c, t]) => ({ x: txt(String(m)), y: [money(Number(f)), money(Number(c)), money(Number(t))], total: money(Number(f) + Number(c) + Number(t)) })),
    total: 3,
    text: "",
  },
];

export const MOCK_WATER_BLOCKS: Json[] = [
  { kind: "meter", title: "", label: "Water today", value: { v: 1500, s: "1,500 ml" }, max: { v: 2000, s: "2,000 ml" }, text: "" },
  {
    kind: "chart",
    chart: "area",
    title: "Water, last 7 days",
    x: col("day", "Day", "date"),
    series: [{ key: "ml", label: "Water", format: "number", prefix: "", suffix: " ml" }],
    points: [1800, 2100, 1200, 2000, 900, 1700, 1500].map((ml, i) => ({ x: day(`2026-11-0${i + 1}`), y: [{ v: ml, s: `${ml.toLocaleString("en-US")} ml` }] })),
    total: 7,
    text: "",
  },
];

/** A module's page (GET /modules/{name}/views): hello declares its views; the others are not running. */
export function mockModuleViews(name: string, range: ViewRange | null = null): ModuleViews {
  if (name !== "hello") return { name, running: false, declared: false, views: [] };
  const n = (v: number) => ({ v, s: v.toLocaleString("en-US") });
  const over = range ?? "month"; // the view's own
  const [words, sent, days] = { week: ["this week", 96, 5], month: ["this month", 386, 11], year: ["this year", 3870, 214], all: ["all time", 5204, 301] }[over] as [string, number, number];
  return {
    name,
    running: true,
    declared: true,
    views: [
      { kept: false, id: "today", title: "Messages", request: "stats", error: null, range: null, block: { kind: "stats", title: "Messages", stats: [{ label: "Today", value: n(14) }, { label: "In all", value: n(412) }], text: "", module: "" } },
      {
        kept: false,
        id: "week",
        title: "Last 7 days",
        request: "stats",
        error: null,
        range: null,
        block: {
          kind: "chart",
          chart: "line",
          title: "Last 7 days",
          x: { key: "day", label: "Day", format: "date", prefix: "", suffix: "" },
          series: [{ key: "count", label: "Messages", format: "number", prefix: "", suffix: "" }],
          points: [9, 31, 12, 18, 25, 7, 14].map((c, i) => ({ x: day(`2026-11-0${i + 1}`), y: [n(c)], other: false })),
          total: 7,
          text: "",
          module: "",
        },
      },
      {
        kept: false,
        id: "sent",
        title: `Sent · ${words}`,
        request: "stats",
        error: null,
        range: over,
        block: { kind: "stats", title: `Sent · ${words}`, stats: [{ label: "Messages", value: n(sent) }, { label: "Days with one", value: n(days) }], text: "", module: "" },
      },
      { kept: false, id: "senders", title: "By channel", request: "senders", error: "hello.senders did not answer (TimeoutError)", range: null, block: null },
      // after its own, the views kept for it in chat
      ...mockKept.filter((v) => v.module === name && v.block).map((v) => ({ id: v.id, title: v.title, request: "stats", error: null, range: v.range, kept: true, block: v.block })),
    ],
  };
}

/** A turn: what you said lands now, the reply is written in pieces, then the plan and the reply land whole. */
// Files attached in mock mode: kept in memory for the page's life, so the thread can show them again.
const mockUploads = new Map<string, Blob>();

/** What the gateway's upload route answers: what the file is, by its type here (the gateway reads its bytes). */
export function mockUpload(file: File): Attachment {
  const office = file.type.includes("officedocument");
  const kind = file.type.startsWith("image/") ? "image" : file.type === "application/pdf" ? "pdf" : office ? "office" : "text";
  if (kind === "text" && file.type && !/^text\/|json|xml|csv|yaml|markdown/.test(file.type))
    throw new ApiError(422, "only a picture (PNG, JPEG, GIF, WebP), a PDF, an Excel, Word or PowerPoint file, or a text file can be attached");
  const a: Attachment = {
    id: (++ids).toString(16).padStart(32, "0"),
    name: file.name || "file",
    kind,
    media_type: kind === "text" ? "text/plain" : file.type,
    size: file.size || 1,
  };
  mockUploads.set(a.id, file);
  return a;
}

export function mockForgetUpload(id: string): void {
  mockUploads.delete(id);
}

export function mockUploaded(id: string): Blob {
  const file = mockUploads.get(id);
  if (!file) throw new ApiError(404, "that file is not here any more");
  return file;
}

export function mockSendChat(text: string, thread: string, attachments: Attachment[] = []): Sent {
  const said = env("web");
  const cause = String(said.id);
  mockBus.publish("sense.chat", { ...said, channel: "web", thread, text, ...(attachments.length ? { attachments } : {}) });
  if (/\btrack\b/i.test(text)) {
    mockPropose(text, thread, cause);
    return { ok: true, id: cause, thread };
  }
  if (/\b(connect|hook up)\b/i.test(text)) {
    mockAddConnector(text, thread, cause);
    return { ok: true, id: cause, thread };
  }
  if (/\b(calendar|heat ?map)\b/i.test(text)) {
    mockOfferPage(text, thread, cause);
    return { ok: true, id: cause, thread };
  }
  if (/\b(pie|donut)\b/i.test(text)) {
    mockOfferView(text, thread, cause);
    return { ok: true, id: cause, thread };
  }
  const opens = /^\s*(open|pull up|bring up)\b.*\bhello\b/i.test(text) ? "hello" : null; // Main's `open_module`
  const asksForModules = !opens && /running|alive|module/i.test(text);
  const shows = /\bsplit\b/i.test(text) ? "split" : /\bspen[dt]|expense|money/i.test(text) ? "spending" : /\bwater\b/i.test(text) ? "water" : null;
  const answer = opens
    ? "hello is open beside the chat."
    : shows === "split"
      ? "Food is a bit over half of it; October was the heavy month."
      : shows === "spending"
        ? "Food was most of it this week, mostly two dinners and groceries."
      : shows === "water"
        ? "500 ml to go today; Nov 5 was your low day."
        : asksForModules
          ? "Right now:\n- **hello** is running and counting messages\n- **budget** is still building\n- **garden** is paused"
          : attachments.length
            ? `I can see ${attachments.map((a) => a.name).join(" and ")}.`
            : `Noted: “${text.slice(0, 80)}”. I remember it for you.`;
  const request = id();
  const words = answer.split(" ");
  const pieces = [0, 1, 2, 3].map((i) => words.slice(Math.ceil((words.length * i) / 4), Math.ceil((words.length * (i + 1)) / 4)).join(" "));
  const thinking = asksForModules
    ? `${MOCK_NAME} asks what is running. The module list is in my context.`
    : `${MOCK_NAME} states a fact. Worth keeping.`;
  // before it thinks about the reply, what it does to find it: a step as it starts, and again when it ends
  const doing = asksForModules ? "Asking the supervisor: list" : "Looking in memory";
  setTimeout(() => mockBus.step({ cause, seq: 1, tool: "recall", text: doing, state: "running" }), STREAM_STEP_MS / 8);
  setTimeout(() => mockBus.step({ cause, seq: 1, tool: "recall", text: doing, state: "done" }), STREAM_STEP_MS / 3);
  setTimeout(() => {
    mockBus.stream({ cause, request, slot: "planner", provider: "vllm", seq: 1, text: "", thinking, done: false });
  }, STREAM_STEP_MS / 2);
  pieces.forEach((piece, i) => {
    setTimeout(() => {
      mockBus.stream({ cause, request, slot: "planner", provider: "vllm", seq: i + 2, text: (i ? " " : "") + piece, thinking: "", done: false });
    }, STREAM_STEP_MS * (i + 1));
  });
  setTimeout(() => {
    mockBus.stream({ cause, request, slot: "planner", provider: "vllm", seq: 6, text: "", thinking: "", done: true });
    const reply = env("main", cause);
    mockBus.publish("trace.plan", {
      ...env("main", cause),
      channel: "web",
      thread,
      input: text,
      modules: shows ? [shows] : asksForModules ? ["hello"] : [],
      tools: opens
        ? [{ name: "open_module", ok: true }]
        : shows
          ? [{ name: "ask_module", ok: true }, { name: "show", ok: true }]
          : asksForModules
            ? [{ name: "sys.list", ok: true }]
            : [],
      cost_usd: 0.0018,
      rounds: 1,
      reply_id: reply.id,
      error: null,
      latency_ms: STREAM_STEP_MS * 5,
    });
    const blocks = shows === "split" ? MOCK_SPLIT_BLOCKS : shows === "spending" ? MOCK_SPENDING_BLOCKS : shows === "water" ? MOCK_WATER_BLOCKS : [];
    mockBus.publish("out.say", { ...reply, channel: "web", thread, text: answer, blocks, open: opens ?? "" });
  }, STREAM_STEP_MS * 5);
  return { ok: true, id: cause, thread };
}

export function mockFeedback(ref: string, thread: string, fields: { answer?: string; vote?: number }): Sent {
  const e = env("web");
  mockBus.publish("sense.feedback", { ...e, channel: "web", thread, ref, ...fields });
  if (fields.answer && mockAnswerOffer(ref, thread, fields.answer, String(e.id))) return { ok: true, id: String(e.id), thread };
  if (fields.answer === MOCK_BUILD_IT) mockBuild(thread, String(e.id));
  return { ok: true, id: String(e.id), thread };
}

// ---- the supervisor and the model gateway ----------------------------------------------------

const manifest = (name: string, purpose: string, need: string, more: Partial<ModuleRow["manifest"]> = {}): ModuleRow["manifest"] => ({
  name,
  version: "0.1.0",
  purpose,
  need,
  subscribes: ["sense.chat"],
  emits: ["message.counted"],
  requests: ["stats"],
  hooks: { interval_seconds: [] },
  permissions: { network: false, actuation: false },
  resources: { memory_mb: 128, cpus: 0.5 },
  ...more,
});

// hello is hand-written (modules/hello); the others the builder grew, so they can be deleted
const MOCK_GROWN = ["budget", "garden"];
const mockDeleted = new Set<string>();
const mockHalfDeleted = new Set<string>(); // its row gone, its folder not: a deletion that stopped at git

/** Every module back: tests that delete one start from the same place. */
export function resetMockModules(): void {
  mockDeleted.clear();
  mockHalfDeleted.clear();
}

/** A deletion that stopped halfway: the supervisor dropped the module's row, its folder is still in grown/. */
export function mockHalfDelete(name: string): void {
  mockHalfDeleted.add(name);
}

/** rpc.build.remove, as the builder answers it: a module being built or a hand-written one is refused. */
function mockRemove(name: string): Reply {
  const m = mockModules().find((x) => x.name === name && !mockDeleted.has(name));
  if (!m) return { ok: false, error: `there is no module '${name}' to delete` };
  if (!MOCK_GROWN.includes(name)) {
    return { ok: false, error: `${name} is hand-written (modules/${name}): only a module the builder grew can be deleted here` };
  }
  if (m.status === "building") return { ok: false, error: `'${name}' is being built (mock-b1); delete it once that build has ended` };
  mockDeleted.add(name);
  mockHalfDeleted.delete(name);
  const label = `v${m.version}-removed-20261108T020000Z`;
  const data = `mycelium-data-${name}-${label}`;
  setTimeout(() => mockBus.publish("sys.module.removed", { ...env("supervisor"), name, data }), 300);
  return { ok: true, name, version: m.version, data, commit: "a1b2c3d4e5f6", tag: `${name}-${label}` };
}

export function mockModules(): ModuleRow[] {
  return [
    {
      name: "hello",
      version: "0.1.0",
      status: "running",
      image: "mycelium/mod-hello:dev",
      container: "running",
      manifest: manifest("hello", "Counts every message it sees and says hello back when asked.", "The example module: proves the bus, the manifest and the supervisor end to end."),
    },
    {
      name: "budget",
      version: "0.2.0",
      status: "building",
      image: null,
      container: null,
      manifest: manifest("budget", "Keeps a running total of what you log as spent and answers how the month looks.", "Hansen logs spending in chat; nobody adds it up.", {
        subscribes: ["sense.chat", "brain.observe"],
        emits: ["total.updated", "limit.near"],
        requests: ["month", "add", "health"], // grown modules declare health too, as expenses does
        hooks: { interval_seconds: [86400] },
      }),
    },
    {
      name: "garden",
      version: "0.1.0",
      status: "stopped",
      image: "mycelium/mod-garden:dev",
      container: "exited",
      manifest: manifest("garden", "Waters the balcony on a schedule and tells you when the tank is low.", "The plants died twice in August.", {
        subscribes: ["sense.iot"],
        emits: ["watered", "tank.low"],
        requests: ["status", "water"],
        hooks: { interval_seconds: [21600] },
        permissions: { network: true, actuation: true },
      }),
    },
  ];
}

// The gateway's config as a local stack would load it. Settings writes to it (rpc.llm.config.set), so it is
// state: built lazily, put back by resetMockGateway.
function seedConfig(): ConfigReply {
  const p = (kind: string, model: string, key: [string | null, "ok" | "missing" | "not-needed"], max: number, price: [number, number] = [0, 0], endpoint: string | null = null) => ({
    kind,
    model,
    endpoint,
    key_env: key[0],
    key_state: key[1],
    key_source: key[1] === "ok" ? ("env" as const) : null,
    max_tokens: max,
    price_in_per_m: price[0],
    price_out_per_m: price[1],
    price_known: true,
    seed_model: model,
  });
  const vllm = (max: number) => p("vllm", "/model", [null, "not-needed"], max, [0, 0], "http://192.168.0.107:8000/v1");
  return {
    ok: true,
    budget_usd_month: 20,
    slots: {
      planner: {
        task: "complete",
        active: "claude",
        shadow: "vllm",
        seed_active: "claude",
        locked: null,
        providers: {
          claude: p("claude", "claude-sonnet-5-5", ["ANTHROPIC_API_KEY", "ok"], 2048, [2, 10]),
          vllm: vllm(2048),
          openai: p("openai", "gpt-5-mini", ["OPENAI_API_KEY", "missing"], 2048, [0.25, 2], "https://api.openai.com/v1"),
        },
      },
      consolidate: {
        task: "complete",
        active: "vllm",
        shadow: null,
        seed_active: "vllm",
        locked: null,
        providers: { vllm: vllm(4096), claude: p("claude", "claude-haiku-5-5", ["ANTHROPIC_API_KEY", "ok"], 4096, [0.1, 0.5]) },
      },
      embed: {
        task: "embed",
        active: "tei",
        shadow: null,
        seed_active: "tei",
        locked: "memory's vectors all come from one model, so this slot is not changed here: set EMBED_PROVIDER or providers.yaml and restart",
        providers: { tei: p("tei", "BAAI/bge-m3", [null, "not-needed"], 0, [0, 0], "http://192.168.0.107:8101/v1") },
      },
    },
  };
}

// Keys typed on the settings page: which env names, never a value (the mock keeps none).
const mockKeys = new Set<string>();

/** No key set from the settings page: tests that set one start from the same place. */
export function resetMockKeys(): void {
  mockKeys.clear();
}

let mockGateway: ConfigReply | null = null;

function gatewayState(): ConfigReply {
  return (mockGateway ??= seedConfig());
}

/** What rpc.llm.config answers: the choices made so far, with the keys set on the settings page over them. */
export function mockConfig(): ConfigReply {
  const config = structuredClone(gatewayState());
  for (const slot of Object.values(config.slots)) {
    for (const p of Object.values(slot.providers)) {
      if (p.key_env && mockKeys.has(p.key_env)) Object.assign(p, { key_state: "ok", key_source: "settings" });
    }
  }
  return config;
}

export function resetMockGateway(): void {
  mockGateway = null;
}

// What each vendor would list. The last Claude one has no known price, like a model newer than the gateway's table.
const MOCK_MODELS: Record<string, ModelInfo[]> = {
  claude: [
    { id: "claude-fable-5-2", name: "Claude Fable 5.2", created: "2026-10-14T00:00:00Z", context: 1_000_000, price_in_per_m: 8, price_out_per_m: 40 },
    { id: "claude-opus-5-5", name: "Claude Opus 5.5", created: "2026-09-02T00:00:00Z", context: 1_000_000, price_in_per_m: 4, price_out_per_m: 20 },
    { id: "claude-sonnet-5-5", name: "Claude Sonnet 5.5", created: "2026-09-02T00:00:00Z", context: 1_000_000, price_in_per_m: 2, price_out_per_m: 10 },
    { id: "claude-haiku-5-5", name: "Claude Haiku 5.5", created: "2026-09-02T00:00:00Z", context: 1_000_000, price_in_per_m: 0.1, price_out_per_m: 0.5 },
    { id: "claude-opus-5", name: "Claude Opus 5", created: "2026-05-20T00:00:00Z", context: 1_000_000, price_in_per_m: 5, price_out_per_m: 25 },
    { id: "claude-sonnet-5", name: "Claude Sonnet 5", created: "2026-05-20T00:00:00Z", context: 1_000_000, price_in_per_m: 2, price_out_per_m: 10 },
    { id: "claude-preview-x", name: "Claude Preview", created: null, context: null, price_in_per_m: null, price_out_per_m: null },
  ],
  vllm: [{ id: "/model", name: null, created: null, context: 32768, price_in_per_m: 0, price_out_per_m: 0 }],
};

function mockModels(payload: Json): Reply {
  const slot = mockConfig().slots[String(payload.slot)];
  const provider = slot?.providers[String(payload.provider)];
  if (!slot || !provider) return { ok: false, error: `slot '${String(payload.slot)}' has no provider '${String(payload.provider)}'` };
  if (provider.key_state === "missing") return { ok: false, error: `provider '${String(payload.provider)}' has no API key` };
  const listed = slot.task === "embed" ? undefined : MOCK_MODELS[provider.kind];
  const reply: ModelsReply = {
    ok: true,
    slot: String(payload.slot),
    provider: String(payload.provider),
    current: provider.model,
    models: listed ?? [{ id: provider.model, name: null, created: null, context: null, price_in_per_m: null, price_out_per_m: null }],
    listed: listed !== undefined,
  };
  return reply;
}

function mockSetConfig(payload: Json): Reply {
  const slot = gatewayState().slots[String(payload.slot)];
  if (!slot) return { ok: false, error: `unknown slot '${String(payload.slot)}'` };
  if (slot.locked) return { ok: false, error: slot.locked };
  const active = typeof payload.active === "string" ? payload.active : null;
  const name = typeof payload.provider === "string" ? payload.provider : null;
  for (const n of [active, name]) if (n !== null && !slot.providers[n]) return { ok: false, error: `slot '${String(payload.slot)}' has no provider '${n}'` };
  if (active !== null && active === slot.shadow) return { ok: false, error: `'${active}' shadows this slot; a provider cannot be both` };
  if (name !== null && typeof payload.model === "string") {
    const p = slot.providers[name];
    const listed = MOCK_MODELS[p.kind]?.find((m) => m.id === payload.model);
    p.model = payload.model;
    p.price_known = listed?.price_in_per_m != null;
    p.price_in_per_m = listed?.price_in_per_m ?? 0;
    p.price_out_per_m = listed?.price_out_per_m ?? 0;
  }
  if (active !== null) slot.active = active;
  return mockConfig();
}

function mockKeyStatus(name: string): KeyStatus {
  const p = Object.values(mockConfig().slots)
    .flatMap((s) => Object.values(s.providers))
    .find((x) => x.key_env === name);
  if (!p) throw new ApiError(404, `no provider in providers.yaml reads ${name}`);
  return { ok: true, env: name, state: p.key_state, source: p.key_source };
}

/** PUT /api/v1/keys/{env}, as the web gateway answers it. */
export function mockSetKey(name: string, value: string): KeyStatus {
  mockKeyStatus(name); // an unknown name is a 404 before anything is kept
  const key = value.trim(); // the same refusals as mycelium_sdk.keys.clean_key
  if (!key) throw new ApiError(422, "the key is empty");
  if (key.length > 512) throw new ApiError(422, "the key is longer than 512 characters");
  if (!/^[\x21-\x7e]+$/.test(key)) throw new ApiError(422, "the key has a space, a line break or a character no API key has");
  mockKeys.add(name);
  return mockKeyStatus(name);
}

/** DELETE /api/v1/keys/{env}. */
export function mockRemoveKey(name: string): KeyStatus {
  if (!mockKeys.delete(name)) throw new ApiError(404, `${name} was not set from the settings page`);
  return mockKeyStatus(name);
}

export function mockUsage(): UsageReply {
  return { ok: true, month: "2026-10", usd: 4.37, calls: 212, input_tokens: 812_400, output_tokens: 96_300, budget_usd_month: 20 };
}

// The builder's coders as a local stack without a GPU box would list them; the default is chosen here.
const MOCK_CODERS = [
  { name: "mycelium", description: "Ours: writes the module file by file through the gateway's coder slot, on whichever model it has", ready: true, reason: null },
  { name: "opencode", description: "OpenCode in a container of its own, on the coder model (Settings → Models), now vllm (/model)", ready: true, reason: null },
  { name: "codex", description: "OpenAI's Codex CLI in a container of its own, on the coder model when it has the Responses API, now vllm (/model)", ready: true, reason: null },
  { name: "aider", description: "Aider in a container of its own, on the coder model (Settings → Models), now vllm (/model)", ready: true, reason: null },
  {
    name: "claude_code",
    description: "Claude Code in a container of its own, on the coder model when that is Claude",
    ready: false,
    reason: "Claude Code runs on Claude only, and the coder model is vllm (/model): change it in Settings → Models",
  },
];
let mockDefaultCoder = "mycelium";

/** The default back to BUILDER_CODER: tests that choose one start from the same place. */
export function resetMockCoders(): void {
  mockDefaultCoder = "mycelium";
}

export function mockCoders(): CoderList {
  return { ok: true, default: mockDefaultCoder, seed: "mycelium", coders: MOCK_CODERS };
}

/** Any rpc subject, answered the way its service would. */
export function mockRpc(subject: string, payload: Json): Reply {
  switch (true) {
    case subject === "rpc.sys.list": {
      const modules = mockModules().filter((m) => !mockDeleted.has(m.name) && !mockHalfDeleted.has(m.name));
      const folders = [...modules.map((m) => m.name), ...mockHalfDeleted];
      return { ok: true, modules, folders, grown: folders.filter((n) => MOCK_GROWN.includes(n)) } satisfies ListReply;
    }
    case subject === "rpc.main.layout":
      return { ok: true, ...mockLayout };
    case subject === "rpc.main.layout.set": {
      const p = payload as Partial<typeof mockLayout>;
      mockLayout = { ...mockLayout, ...p }; // the lists given; the others stay
      return { ok: true, ...mockLayout };
    }
    case subject === "rpc.sys.health":
      return { ok: true, modules: { hello: { ok: true, status: "ok" }, garden: { ok: false, status: "exited" } } };
    case subject === "rpc.sys.logs":
      return { ok: true, name: String(payload.name), logs: `[hello] subscribed sense.chat\n[hello] counted 3 messages\n[hello] health ok` };
    case subject === "rpc.sys.deploy" || subject === "rpc.sys.stop": {
      const action = subject.endsWith("deploy") ? "deployed" : "stopped";
      setTimeout(() => mockBus.publish(`sys.module.${action}`, { ...env("supervisor"), name: String(payload.name) }), 300);
      return { ok: true };
    }
    case subject === "rpc.llm.config":
      return mockConfig();
    case subject === "rpc.llm.config.set":
      return mockSetConfig(payload);
    case subject === "rpc.llm.models":
      return mockModels(payload);
    case subject === "rpc.llm.usage":
      return mockUsage();
    case subject === "rpc.build.coders":
      return mockCoders();
    case subject === "rpc.build.get": {
      const build = mockBuilds.get(String(payload.build_id ?? ""));
      return build ? { ok: true, ...build } : { ok: false, error: `no build '${String(payload.build_id)}'` };
    }
    case subject === "rpc.build.remove":
      return mockRemove(String(payload.name ?? ""));
    case subject === "rpc.build.default": {
      const coder = String(payload.coder ?? "");
      if (!MOCK_CODERS.some((c) => c.name === coder)) return { ok: false, error: `no coder '${coder}'; one of ${MOCK_CODERS.map((c) => c.name).join(", ")}` };
      const previous = mockDefaultCoder;
      mockDefaultCoder = coder;
      if (coder !== previous) setTimeout(() => mockBus.publish("build.coder", { ...env("builder"), coder, previous, seed: "mycelium" }), 300);
      return mockCoders();
    }
    case subject.startsWith("rpc.memory."):
      return mockMemory(subject, payload, now());
    case subject.startsWith("rpc.mod."): {
      const [, , name, action] = subject.split(".");
      if (action === "health") return { ok: true, status: "ok" };
      if (action === "stats") return { ok: true, name, counted: 3, since: minutesAgo(58) };
      return { ok: true, name, action, echo: payload };
    }
    default:
      return { ok: false, error: `no responder for ${subject}` };
  }
}
