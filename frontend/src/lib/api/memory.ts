// Memory: the vault as the Memory page reads it (rpc.memory.notes / note / summaries / summary), and recall,
// the same search Main's planner gets its pack from (rpc.memory.recall). And putting it right by hand: a fact
// fixed or removed, a note's state and names, two notes merged, a note deleted (rpc.memory.fix / forget / edit /
// merge / delete). Memory answers each with the note as it is afterwards.

import { rpc } from "./rpc";
import {
  deleteReplySchema,
  mergeReplySchema,
  noteReplySchema,
  notesReplySchema,
  recallPackSchema,
  summariesReplySchema,
  summaryReplySchema,
  type DeleteReply,
  type MergeReply,
  type NoteReply,
  type NotesReply,
  type RecallPack,
  type SummariesReply,
  type SummaryPeriod,
  type SummaryReply,
} from "@/lib/schemas";

/** Every note, or the notes of one kind, the most recently touched first. */
export function fetchNotes(type?: string): Promise<NotesReply> {
  return rpc("rpc.memory.notes", type ? { type } : {}, 10, notesReplySchema);
}

/** One note whole: its state, its facts by day, what it links to and what links to it. */
export function fetchNote(name: string): Promise<NoteReply> {
  return rpc("rpc.memory.note", { name }, 10, noteReplySchema);
}

export function fetchSummaries(period: SummaryPeriod, limit = 120): Promise<SummariesReply> {
  return rpc("rpc.memory.summaries", { period, limit }, 10, summariesReplySchema);
}

/** One day, week or month; a day's with every fact a note got that day. */
export function fetchSummary(period: SummaryPeriod, key: string): Promise<SummaryReply> {
  return rpc("rpc.memory.summary", { period, key }, 10, summaryReplySchema);
}

/** What Main would be handed for this question. It may ask a model which notes fit, so it waits longer. */
export function recall(query: string): Promise<RecallPack> {
  return rpc("rpc.memory.recall", { query }, 30, recallPackSchema, 300);
}

/** One fact of a note, named by what it says now. */
export interface FactAt {
  name: string;
  day: string;
  text: string;
}

/** Change what a fact says, the day it is about, or both. */
export function fixFact(at: FactAt, to: { text?: string; day?: string }): Promise<NoteReply> {
  return rpc("rpc.memory.fix", { ...at, new_text: to.text ?? null, new_day: to.day ?? null }, 10, noteReplySchema);
}

export function forgetFact(at: FactAt): Promise<NoteReply> {
  return rpc("rpc.memory.forget", { ...at }, 10, noteReplySchema);
}

/** Rewrite a note's state, or say all its other names again. */
export function editNote(name: string, to: { summary?: string; aliases?: string[] }): Promise<NoteReply> {
  return rpc("rpc.memory.edit", { name, ...to }, 10, noteReplySchema);
}

/** `name` is the same thing as `into`: its facts and names move there, links follow, and it is gone. */
export function mergeNote(name: string, into: string): Promise<MergeReply> {
  return rpc("rpc.memory.merge", { name, into }, 20, mergeReplySchema);
}

export function deleteNote(name: string): Promise<DeleteReply> {
  return rpc("rpc.memory.delete", { name }, 10, deleteReplySchema);
}
