"use client";

// The views kept in chat, read again every minute, a moment after a module says something on the bus (its data
// moved) and after Main answers in a chat (a tap on Save it keeps one). Deleting one takes it off the list at once.

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo } from "react";
import { deleteKeptView, describeError, fetchHomeLayout, fetchKeptView, fetchKeptViews, saveHomeLayout } from "@/lib/api";
import { useBus } from "@/lib/bus";
import { homeLayoutSchema, type HomeLayout, type HomeLayoutReply, type KeptViews, type ViewRange } from "@/lib/schemas";
import { useStored, writeStored } from "@/lib/storage";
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

/** One kept view over a range picked on its row; `range` null: the list's own drawing is used and nothing is
 *  asked. Its key sits under the list's, so whatever makes the list read again makes this read again too. */
export function useKeptViewOver(module: string, id: string, range: ViewRange | null) {
  return useQuery({
    queryKey: queryKeys.keptViewOver(module, id, range ?? "own"),
    queryFn: () => fetchKeptView(module, id, range as ViewRange),
    enabled: range !== null,
    refetchInterval: KEPT_POLL_MS, // as the list: a picked range is no staler than the rows beside it
  });
}

/** Draw everything on the page again: the list, and every row shown over a picked range. */
export function useRefreshKeptViews() {
  const qc = useQueryClient();
  return () => qc.invalidateQueries({ queryKey: queryKeys.keptViews() });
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

const LAYOUT_CACHE = "mycelium.home.layout";
const NO_LAYOUT: HomeLayout = { sections: [], hidden: [], views: [] };

/** The arrangement in a reply of Main's, kept in this browser too: only what Main said, never a change still on its way. */
function layoutOf(r: HomeLayoutReply): HomeLayout {
  if (!r.ok) throw new Error(r.error ?? "Main said no");
  const layout = { sections: r.sections, hidden: r.hidden, views: r.views };
  writeStored(LAYOUT_CACHE, layout);
  return layout;
}

/** How Home is arranged. Main keeps it, so every browser shows the same Home; this browser keeps the last one Main
 *  said, only so that Home does not open in the order it comes in and then jump. A change shows at once and only
 *  the lists it changes are sent, so a Home read a while ago does not undo what another browser did to the others.
 *  One Main did not take is put back to what Main has, and `error` says so. Call it once (Home), for one `error`. */
export function useHomeLayout() {
  const qc = useQueryClient();
  const key = queryKeys.homeLayout();
  const [cached] = useStored<HomeLayout>(LAYOUT_CACHE, NO_LAYOUT);
  const q = useQuery({ queryKey: key, queryFn: async () => layoutOf(await fetchHomeLayout()) });
  const layout = q.data ?? homeLayoutSchema.safeParse(cached).data ?? NO_LAYOUT;
  const save = useMutation({
    mutationFn: async (patch: Partial<HomeLayout>) => layoutOf(await saveHomeLayout(patch)),
    onMutate: async (patch) => {
      await qc.cancelQueries({ queryKey: key }); // a read on its way would put the old one back
      qc.setQueryData<HomeLayout>(key, (old) => ({ ...(old ?? layout), ...patch }));
    },
    onSuccess: (kept) => qc.setQueryData<HomeLayout>(key, (old) => (qc.isMutating({ mutationKey: key }) > 1 ? old : kept)), // Main's word, unless a later change is still on its way
    onError: () => qc.invalidateQueries({ queryKey: key }),
    mutationKey: key,
  });
  return { layout, change: (patch: Partial<HomeLayout>) => save.mutate(patch), error: save.error ? describeError(save.error, "Main") : null };
}
