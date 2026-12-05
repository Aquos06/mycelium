// Memory's text as the Memory page shows it. A note's state, its facts and a day's summary are plain text with
// [[links]] to other notes (memory/vault.py's LINK_RE): `[[mei]]`, `[[people/mei|小美]]`, `[[mei#moving]]`. Each
// becomes a piece the page renders, a link where the note exists. And the words for a kind of note and a period.

import type { NoteRow, SummaryPeriod } from "@/lib/schemas";

export type Piece = { text: string } | { name: string; label: string };

const LINK = /\[\[([^\]|#]+)(?:[|#]([^\]]*))?\]\]/g;

/** The text cut into plain runs and links. A link's name is its note's name (the last part of a path, lowercased,
 *  as memory reads it); its label is what the text says: the alias after `|`, or the target as written. */
export function pieces(text: string): Piece[] {
  const out: Piece[] = [];
  let at = 0;
  for (const m of text.matchAll(LINK)) {
    if (m.index > at) out.push({ text: text.slice(at, m.index) });
    const target = m[1].trim();
    const name = (target.split("/").pop() ?? target).replace(/\.md$/i, "").toLowerCase();
    const alias = m[0].includes("|") ? m[2]?.trim() : undefined;
    out.push({ name, label: alias || target.split("/").pop() || target });
    at = m.index + m[0].length;
  }
  if (at < text.length) out.push({ text: text.slice(at) });
  return out;
}

/** The kinds, in the order the page lists them, each with its heading. Hansen's own note comes first. */
export const KINDS: { type: string; title: string }[] = [
  { type: "self", title: "You" },
  { type: "person", title: "People" },
  { type: "place", title: "Places" },
  { type: "project", title: "Projects" },
  { type: "routine", title: "Routines" },
  { type: "thing", title: "Things" },
  { type: "module", title: "Modules" },
];

/** A kind in one word, for a note's line: "person", or what a hand-edited file says. */
export function kindWord(type: string): string {
  return type === "self" ? "you" : type;
}

/** The notes by kind, in KINDS order, each group as memory sent it (most recently touched first). A kind memory
 *  does not know (a hand-edited file) comes last, under its own name. */
export function byKind(notes: NoteRow[]): { type: string; title: string; notes: NoteRow[] }[] {
  const known = KINDS.map((k) => ({ ...k, notes: notes.filter((n) => n.type === k.type) }));
  const other = [...new Set(notes.map((n) => n.type))].filter((t) => !KINDS.some((k) => k.type === t)).sort();
  const odd = other.map((type) => ({ type, title: type, notes: notes.filter((n) => n.type === type) }));
  return [...known, ...odd].filter((g) => g.notes.length > 0);
}

/** Notes whose name, aliases or state contain every word typed: the list narrowed as Hansen types. */
export function matching(notes: NoteRow[], filter: string): NoteRow[] {
  const words = filter.toLowerCase().split(/\s+/).filter(Boolean);
  if (words.length === 0) return notes;
  return notes.filter((n) => {
    const hay = [n.name, ...n.aliases, n.summary].join(" ").toLowerCase();
    return words.every((w) => hay.includes(w));
  });
}

const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
const DAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];

/** "Tue 14 Oct 2026", "Week 42, 2026", "October 2026"; the key itself when it does not read. */
export function periodTitle(period: SummaryPeriod | string, key: string): string {
  if (period === "day") {
    const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(key);
    if (!m) return key;
    const d = new Date(Date.UTC(+m[1], +m[2] - 1, +m[3]));
    return `${DAYS[d.getUTCDay()]} ${+m[3]} ${MONTHS[+m[2] - 1].slice(0, 3)} ${m[1]}`;
  }
  if (period === "week") {
    const m = /^(\d{4})-W(\d{2})$/.exec(key);
    return m ? `Week ${+m[2]}, ${m[1]}` : key;
  }
  const m = /^(\d{4})-(\d{2})$/.exec(key);
  return m && +m[2] >= 1 && +m[2] <= 12 ? `${MONTHS[+m[2] - 1]} ${m[1]}` : key;
}

/** Where a fact came from, in words: a message (ev:48213), Hansen in chat, the nightly consolidation, the system. */
export function sourceWord(source: string | null): string | null {
  if (!source) return null;
  if (source.startsWith("ev:")) return `from message ${source.slice(3)}`;
  return { hansen: "told by you", consolidation: "from the nightly review", sys: "by the system" }[source] ?? source;
}

/** A recall item's file as a place in the app: a note's page, or a summary's. */
export function recalled(path: string): { kind: "note"; name: string } | { kind: "summary"; period: SummaryPeriod; key: string } | null {
  let m = /^summaries\/(\d{4})\/(\d{2})\/(\d{2})\.md$/.exec(path);
  if (m) return { kind: "summary", period: "day", key: `${m[1]}-${m[2]}-${m[3]}` };
  m = /^summaries\/(\d{4})\/(W\d{2})\.md$/.exec(path);
  if (m) return { kind: "summary", period: "week", key: `${m[1]}-${m[2]}` };
  m = /^summaries\/(\d{4})\/(\d{2})\.md$/.exec(path);
  if (m) return { kind: "summary", period: "month", key: `${m[1]}-${m[2]}` };
  m = /([^/]+)\.md$/.exec(path);
  return m ? { kind: "note", name: m[1] } : null;
}
