// Every query key, in ONE place.
//
// A key built inline is how two call sites end up with ["modules"] and ["modules", 20] and quietly stop
// sharing a cache entry. The factory is the reason that cannot happen, so it is not split by domain with
// the hooks: one file, one vocabulary.

import type { UseQueryOptions } from "@tanstack/react-query";

export const queryKeys = {
  health: () => ["health"] as const,
  modules: () => ["modules"] as const,
  // Its own prefix, not a child of `modules`: ["modules", "health"] would be one hop from being read as
  // a module named "health".
  modulesHealth: () => ["modules-health"] as const,
  moduleLogs: (name: string) => ["module-logs", name] as const,
  moduleViews: (name: string, range: string | null = null) => (range ? (["module-views", name, range] as const) : (["module-views", name] as const)),
  keptViews: () => ["kept-views"] as const,
  homeLayout: () => ["home-layout"] as const,
  keptViewOver: (module: string, id: string, range: string) => ["kept-views", module, id, range] as const,
  connectors: () => ["connectors"] as const,
  connectorCallback: (url: string) => ["connectors", "callback", url] as const,
  core: () => ["core-probes"] as const,
  config: () => ["gateway-config"] as const,
  usage: () => ["gateway-usage"] as const,
  models: (slot: string, provider: string) => ["gateway-models", slot, provider] as const,
  coders: () => ["builder-coders"] as const,
  build: (id: string) => ["builder-build", id] as const,
  memoryNotes: () => ["memory-notes"] as const,
  memoryNote: (name: string) => ["memory-note", name] as const,
  memorySummaries: (period: string) => ["memory-summaries", period] as const,
  memorySummary: (period: string, key: string) => ["memory-summary", period, key] as const,
  memoryRecall: (query: string) => ["memory-recall", query] as const,
};

/** What a screen may pass to a hook: everything but the key and the fetcher, which the hook owns. */
export type Options<T> = Omit<UseQueryOptions<T, Error, T, readonly unknown[]>, "queryKey" | "queryFn">;
