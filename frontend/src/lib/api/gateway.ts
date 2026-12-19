// What the model gateway says about itself: slots, providers and key states (rpc.llm.config), spend (rpc.llm.usage).

import { API, apiFetch } from "./client";
import { rpc } from "./rpc";
import { configReplySchema, keyStatusSchema, usageReplySchema, type ConfigReply, type KeyStatus, type UsageReply } from "@/lib/schemas";

export function fetchConfig(): Promise<ConfigReply> {
  return rpc("rpc.llm.config", {}, 5, configReplySchema);
}

export function fetchUsage(): Promise<UsageReply> {
  return rpc("rpc.llm.usage", {}, 5, usageReplySchema);
}

/** Set one model key. It goes to the web gateway over HTTP and into the keys file, never onto the bus; the
 *  model gateway uses it at once. The reply says whether it is set, never what it is. */
export function setKey(env: string, value: string): Promise<KeyStatus> {
  return apiFetch<KeyStatus>(`${API}/keys/${encodeURIComponent(env)}`, {
    method: "PUT",
    body: { value },
    parse: { schema: keyStatusSchema, what: "saving a key" },
    mock: async () => (await import("@/lib/mock")).mockSetKey(env, value),
  });
}

/** Forget a key set here. The one in .env, if there is one, is used again. */
export function removeKey(env: string): Promise<KeyStatus> {
  return apiFetch<KeyStatus>(`${API}/keys/${encodeURIComponent(env)}`, {
    method: "DELETE",
    parse: { schema: keyStatusSchema, what: "removing a key" },
    mock: async () => (await import("@/lib/mock")).mockRemoveKey(env),
  });
}
