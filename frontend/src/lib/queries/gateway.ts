"use client";

// The model gateway: its slots and providers, and the month's spend. Both re-read once a minute, which
// is as fast as providers.yaml or the budget can change (a restart). And the one thing here that writes:
// a model key typed on the settings page.

import { useMutation, useQuery, useQueryClient, type QueryClient } from "@tanstack/react-query";
import { useMemo } from "react";
import { describeError, fetchConfig, fetchUsage, removeKey, setKey } from "@/lib/api";
import { queryKeys } from "./keys";

export const GATEWAY_POLL_MS = 60_000;

export function useGatewayConfig() {
  return useQuery({
    queryKey: queryKeys.config(),
    queryFn: async () => {
      const r = await fetchConfig();
      if (!r.ok) throw new Error(r.error ?? "the gateway said no");
      return r;
    },
    refetchInterval: GATEWAY_POLL_MS,
  });
}

export function useUsage() {
  return useQuery({
    queryKey: queryKeys.usage(),
    queryFn: async () => {
      const r = await fetchUsage();
      return r.ok ? r : null;
    },
    refetchInterval: GATEWAY_POLL_MS,
  });
}

/** The builder answers "ready" from what the gateway told it up to this long ago (services/builder/coders/mycelium.py). */
const BUILDER_CONFIG_TTL_MS = 5_000;

/** After a key changed: the config now, the coders now and once more when the builder's own copy has aged out. */
function keysChanged(qc: QueryClient): Promise<unknown> {
  setTimeout(() => void qc.invalidateQueries({ queryKey: queryKeys.coders() }), BUILDER_CONFIG_TTL_MS + 1_000);
  return Promise.all([qc.invalidateQueries({ queryKey: queryKeys.config() }), qc.invalidateQueries({ queryKey: queryKeys.coders() })]);
}

/** Set a model key from the settings page. The config is read again after, and so are the coders, whose
 *  "ready" follows the gateway's keys. The value is held only for the call. */
export function useSetKey() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ env, value }: { env: string; value: string }) => setKey(env, value),
    onSuccess: () => keysChanged(qc),
  });
}

/** Forget a key set from the settings page. */
export function useRemoveKey() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (env: string) => removeKey(env),
    onSuccess: () => keysChanged(qc),
  });
}

/** Key env vars an ACTIVE provider needs and does not have: what the home page and the sidebar warn about. */
export function useMissingKeys(): string[] {
  const { data } = useGatewayConfig();
  return useMemo(() => {
    if (!data) return [];
    return [
      ...new Set(
        Object.values(data.slots).flatMap((slot) => {
          const p = slot.providers[slot.active];
          return p && p.key_state === "missing" && p.key_env ? [p.key_env] : [];
        }),
      ),
    ];
  }, [data]);
}

/** One sentence for a gateway that did not answer, or null. */
export function gatewayError(e: Error | null): string | null {
  return e ? describeError(e, "the gateway") : null;
}
