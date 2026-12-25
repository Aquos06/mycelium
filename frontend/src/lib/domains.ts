// Colour means a place on the bus (design system, 01 Color): six domain hues map one-to-one to subject
// prefixes and are the only accents. A mark's colour is data (the subject decides it), not a class name, so
// each domain names its token here as a CSS variable: app/globals.css gives it its value, by day and by night.
//
// Also the reading of an event for the timeline: one plain sentence about what happened, the way you
// would say it (replied this, remembered that, asked the planner model). The machine's side (subject,
// payload, numbers) is `meta`, shown only when the timeline is in raw mode.

import type { BusEvent, Domain, Json } from "@/lib/schemas";

const hue = (token: string) => ({ c: `var(--color-${token})`, soft: `var(--color-${token}-soft)` });

export const DOMAIN: Record<Domain, { c: string; soft: string; name: string }> = {
  sense: { ...hue("sense"), name: "Sense" },
  brain: { ...hue("brain"), name: "Brain" },
  mod: { ...hue("moss"), name: "Module" },
  build: { ...hue("build"), name: "Build" },
  sys: { ...hue("sys"), name: "System" },
  out: { ...hue("out"), name: "Out" },
  trace: { ...hue("brain"), name: "Trace" },
  rpc: { ...hue("rpc"), name: "Request" },
};

export function domainOf(subject: string): Domain {
  const head = subject.split(".")[0];
  return (head in DOMAIN ? head : "sys") as Domain;
}

const str = (v: unknown, max = 140): string => {
  const s = typeof v === "string" ? v : v === undefined || v === null ? "" : JSON.stringify(v);
  return s.length > max ? s.slice(0, max - 1) + "…" : s;
};

const num = (v: unknown): number => (typeof v === "number" ? v : 0);
const money = (usd: unknown) => (typeof usd === "number" && usd > 0 ? `$${usd.toFixed(4)}` : "free");
const quote = (t: unknown) => `“${str(t, 110)}”`;

/** The compact payload: the envelope fields dropped, the rest as one short JSON line. */
export function payload(data: Json, max = 120): string {
  const rest: Json = {};
  for (const [k, v] of Object.entries(data)) if (!["id", "ts", "source", "cause", "hops"].includes(k)) rest[k] = v;
  return str(rest, max);
}

/** What a tool call was, in words, for the plan's sentence. */
const TOOL_WORDS: Record<string, string> = {
  "memory.remember": "remembered it",
  "memory.recall": "looked things up",
  "memory.lookup": "looked something up",
  "sys.list": "checked the modules",
  "sys.health": "checked the modules' health",
  ask: "asked you",
  stay_quiet: "stayed quiet",
};
const toolWords = (name: string) => TOOL_WORDS[name] ?? (name.startsWith("mod.") ? `asked ${name.split(".")[1]}` : `used ${name}`);

/** A few scalar fields of a module event, in words: "count 13 · day 2026-10-26". */
function figures(data: Json, max = 2): string {
  const out: string[] = [];
  for (const [k, v] of Object.entries(data)) {
    if (["id", "ts", "source", "cause", "hops", "channel", "thread"].includes(k)) continue;
    if (typeof v === "number" || typeof v === "boolean" || (typeof v === "string" && v.length <= 24)) out.push(`${k} ${v}`);
    if (out.length === max) break;
  }
  return out.join(" · ");
}

/** True for a sweep that found nothing to do: shown only in raw mode, or the timeline is all of them. */
export function isNoise(e: BusEvent): boolean {
  const d = e.data;
  switch (e.subject) {
    case "trace.embed":
      return num(d.embedded) === 0;
    case "trace.decide":
      return num(d.scored) === 0;
    case "trace.consolidate":
      return d.ok !== false && !num(d.facts);
    case "trace.llm":
      return typeof d.op === "string" && d.op !== "complete"; // the embed and decide sweeps have their own rows
    case "out.progress":
      return true; // the chat's card for a build: the build.* rows say the same
    default:
      return false;
  }
}

export interface Reading {
  text: string; // what happened, in words
  meta: string; // the machine's side: subject, source, numbers
}

/** A wake of Main's own, in words: what it told, held and dropped; a reminder, what it said. */
function readWake(d: Record<string, unknown>): string {
  const items = Array.isArray(d.items) ? (d.items as Record<string, unknown>[]) : [];
  if (d.reason === "reminder") return `Reminded you: ${str(items[0]?.text)}`;
  if (d.reason === "checkin") {
    const verdict = String(items[0]?.verdict ?? "");
    if (verdict === "sent") return `Checked in: ${str(items[0]?.text)}`;
    if (verdict === "dropped: nothing worth saying") return `Checked in and stayed quiet: ${str(items[0]?.text)}`;
    return `Skipped ${str(items[0]?.text) || "a check-in"} (${verdict.split(": ").pop() || verdict})`;
  }
  const told = items.filter((i) => i.verdict === "sent").length;
  const held = items.filter((i) => String(i.verdict ?? "").startsWith("held")).length;
  const dropped = items.length - told - held;
  const parts = [told && `told you ${told}`, held && `held ${held}`, dropped && `dropped ${dropped}`].filter(Boolean);
  return `Looked around: ${parts.join(", ") || "nothing to say"}`;
}

/** One event as a timeline row reads it. `raw` shows the subject and payload instead of the words. */
export function read(e: BusEvent, raw = false): Reading {
  const d = e.data;
  const source = str(d.source ?? d.channel ?? "", 20);
  if (raw) return { text: e.subject, meta: `${payload(d)}${source ? ` · ${source}` : ""}` };
  const sub = e.subject;
  const parts = sub.split(".");
  const on = d.channel && d.channel !== "web" ? ` on ${str(d.channel, 20)}` : "";
  switch (true) {
    case sub === "sense.chat":
      return { text: `You said ${quote(d.text)}${on}`, meta: `sense.chat · ${source}` };
    case sub === "sense.feedback":
      return {
        text: d.answer ? `You answered ${quote(d.answer)}` : d.vote === 1 ? "You gave a thumbs up" : "You gave a thumbs down",
        meta: `sense.feedback · ${source}`,
      };
    case sub.startsWith("sense."):
      return { text: `Noticed ${str(d.text ?? d.summary ?? payload(d))}`, meta: `${sub} · ${source}` };
    case sub === "out.say":
      return { text: `Replied ${quote(d.text)}${on}`, meta: `out.say · ${str(d.channel, 20)}` };
    case sub === "out.ask":
      return { text: `Asked you ${quote(d.text)}`, meta: `out.ask · ${(d.choices as string[] | undefined)?.join(" / ") ?? ""}` };
    case sub === "out.notify":
      return { text: `Told you ${quote(d.text)}`, meta: `out.notify · ${source}` };
    case sub === "trace.plan": {
      const tools = (d.tools as { name: string }[] | undefined)?.map((t) => toolWords(t.name)) ?? [];
      const planned = d.checkin ? `Looked in for the ${str(d.checkin)} check-in` : "Planned a reply";
      const text = d.error ? `Could not answer: ${str(d.error, 90)}` : tools.length ? `${planned} and ${tools.join(", ")}` : planned;
      return {
        text,
        meta: `trace.plan · ${d.rounds ?? 0} round${d.rounds === 1 ? "" : "s"} · ${money(d.cost_usd)} · ${d.latency_ms ?? 0} ms`,
      };
    }
    case sub === "trace.llm":
      return {
        text: `${d.ok === false ? "Could not reach" : "Asked"} the ${str(d.slot)} model${d.provider ? ` (${str(d.provider, 20)})` : ""}${d.shadow ? ", as a shadow" : ""}`,
        meta: `trace.llm · ${str(d.provider)}${d.model ? ` · ${str(d.model, 40)}` : ""} · ${d.latency_ms ?? 0} ms · ${money(d.cost_usd)}`,
      };
    case sub === "trace.consolidate":
      return {
        text: d.ok === false ? `Could not consolidate ${str(d.day)}` : `Consolidated ${str(d.day)} into ${num(d.facts)} fact${num(d.facts) === 1 ? "" : "s"}`,
        meta: `trace.consolidate · ${d.ok === false ? "failed" : `${str(d.facts ?? "")} facts`}`,
      };
    case sub === "trace.rollup":
      return { text: `${d.ok === false ? "Could not roll up" : "Rolled up"} ${str(d.key ?? d.period)}`, meta: `trace.rollup · ${d.ok === false ? "failed" : "ok"}` };
    case sub === "trace.embed":
      return {
        text: `Embedded ${num(d.embedded)} note${num(d.embedded) === 1 ? "" : "s"}`,
        meta: ["trace.embed", str(d.model, 30), `${d.latency_ms ?? 0} ms`].filter(Boolean).join(" · "),
      };
    case sub === "trace.decide":
      return { text: `Picked ${num(d.picked)} of ${num(d.scored)} notes for the question`, meta: `trace.decide · ${d.latency_ms ?? 0} ms` };
    case sub === "trace.feedback":
      return { text: d.answer ? `Recorded your answer ${quote(d.answer)}` : "Recorded your vote", meta: "trace.feedback" };
    case sub === "trace.wake":
      return {
        text: readWake(d),
        meta: d.reason === "reminder" ? "trace.wake · reminder" : `trace.wake · ${str(d.reason)} · ${num(d.sent_today)} of ${num(d.budget)} today`,
      };
    case sub === "brain.observe":
      return { text: str(d.summary ?? payload(d)), meta: `brain.observe · ${source}` };
    case sub.startsWith("sys.module."): {
      const verbs: Record<string, string> = { deployed: "Started", stopped: "Stopped", removed: "Deleted" };
      const verb = verbs[parts[2]] ?? parts[2][0].toUpperCase() + parts[2].slice(1);
      const where = d.image ? ` · ${str(d.image, 40)}` : d.data ? ` · data kept in ${str(d.data, 60)}` : "";
      return { text: `${verb} ${str(d.name)}`, meta: `${sub}${where}` };
    }
    case sub === "sys.reconciled":
      return { text: `Checked ${(d.modules as unknown[] | undefined)?.length ?? 0} modules at start`, meta: sub };
    case sub === "sys.memory.edited": {
      const did: Record<string, string> = {
        fix: "You corrected a fact in",
        forget: "You removed a fact from",
        edit: "You edited the note",
        merge: "You merged a note into",
        delete: "You deleted the note",
      };
      return { text: `${did[String(d.action)] ?? "You changed the note"} ${str(d.note)}`, meta: `${sub} · ${str(d.text, 90)}` };
    }
    case sub.startsWith("sys."):
      return { text: str(d.text ?? d.summary ?? payload(d)), meta: sub };
    case sub.startsWith("build."):
      return readBuild(sub, d, source);
    case sub.startsWith("mod."): {
      const what = parts.slice(2).join(" ");
      const f = figures(d);
      return { text: `${parts[1]}: ${what}${f ? ` (${f})` : ""}`, meta: `${sub} · ${payload(d)}` };
    }
    default:
      return { text: payload(d), meta: sub };
  }
}

const STAGE_WORDS: Record<string, string> = {
  coder: "the coder is writing",
  checks: "checking the files",
  verify: "building it and running its tests",
  trial: "trying it on a copy of its data",
  snapshot: "copying its data",
  promote: "saving the new version",
  deploy: "starting it",
};

/** A build event in words: which module, where it is, how a round ended, how the build ended. */
function readBuild(sub: string, d: Json, source: string): Reading {
  const name = str(d.name, 40);
  const change = d.mode === "change";
  const of = d.max_rounds ? ` of ${num(d.max_rounds)}` : "";
  const meta = [sub, str(d.coder, 20) || source].filter(Boolean).join(" · ");
  switch (sub) {
    case "build.started":
      return { text: `Started ${change ? "changing" : "building"} ${name}`, meta };
    case "build.stage": {
      const inRound = ["coder", "checks", "verify"].includes(String(d.stage));
      const where = inRound ? `round ${num(d.round)}${of}, ` : "";
      // a change is also tried beside the version that runs now, on a copy of its data, once its tests pass
      const words = change && d.stage === "verify" ? `${STAGE_WORDS.verify}, then ${STAGE_WORDS.trial}` : STAGE_WORDS[String(d.stage)];
      return { text: `${name}: ${where}${words ?? str(d.stage)}`, meta };
    }
    case "build.progress":
      return {
        text: `${name}: round ${num(d.round)}${of} ${d.passed ? "passed" : "failed"}${d.summary ? ` (${str(d.summary, 140)})` : ""}`,
        meta,
      };
    case "build.done":
      return { text: `${change ? "Changed" : "Built"} ${name}${d.version ? ` v${str(d.version, 20)}` : ""}`, meta };
    case "build.failed":
      return { text: `${change ? "Changing" : "Building"} ${name} failed at ${str(d.stage)}: ${str(d.error, 140)}`, meta };
    case "build.coder": // not about one build: the default coder changed
      return { text: `Builds now use ${str(d.coder, 20)}${d.previous ? ` instead of ${str(d.previous, 20)}` : ""}`, meta: sub };
    default:
      return { text: str(d.text ?? d.summary ?? d.name ?? payload(d)), meta };
  }
}
