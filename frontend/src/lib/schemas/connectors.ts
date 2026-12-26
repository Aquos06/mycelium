// Connectors (services/web/connectors): outside services Main can use, each an MCP server reached by its URL. The
// gateway says what each one is and can do, never its token: a token goes one way, from a field to the gateway.

import { z } from "zod";

export const connectorAuthSchema = z.enum(["none", "token", "oauth"]);
export type ConnectorAuth = z.infer<typeof connectorAuthSchema>;

export const connectorToolSchema = z.object({
  name: z.string(),
  description: z.string().default(""),
  reads: z.boolean().default(false), // the service marks it as only reading
  allowed: z.boolean().default(false), // it may run: it only reads, or you allowed it
});
export type ConnectorTool = z.infer<typeof connectorToolSchema>;

export const connectorSchema = z.object({
  name: z.string(),
  url: z.string(),
  auth: connectorAuthSchema.catch("none").default("none"),
  state: z.enum(["ok", "sign_in", "error", "paused"]).catch("error").default("error"),
  error: z.string().default(""),
  tools: z.array(connectorToolSchema).default([]),
  added: z.string().default(""),
});
export type Connector = z.infer<typeof connectorSchema>;

/** A service whose MCP server is known (mycelium_sdk.connector_catalog): picked from a list, no address to find.
 *  `ready` false: it cannot be added yet, and `note` says why. */
export const knownConnectorSchema = z.object({
  name: z.string(),
  title: z.string(),
  about: z.string().default(""),
  group: z.string().default(""),
  url: z.string(),
  auth: connectorAuthSchema.catch("oauth").default("oauth"),
  note: z.string().default(""),
  ready: z.boolean().default(true),
});
export type KnownConnector = z.infer<typeof knownConnectorSchema>;

/** GET /connectors. `oauth`: this gateway can run a sign-in (it knows its own public address). */
export const connectorsSchema = z.object({
  connectors: z.array(connectorSchema).default([]),
  oauth: z.boolean().default(false),
  catalog: z.array(knownConnectorSchema).default([]),
});
export type Connectors = z.infer<typeof connectorsSchema>;

/** PUT / PATCH /connectors/{name} */
export const connectorOutSchema = z.object({ connector: connectorSchema });
export type ConnectorOut = z.infer<typeof connectorOutSchema>;

/** DELETE /connectors/{name} */
export const connectorRemovedSchema = z.object({ name: z.string() });
export type ConnectorRemoved = z.infer<typeof connectorRemovedSchema>;

/** POST /connectors/{name}/oauth: an address to open in the browser. */
export const connectorSignInSchema = z.object({ url: z.string() });
export type ConnectorSignIn = z.infer<typeof connectorSignInSchema>;

/** A connector to add, as Main named it on a reply (`add_connector`): a form for it goes under that reply. */
export const connectSchema = z.object({ name: z.string(), url: z.string(), auth: connectorAuthSchema.catch("oauth").default("oauth") });
export type Connect = z.infer<typeof connectSchema>;

/** What a form sends to add or change one. `token` only ever travels this way. */
export interface ConnectorIn {
  url: string;
  auth: ConnectorAuth;
  token?: string;
}
