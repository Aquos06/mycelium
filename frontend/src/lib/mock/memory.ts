// Memory in the fixture world: a small vault (Hansen, two friends, a ramen place, the project, a routine, a
// bike, the two modules) and a few days, answered the way services/memory/browse.py and recall answer. Days are
// counted back from the fixture clock, so "yesterday" is always yesterday. The notes are kept once made, so an edit
// from the Memory page (fix, forget, edit, merge, delete: services/memory/edit.py) stays until the page reloads.
// Imported only by ./index.

import type { Json, Reply } from "@/lib/schemas";

type Fact = { day: string; text: string; source: string | null };
type MockNote = { name: string; type: string; aliases: string[]; summary: string; facts: Fact[] };

function day(n: number, now: number): string {
  return new Date(now - n * 86_400_000).toISOString().slice(0, 10);
}

function vault(now: number): MockNote[] {
  const d = (n: number) => day(n, now);
  return [
    {
      name: "hansen",
      type: "self",
      aliases: ["hansen", "我"],
      summary: "Lives in [[taipei]], works on [[mycelium]], climbs twice a week. Rent is 28,000 TWD from December.",
      facts: [
        { day: d(1), text: "rent goes up to 28000 from December", source: "hansen" },
        { day: d(3), text: "switched the project docs to a layered architecture", source: "ev:48204" },
        { day: d(40), text: "started climbing on Wednesdays and Saturdays", source: "hansen" },
      ],
    },
    {
      name: "mei",
      type: "person",
      aliases: ["mei", "小美"],
      summary: "Friend from the climbing gym; moving to Tainan in December.",
      facts: [
        { day: d(1), text: "dinner at [[ramen-place-xinyi]], she's moving to Tainan in Dec", source: "ev:48213" },
        { day: d(30), text: 'recommended the book "Project Hail Mary"', source: "ev:41077" },
      ],
    },
    {
      name: "jason",
      type: "person",
      aliases: ["jason"],
      summary: "Works with Hansen; new number since October.",
      facts: [{ day: d(2), text: "lunch together at [[ramen-place-xinyi]]", source: "consolidation" }],
    },
    {
      name: "ramen-place-xinyi",
      type: "place",
      aliases: ["menya xinyi", "那家拉麵"],
      summary: "Ramen shop near Xinyi Anhe station; usual order is the shoyu.",
      facts: [
        { day: d(1), text: "dinner with [[mei]], 350 TWD", source: "ev:48213" },
        { day: d(2), text: "lunch with [[jason]]", source: "consolidation" },
      ],
    },
    {
      name: "mycelium",
      type: "project",
      aliases: [],
      summary: "Personal assistant that grows its own modules. Hansen's main side project.",
      facts: [{ day: d(3), text: "the trial before a change was merged", source: "hansen" }],
    },
    {
      name: "climbing",
      type: "routine",
      aliases: ["bouldering"],
      summary: "Wednesdays and Saturdays at the gym, usually with [[mei]].",
      facts: [{ day: d(1), text: "three sessions this week", source: "consolidation" }],
    },
    { name: "bike", type: "thing", aliases: ["motorcycle"], summary: "The scooter; next service in January.", facts: [] },
    {
      name: "budget",
      type: "module",
      aliases: ["spending"],
      summary: "Tracks spending from chat. Exact data lives in the module: ask `rpc.mod.budget.summary`.",
      facts: [{ day: d(0), text: "deployed v0.1.0", source: "sys" }],
    },
  ];
}

const LINK = /\[\[([^\]|#]+)(?:[|#][^\]]*)?\]\]/g;
const links = (text: string) => [...new Set([...text.matchAll(LINK)].map((m) => m[1].trim().toLowerCase()))];

function pathOf(n: MockNote): string {
  const folder = { person: "people", place: "places", project: "projects", routine: "routines", thing: "things", module: "modules" }[n.type];
  return folder ? `${folder}/${n.name}.md` : `${n.name}.md`;
}

function summaries(now: number) {
  const d = (n: number) => day(n, now);
  const [y1, y2] = [d(1), d(2)];
  return [
    {
      period: "day",
      key: y1,
      text: "Climbing in the evening, then dinner with [[mei]] at [[ramen-place-xinyi]], 350 TWD. Mei is moving to Tainan in December.\nHeard the rent goes up from December.",
    },
    { period: "day", key: y2, text: "Lunch with [[jason]] at [[ramen-place-xinyi]]. Afternoon on [[mycelium]]: the trial before a change." },
    { period: "week", key: isoWeek(new Date(now - 7 * 86_400_000)), text: "Three climbing sessions. Spending 4,120 TWD, mostly food. Most of the week went into [[mycelium]]." },
    { period: "month", key: d(35).slice(0, 7), text: "A month of [[mycelium]] work and climbing; [[mei]] said she is moving." },
  ];
}

function isoWeek(date: Date): string {
  const t = new Date(Date.UTC(date.getUTCFullYear(), date.getUTCMonth(), date.getUTCDate()));
  const dayNum = t.getUTCDay() || 7;
  t.setUTCDate(t.getUTCDate() + 4 - dayNum);
  const yearStart = new Date(Date.UTC(t.getUTCFullYear(), 0, 1));
  const week = Math.ceil(((t.getTime() - yearStart.getTime()) / 86_400_000 + 1) / 7);
  return `${t.getUTCFullYear()}-W${String(week).padStart(2, "0")}`;
}

function summaryPath(period: string, key: string): string {
  if (period === "day") return `summaries/${key.slice(0, 4)}/${key.slice(5, 7)}/${key.slice(8, 10)}.md`;
  const [year, rest] = key.split("-");
  return `summaries/${year}/${rest}.md`;
}

function ref(notes: MockNote[], name: string) {
  const n = notes.find((x) => x.name === name);
  return n ? { name, path: pathOf(n), type: n.type } : { name, path: null, type: null };
}

let held: MockNote[] | null = null;

/** The vault as the fixtures make it, any edits undone (tests). */
export function resetMockMemory(): void {
  held = null;
}

const tidy = (v: unknown) => String(v ?? "").split(/\s+/).filter(Boolean).join(" ");

function opened(notes: MockNote[], n: MockNote): Reply {
  const own = links([n.summary, ...n.facts.map((f) => f.text)].join("\n")).filter((l) => l !== n.name);
  const back = notes.filter((x) => x.name !== n.name && links([x.summary, ...x.facts.map((f) => f.text)].join("\n")).includes(n.name));
  return {
    ok: true,
    name: n.name,
    path: pathOf(n),
    type: n.type,
    aliases: n.aliases,
    summary: n.summary,
    facts: [...n.facts].sort((a, b) => b.day.localeCompare(a.day)),
    links: own.map((l) => ref(notes, l)),
    backlinks: back.map((x) => ref(notes, x.name)).sort((a, b) => a.name.localeCompare(b.name)),
  };
}

const relink = (text: string, old: string, into: string) =>
  text.replace(/\[\[([^\]|#]+)([|#][^\]]*)?\]\]/g, (all, target: string, rest?: string) => (target.trim().toLowerCase() === old ? `[[${into}${rest ?? ""}]]` : all));

function stays(n: MockNote, doing: string): string | null {
  if (n.type === "self") return `${n.name} is Hansen's own note and cannot be ${doing}; fix or remove its facts instead`;
  if (n.type === "module") return `${n.name} is a module's note, written by the system; delete the module instead`;
  return null;
}

/** The edits, answered as services/memory/edit.py answers them. */
function mockEdit(notes: MockNote[], action: string, payload: Json): Reply {
  const name = tidy(payload.name).toLowerCase();
  const n = notes.find((x) => x.name === name);
  if (!n) return { ok: false, error: `no note named '${name}'` };
  const at = () => n.facts.findIndex((f) => f.day === payload.day && tidy(f.text) === tidy(payload.text));
  const none = { ok: false, error: `${name} has no fact on ${String(payload.day)} saying '${tidy(payload.text).slice(0, 80)}'; it may have changed` };
  switch (action) {
    case "fix": {
      const i = at();
      if (i < 0) return none;
      const text = payload.new_text == null ? n.facts[i].text : tidy(payload.new_text);
      const day = payload.new_day == null ? n.facts[i].day : String(payload.new_day);
      if (!text) return { ok: false, error: "new_text is empty: to remove the fact, use rpc.memory.forget" };
      if (text === n.facts[i].text && day === n.facts[i].day) return { ok: false, error: "nothing to change: the fact already says that" };
      if (n.facts.some((f, j) => j !== i && f.day === day && tidy(f.text) === text)) return { ok: false, error: `${name} already has that fact on ${day}; remove this one instead` };
      n.facts[i] = { day, text, source: "hansen" };
      return opened(notes, n);
    }
    case "forget": {
      const i = at();
      if (i < 0) return none;
      n.facts.splice(i, 1);
      return opened(notes, n);
    }
    case "edit": {
      if (typeof payload.summary === "string") n.summary = tidy(payload.summary);
      if (Array.isArray(payload.aliases)) {
        const aliases = [...new Set(payload.aliases.map((a) => tidy(a).toLowerCase()).filter(Boolean))];
        for (const a of aliases) {
          const other = notes.find((x) => x !== n && (x.name === a || x.aliases.includes(a)));
          if (other) return { ok: false, error: `'${a}' is already a name of the note ${other.name}; if they are one thing, merge them` };
        }
        n.aliases = aliases;
      }
      return opened(notes, n);
    }
    case "merge": {
      const into = notes.find((x) => x.name === tidy(payload.into).toLowerCase());
      if (!into) return { ok: false, error: `no note named '${tidy(payload.into).toLowerCase()}'` };
      if (into === n) return { ok: false, error: "a note cannot be merged into itself" };
      const no = stays(n, "merged away") ?? (into.type === "module" ? `${into.name} is a module's note, written by the system; nothing can be merged into it` : null);
      if (no) return { ok: false, error: no };
      into.aliases = [...new Set([...into.aliases, n.name, ...n.aliases])];
      if (n.summary && n.summary !== into.summary) into.summary = `${into.summary} ${n.summary}`.trim();
      const moved = n.facts.filter((f) => !into.facts.some((g) => g.day === f.day && g.text === f.text));
      into.facts.push(...moved);
      notes.splice(notes.indexOf(n), 1);
      let relinked = 0;
      for (const x of notes) {
        const before = JSON.stringify([x.summary, x.facts]);
        x.summary = relink(x.summary, n.name, into.name);
        x.facts = x.facts.map((f) => ({ ...f, text: relink(f.text, n.name, into.name) }));
        if (x !== into && JSON.stringify([x.summary, x.facts]) !== before) relinked += 1;
      }
      return { ok: true, name: into.name, path: pathOf(into), moved: moved.length, relinked, kept: `.trash/20261014-203000-${n.name}.md` };
    }
    case "delete": {
      const no = stays(n, "deleted");
      if (no) return { ok: false, error: no };
      notes.splice(notes.indexOf(n), 1);
      return { ok: true, name: n.name, kept: `.trash/20261014-203000-${n.name}.md` };
    }
    default:
      return { ok: false, error: `no responder for rpc.memory.${action}` };
  }
}

export function mockMemory(subject: string, payload: Json, now: number): Reply {
  const notes = (held ??= vault(now));
  switch (subject) {
    case "rpc.memory.fix":
    case "rpc.memory.forget":
    case "rpc.memory.edit":
    case "rpc.memory.merge":
    case "rpc.memory.delete":
      return mockEdit(notes, subject.slice("rpc.memory.".length), payload);
    case "rpc.memory.notes": {
      const rows = notes
        .filter((n) => !payload.type || n.type === payload.type)
        .map((n) => ({
          name: n.name,
          path: pathOf(n),
          type: n.type,
          aliases: n.aliases,
          summary: n.summary,
          facts: n.facts.length,
          last_day: n.facts.map((f) => f.day).sort().at(-1) ?? null,
        }))
        .sort((a, b) => (b.last_day ?? "").localeCompare(a.last_day ?? "") || a.name.localeCompare(b.name));
      return { ok: true, notes: rows };
    }
    case "rpc.memory.note": {
      const name = String(payload.name ?? "").trim().toLowerCase();
      const n = notes.find((x) => x.name === name);
      if (!n) return { ok: false, error: `no note named '${name}'` };
      return opened(notes, n);
    }
    case "rpc.memory.summaries": {
      const period = String(payload.period ?? "day");
      const found = summaries(now)
        .filter((s) => s.period === period)
        .sort((a, b) => b.key.localeCompare(a.key));
      return {
        ok: true,
        period,
        total: found.length,
        summaries: found.map((s) => ({ period, key: s.key, path: summaryPath(period, s.key), preview: s.text.split(/\s+/).join(" ").slice(0, 240) })),
      };
    }
    case "rpc.memory.summary": {
      const period = String(payload.period ?? "");
      const key = String(payload.key ?? "");
      const s = summaries(now).find((x) => x.period === period && x.key === key);
      if (!s) return { ok: false, error: `no ${period} summary for ${key}` };
      const facts =
        period === "day"
          ? notes
              .flatMap((n) => n.facts.filter((f) => f.day === key).map((f) => ({ ...f, note: n.name, path: pathOf(n) })))
              .sort((a, b) => a.note.localeCompare(b.note))
          : [];
      return { ok: true, period, key, path: summaryPath(period, key), text: s.text, links: links(s.text).map((l) => ref(notes, l)), facts };
    }
    case "rpc.memory.recall": {
      const query = String(payload.query ?? "");
      const words = query.toLowerCase().split(/[^\p{L}\p{N}-]+/u).filter(Boolean);
      const named = notes.filter((n) => words.includes(n.name) || n.aliases.some((a) => words.includes(a)));
      const items = named.map((n) => ({
        note: pathOf(n),
        why: words.includes(n.name) ? `${n.name} is named` : `${n.aliases.find((a) => words.includes(a))} is an alias of ${n.name}`,
        excerpt: n.summary,
      }));
      const dates: string[] = [];
      if (words.includes("yesterday")) {
        const key = day(1, now);
        dates.push(key);
        items.push({ note: summaryPath("day", key), why: "yesterday", excerpt: summaries(now)[0].text });
      }
      for (const n of named) {
        for (const l of links(n.summary)) {
          const linked = notes.find((x) => x.name === l);
          if (linked && !items.some((i) => i.note === pathOf(linked))) items.push({ note: pathOf(linked), why: `linked from ${n.name}`, excerpt: linked.summary });
        }
      }
      return {
        ok: true,
        query,
        items: items.slice(0, 8),
        used: { names: named.map((n) => n.name), dates, periods: [], embedding: false },
        budget: { notes_opened: Math.min(items.length, 8), max: 8 },
      };
    }
    case "rpc.memory.lookup":
      return { ok: true, name: String(payload.name), notes: [] };
    default:
      return { ok: false, error: `no responder for ${subject}` };
  }
}
