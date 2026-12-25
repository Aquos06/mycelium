// The views kept in chat: the gateway reads them from Main and draws each from what its module answers now.

import { API, apiFetch } from "./client";
import { deletedViewSchema, keptViewsSchema, type DeletedView, type KeptViews } from "@/lib/schemas";

export function fetchKeptViews(): Promise<KeptViews> {
  return apiFetch<KeptViews>(`${API}/views`, {
    parse: { schema: keptViewsSchema, what: "the kept views" },
    mock: async () => (await import("@/lib/mock")).mockKeptViews(),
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
