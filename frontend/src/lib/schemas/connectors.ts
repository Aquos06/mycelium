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
  own_app: z.boolean().default(false), // it signs in as an app you registered with the service yourself
});
export type Connector = z.infer<typeof connectorSchema>;

/** A service whose MCP server is known (mycelium_sdk.connector_catalog): picked from a list, no address to find.
 *  `ready` false: the service lets no app register itself, so it is added with an app you registered there. */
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

/** GET /connectors. `oauth`: this gateway can run a sign-in (it knows its own public address). `returns_to`: where
 *  a sign-in comes back to, which an app registered by hand is told as its callback. */
export const connectorsSchema = z.object({
  connectors: z.array(connectorSchema).default([]),
  oauth: z.boolean().default(false),
  returns_to: z.string().default(""),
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

/** GET /connectors/callback?url=: the exact address a sign-in for that server comes back to, which an app
 *  registered by hand is given as its callback (redirect URI). */
export const connectorCallbackSchema = z.object({ address: z.string() });
export type ConnectorCallback = z.infer<typeof connectorCallbackSchema>;

/** A connector to add, as Main named it on a reply (`add_connector`): a form for it goes under that reply. */
export const connectSchema = z.object({ name: z.string(), url: z.string(), auth: connectorAuthSchema.catch("oauth").default("oauth") });
export type Connect = z.infer<typeof connectSchema>;

/** What a form sends to add or change one. `token` and `client_secret` only ever travel this way. */
export interface ConnectorIn {
  url: string;
  auth: ConnectorAuth;
  token?: string;
  client_id?: string;
  client_secret?: string;
}
