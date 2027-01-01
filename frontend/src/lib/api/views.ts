// The views kept in chat: the gateway reads them from Main and draws each from what its module answers now.

import { API, apiFetch } from "./client";
import { rpc } from "./rpc";
import {
  deletedViewSchema,
  homeLayoutReplySchema,
  keptViewSchema,
  keptViewsSchema,
  type DeletedView,
  type HomeLayout,
  type HomeLayoutReply,
  type KeptView,
  type KeptViews,
  type ViewRange,
} from "@/lib/schemas";

export function fetchKeptViews(): Promise<KeptViews> {
  return apiFetch<KeptViews>(`${API}/views`, {
    parse: { schema: keptViewsSchema, what: "the kept views" },
    mock: async () => (await import("@/lib/mock")).mockKeptViews(),
  });
}

/** One kept view over a range picked on the page (this week's is thin on a Monday: the month is wanted then). */
export function fetchKeptView(module: string, id: string, range: ViewRange): Promise<KeptView> {
  return apiFetch<KeptView>(`${API}/views/${encodeURIComponent(module)}/${encodeURIComponent(id)}?range=${range}`, {
    parse: { schema: keptViewSchema, what: "the kept view" },
    mock: async () => (await import("@/lib/mock")).mockKeptView(module, id, range),
  });
}

/** Take a kept view away. Its module keeps its data: only this way of seeing it goes. */
export function deleteKeptView(module: string, id: string): Promise<DeletedView> {
  return apiFetch<DeletedView>(`${API}/views/${encodeURIComponent(module)}/${encodeURIComponent(id)}`, {
    method: "DELETE",
    parse: { schema: deletedViewSchema, what: "the deleted view" },
    mock: async () => (await import("@/lib/mock")).mockDeleteKeptView(module, id),
  });
}

/** How Home is arranged. Main keeps it (rpc.main.layout), so it is the same in every browser. */
export function fetchHomeLayout(): Promise<HomeLayoutReply> {
  return rpc("rpc.main.layout", {}, 5, homeLayoutReplySchema);
}

/** The lists of it that changed; Main leaves the others as it keeps them. */
export function saveHomeLayout(layout: Partial<HomeLayout>): Promise<HomeLayoutReply> {
  return rpc("rpc.main.layout.set", layout, 5, homeLayoutReplySchema);
}
