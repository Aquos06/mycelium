"use client";

// Memory: the notes, one note, the summaries of a period, one summary, a search, and the edits Hansen makes by hand.
// Nothing here polls: memory changes when Hansen says something or the nightly consolidation runs, and a page
// opened again asks again. An edit puts the note memory answered with on the page and asks for the rest again.

import { useMutation, useQuery, useQueryClient, type QueryClient } from "@tanstack/react-query";
import {
  deleteNote,
  describeError,
  editNote,
  fetchNote,
  fetchNotes,
  fetchSummaries,
  fetchSummary,
  fixFact,
  forgetFact,
  mergeNote,
  recall,
  type FactAt,
} from "@/lib/api";
import type { NoteReply, Reply, SummaryPeriod } from "@/lib/schemas";
import { queryKeys } from "./keys";

const STALE_MS = 30_000;

/** Memory's own refusal ("no note named …") as the error a screen shows. */
async function said<T extends Reply>(p: Promise<T>): Promise<T> {
  const r = await p;
  if (!r.ok) throw new Error(r.error ?? "memory said no");
  return r;
}

export function useNotes() {
  return useQuery({ queryKey: queryKeys.memoryNotes(), queryFn: () => said(fetchNotes()), staleTime: STALE_MS });
}

export function useNote(name: string) {
  return useQuery({ queryKey: queryKeys.memoryNote(name), queryFn: () => said(fetchNote(name)), staleTime: STALE_MS, retry: false });
}

export function useSummaries(period: SummaryPeriod) {
  return useQuery({ queryKey: queryKeys.memorySummaries(period), queryFn: () => said(fetchSummaries(period)), staleTime: STALE_MS });
}

export function useSummary(period: SummaryPeriod, key: string) {
  return useQuery({
    queryKey: queryKeys.memorySummary(period, key),
    queryFn: () => said(fetchSummary(period, key)),
    staleTime: STALE_MS,
    retry: false,
  });
}

/** A search, once there is something to search for. */
export function useRecall(query: string) {
  const q = query.trim();
  return useQuery({ queryKey: queryKeys.memoryRecall(q), queryFn: () => said(recall(q)), enabled: q.length > 0, staleTime: STALE_MS, retry: false });
}

/** One sentence for a memory that did not answer, or null. */
export function memoryError(e: Error | null): string | null {
  return e ? describeError(e, "memory") : null;
}

/** After an edit: everything memory was asked is asked again, except the note memory just answered with. */
function changed(qc: QueryClient, note?: NoteReply) {
  if (note) qc.setQueryData(queryKeys.memoryNote(note.name), note);
  const kept = note ? JSON.stringify(queryKeys.memoryNote(note.name)) : null;
  void qc.invalidateQueries({
    predicate: (q) => String(q.queryKey[0]).startsWith("memory-") && JSON.stringify(q.queryKey) !== kept,
  });
}

/** Change a fact's text or day. Memory's refusal (the fact changed meanwhile) is the error. */
export function useFixFact() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ at, to }: { at: FactAt; to: { text?: string; day?: string } }) => said(fixFact(at, to)),
    onSuccess: (note) => changed(qc, note),
  });
}

export function useForgetFact() {
  const qc = useQueryClient();
  return useMutation({ mutationFn: (at: FactAt) => said(forgetFact(at)), onSuccess: (note) => changed(qc, note) });
}

export function useEditNote() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ name, to }: { name: string; to: { summary?: string; aliases?: string[] } }) => said(editNote(name, to)),
    onSuccess: (note) => changed(qc, note),
  });
}

/** Merge a note into another. The merged note's page is gone afterwards: whoever called goes to the one that stays. */
export function useMergeNote() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ name, into }: { name: string; into: string }) => said(mergeNote(name, into)),
    onSuccess: (_r, { name }) => {
      qc.removeQueries({ queryKey: queryKeys.memoryNote(name) });
      changed(qc);
    },
  });
}

export function useDeleteNote() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (name: string) => said(deleteNote(name)),
    onSuccess: (_r, name) => {
      qc.removeQueries({ queryKey: queryKeys.memoryNote(name) });
      changed(qc);
    },
  });
}
