"use client";

// Memory, read only: the notes, one note, the summaries of a period, one summary, and a search. Nothing here
// polls: memory changes when Hansen says something or the nightly consolidation runs, and a page opened again
// asks again.

import { useQuery } from "@tanstack/react-query";
import { describeError, fetchNote, fetchNotes, fetchSummaries, fetchSummary, recall } from "@/lib/api";
import type { Reply, SummaryPeriod } from "@/lib/schemas";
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
