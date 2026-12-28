// Connectors: outside services Main can use. A token typed in a form goes to the web gateway over HTTP and into its
// file, never onto the bus, and no reply here carries one.

import { API, apiFetch } from "./client";
import {
  connectorCallbackSchema,
  connectorOutSchema,
  connectorRemovedSchema,
  connectorSignInSchema,
  connectorsSchema,
  type ConnectorCallback,
  type ConnectorIn,
  type ConnectorOut,
  type ConnectorRemoved,
  type ConnectorSignIn,
  type Connectors,
} from "@/lib/schemas";

const one = (name: string) => `${API}/connectors/${encodeURIComponent(name)}`;

export function fetchConnectors(): Promise<Connectors> {
  return apiFetch<Connectors>(`${API}/connectors`, {
    parse: { schema: connectorsSchema, what: "the connectors" },
    mock: async () => (await import("@/lib/mock")).mockConnectors(),
  });
}

/** The exact callback address to register an app of your own with, for the server at `url`. */
export function fetchConnectorCallback(url: string): Promise<ConnectorCallback> {
  return apiFetch<ConnectorCallback>(`${API}/connectors/callback?url=${encodeURIComponent(url)}`, {
    parse: { schema: connectorCallbackSchema, what: "the callback address" },
    mock: async () => (await import("@/lib/mock")).mockConnectorCallback(url),
  });
}

/** Add a connector, or change its address or token. An empty token keeps the one stored for the same address. */
export function saveConnector(name: string, body: ConnectorIn): Promise<ConnectorOut> {
  return apiFetch<ConnectorOut>(one(name), {
    method: "PUT",
    body,
    parse: { schema: connectorOutSchema, what: "saving a connector" },
    mock: async () => (await import("@/lib/mock")).mockSaveConnector(name, body),
  });
}

/** Pause or resume it; allow or stop a tool that changes things there. */
export function changeConnector(name: string, body: { paused?: boolean; allow?: Record<string, boolean> }): Promise<ConnectorOut> {
  return apiFetch<ConnectorOut>(one(name), {
    method: "PATCH",
    body,
    parse: { schema: connectorOutSchema, what: "changing a connector" },
    mock: async () => (await import("@/lib/mock")).mockChangeConnector(name, body),
  });
}

export function removeConnector(name: string): Promise<ConnectorRemoved> {
  return apiFetch<ConnectorRemoved>(one(name), {
    method: "DELETE",
    parse: { schema: connectorRemovedSchema, what: "removing a connector" },
    mock: async () => (await import("@/lib/mock")).mockRemoveConnector(name),
  });
}

/** An address to open in the browser: it goes on to the service's own sign-in page. Good once, for two minutes. */
export function connectorSignIn(name: string): Promise<ConnectorSignIn> {
  return apiFetch<ConnectorSignIn>(`${one(name)}/oauth`, {
    method: "POST",
    parse: { schema: connectorSignInSchema, what: "starting a sign-in" },
    mock: async () => (await import("@/lib/mock")).mockConnectorSignIn(name),
  });
}
