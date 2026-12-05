// Memory: the vault as the Memory page reads it (rpc.memory.notes / note / summaries / summary), and recall,
// the same search Main's planner gets its pack from (rpc.memory.recall). Read only.

import { rpc } from "./rpc";
import {
  noteReplySchema,
  notesReplySchema,
  recallPackSchema,
  summariesReplySchema,
  summaryReplySchema,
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
