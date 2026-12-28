"use client";

// The connectors, read again every half minute and every few seconds while a sign-in is under way in another tab
// (that tab cannot tell this one it finished). Every change puts the gateway's own answer in the cache.

import { useMutation, useQuery, useQueryClient, type QueryClient } from "@tanstack/react-query";
import { changeConnector, connectorSignIn, describeError, fetchConnectorCallback, fetchConnectors, removeConnector, saveConnector } from "@/lib/api";
import type { Connector, ConnectorIn, Connectors } from "@/lib/schemas";
import { queryKeys } from "./keys";

export const CONNECTORS_POLL_MS = 30_000;
export const SIGNING_IN_POLL_MS = 2_500;

export function useConnectors({ signingIn = false }: { signingIn?: boolean } = {}) {
  return useQuery({ queryKey: queryKeys.connectors(), queryFn: fetchConnectors, refetchInterval: signingIn ? SIGNING_IN_POLL_MS : CONNECTORS_POLL_MS });
}

/** The exact callback address for an app of your own at this server; asked only where one is wanted. It does not
 *  change while the gateway's own address stays the same. */
export function useConnectorCallback(url: string, wanted: boolean) {
  return useQuery({ queryKey: queryKeys.connectorCallback(url), queryFn: () => fetchConnectorCallback(url), enabled: wanted, staleTime: Infinity, retry: false });
}

const put = (qc: QueryClient, c: Connector) =>
  qc.setQueryData<Connectors>(queryKeys.connectors(), (old) =>
    old ? { ...old, connectors: [...old.connectors.filter((x) => x.name !== c.name), c].sort((a, b) => a.name.localeCompare(b.name)) } : old,
  );

export function useSaveConnector() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ name, ...body }: ConnectorIn & { name: string }) => saveConnector(name, body),
    onSuccess: (out) => {
      put(qc, out.connector);
      void qc.invalidateQueries({ queryKey: queryKeys.connectors() });
    },
  });
}

export function useChangeConnector() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ name, ...body }: { name: string; paused?: boolean; allow?: Record<string, boolean> }) => changeConnector(name, body),
    onSuccess: (out) => put(qc, out.connector),
  });
}

export function useRemoveConnector() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (name: string) => removeConnector(name),
    onSuccess: (gone) => qc.setQueryData<Connectors>(queryKeys.connectors(), (old) => old && { ...old, connectors: old.connectors.filter((c) => c.name !== gone.name) }),
  });
}

/** The address of a sign-in, to open in a tab. */
export function useConnectorSignIn() {
  return useMutation({ mutationFn: (name: string) => connectorSignIn(name) });
}

/** One sentence for a connectors call that failed, or null. */
export function connectorError(e: Error | null): string | null {
  return e ? describeError(e, "the connectors service") : null;
}
