"use client";

// The views kept in chat, read again every minute, a moment after a module says something on the bus (its data
// moved) and after Main answers in a chat (a tap on Save it keeps one). Deleting one takes it off the list at once.

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo } from "react";
import { deleteKeptView, describeError, fetchKeptViews } from "@/lib/api";
import { useBus } from "@/lib/bus";
import type { KeptViews } from "@/lib/schemas";
import { queryKeys } from "./keys";

export const KEPT_POLL_MS = 60_000;

export function useKeptViews() {
  const qc = useQueryClient();
  const { events } = useBus();
  const views = useQuery({ queryKey: queryKeys.keptViews(), queryFn: fetchKeptViews, refetchInterval: KEPT_POLL_MS });
  const latest = useMemo(() => {
    for (let i = events.length - 1; i >= 0; i--) if (events[i].subject.startsWith("mod.") || events[i].subject === "out.say") return events[i].seq;
    return null;
  }, [events]);
  useEffect(() => {
    if (latest === null) return;
    const t = setTimeout(() => void qc.invalidateQueries({ queryKey: queryKeys.keptViews() }), 400);
    return () => clearTimeout(t);
  }, [latest, qc]);
  return views;
}

export function useDeleteKeptView() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ module, id }: { module: string; id: string }) => deleteKeptView(module, id),
    onSuccess: (gone) => {
      qc.setQueryData<KeptViews>(queryKeys.keptViews(), (old) => old && { views: old.views.filter((v) => !(v.module === gone.module && v.id === gone.id)) });
      void qc.invalidateQueries({ queryKey: queryKeys.moduleViews(gone.module) });
    },
  });
}

/** One sentence for a Views page the gateway could not build, or null. */
export function keptError(e: Error | null): string | null {
  return e ? describeError(e, "Main") : null;
}
