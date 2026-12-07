// Memory's domain: browsing the vault (services/memory/schemas/rpc.py: rpc.memory.notes / note / summaries /
// summary), searching it the way Main does (rpc.memory.recall, services/memory/schemas/recall.py), and putting it
// right by hand (rpc.memory.fix / forget / edit / merge / delete, services/memory/edit.py).

import { z } from "zod";
import { replySchema } from "./vocabulary";

/** The kinds of note, as memory files them (mycelium_sdk.NoteType). A hand-edited file may say anything else. */
export const NOTE_KINDS = ["self", "person", "place", "project", "routine", "thing", "module"] as const;
export type NoteKind = (typeof NOTE_KINDS)[number];

/** A note in a list: its current state in a line, how much it holds, and when it last got a fact. */
export const noteRowSchema = z.looseObject({
  name: z.string(),
  path: z.string(),
  type: z.string(),
  aliases: z.array(z.string()).default([]),
  summary: z.string().default(""),
  facts: z.number().default(0),
  last_day: z.string().nullable().default(null), // YYYY-MM-DD
});
export type NoteRow = z.infer<typeof noteRowSchema>;

export const notesReplySchema = replySchema.extend({
  notes: z.array(noteRowSchema).default([]), // most recently touched first
});
export type NotesReply = z.infer<typeof notesReplySchema>;

/** Another note by name; no path when no note has that name yet (a [[link]] to nothing). */
export const noteRefSchema = z.looseObject({
  name: z.string(),
  path: z.string().nullable().default(null),
  type: z.string().nullable().default(null),
});
export type NoteRef = z.infer<typeof noteRefSchema>;

export const factSchema = z.looseObject({
  day: z.string(),
  text: z.string(),
  source: z.string().nullable().default(null), // ev:<id> | hansen | consolidation | sys
});
export type Fact = z.infer<typeof factSchema>;

/** One note whole, with the notes it links to and the notes that link to it. */
export const noteReplySchema = replySchema.extend({
  name: z.string().default(""),
  path: z.string().default(""),
  type: z.string().default(""),
  aliases: z.array(z.string()).default([]),
  summary: z.string().default(""),
  facts: z.array(factSchema).default([]), // newest first
  links: z.array(noteRefSchema).default([]),
  backlinks: z.array(noteRefSchema).default([]),
});
export type NoteReply = z.infer<typeof noteReplySchema>;

/** Two notes made one: the note that stays, and where the other's file was put. */
export const mergeReplySchema = replySchema.extend({
  name: z.string().default(""),
  path: z.string().default(""),
  moved: z.number().default(0), // facts it gained
  relinked: z.number().default(0), // other files whose links now name it
  kept: z.string().default(""),
});
export type MergeReply = z.infer<typeof mergeReplySchema>;

export const deleteReplySchema = replySchema.extend({
  name: z.string().default(""),
  kept: z.string().default(""), // where its file was put, outside what memory reads
});
export type DeleteReply = z.infer<typeof deleteReplySchema>;

export const SUMMARY_PERIODS = ["day", "week", "month"] as const;
export type SummaryPeriod = (typeof SUMMARY_PERIODS)[number];

export const summaryRowSchema = z.looseObject({
  period: z.string(),
  key: z.string(), // 2026-10-14 | 2026-W42 | 2026-10
  path: z.string(),
  preview: z.string().default(""),
});
export type SummaryRow = z.infer<typeof summaryRowSchema>;

export const summariesReplySchema = replySchema.extend({
  period: z.string().default("day"),
  summaries: z.array(summaryRowSchema).default([]), // newest first
  total: z.number().default(0),
});
export type SummariesReply = z.infer<typeof summariesReplySchema>;

/** A fact a note got on the day a summary is about. */
export const dayFactSchema = factSchema.extend({
  note: z.string(),
  path: z.string().nullable().default(null),
});
export type DayFact = z.infer<typeof dayFactSchema>;

export const summaryReplySchema = replySchema.extend({
  period: z.string().default(""),
  key: z.string().default(""),
  path: z.string().default(""),
  text: z.string().default(""),
  links: z.array(noteRefSchema).default([]),
  facts: z.array(dayFactSchema).default([]), // a day's: every fact any note got that day
});
export type SummaryReply = z.infer<typeof summaryReplySchema>;

/** What recall opened for a question, each with why: the pack Main's planner reads. */
export const recallItemSchema = z.looseObject({
  note: z.string(), // the file: people/mei.md, summaries/2026/10/14.md
  why: z.string(),
  excerpt: z.string().default(""),
});
export type RecallItem = z.infer<typeof recallItemSchema>;

export const recallPackSchema = replySchema.extend({
  query: z.string().default(""),
  items: z.array(recallItemSchema).default([]),
  used: z
    .looseObject({
      names: z.array(z.string()).default([]),
      dates: z.array(z.string()).default([]),
      periods: z.array(z.string()).default([]),
      embedding: z.boolean().default(false),
    })
    .default({ names: [], dates: [], periods: [], embedding: false }),
  budget: z.looseObject({ notes_opened: z.number(), max: z.number() }).nullable().default(null),
});
export type RecallPack = z.infer<typeof recallPackSchema>;
