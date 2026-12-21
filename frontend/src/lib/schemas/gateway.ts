// The model gateway's domain: rpc.llm.config, rpc.llm.config.set, rpc.llm.models and rpc.llm.usage
// (services/gateway/schemas).

import { z } from "zod";
import { keySourceSchema, keyStateSchema, replySchema } from "./vocabulary";

export const providerInfoSchema = z.looseObject({
  kind: z.string(),
  model: z.string().default(""),
  endpoint: z.string().nullable().default(null),
  key_env: z.string().nullable().default(null),
  key_state: keyStateSchema,
  key_source: keySourceSchema.nullable().default(null),
  max_tokens: z.number().default(0),
  price_in_per_m: z.number().default(0),
  price_out_per_m: z.number().default(0),
  price_known: z.boolean().default(true), // false: a chosen model nobody listed a price for; its spend counts as 0
  seed_model: z.string().default(""), // what providers.yaml says, when a choice here replaced it
});
export type ProviderInfo = z.infer<typeof providerInfoSchema>;

export const slotInfoSchema = z.looseObject({
  task: z.string().default("complete"),
  active: z.string(),
  shadow: z.string().nullable().default(null),
  seed_active: z.string().default(""),
  locked: z.string().nullable().default(null), // why this slot is not changed from the app, when it is not
  providers: z.record(z.string(), providerInfoSchema),
});
export type SlotInfo = z.infer<typeof slotInfoSchema>;

export const configReplySchema = replySchema.extend({
  budget_usd_month: z.number().nullable().default(null),
  slots: z.record(z.string(), slotInfoSchema).default({}),
});
export type ConfigReply = z.infer<typeof configReplySchema>;

/** One key after it was set or removed on the settings page (PUT / DELETE /api/v1/keys/{env}). Never the key. */
export const keyStatusSchema = z.looseObject({
  ok: z.literal(true),
  env: z.string(),
  state: keyStateSchema,
  source: keySourceSchema.nullable().default(null),
});
export type KeyStatus = z.infer<typeof keyStatusSchema>;

/** One model as its vendor lists it; prices only where someone knows them. */
export const modelInfoSchema = z.looseObject({
  id: z.string(),
  name: z.string().nullable().default(null),
  created: z.string().nullable().default(null),
  context: z.number().nullable().default(null),
  price_in_per_m: z.number().nullable().default(null),
  price_out_per_m: z.number().nullable().default(null),
});
export type ModelInfo = z.infer<typeof modelInfoSchema>;

export const modelsReplySchema = replySchema.extend({
  slot: z.string().default(""),
  provider: z.string().default(""),
  current: z.string().default(""),
  models: z.array(modelInfoSchema).default([]),
  listed: z.boolean().default(true), // false: the vendor has no list, `models` is only the current one
});
export type ModelsReply = z.infer<typeof modelsReplySchema>;

/** rpc.llm.config.set: `active` alone, or `provider` with `model`, or both. */
export interface ConfigChange {
  slot: string;
  active?: string;
  provider?: string;
  model?: string;
}

export const usageReplySchema = replySchema.extend({
  month: z.string().default(""),
  usd: z.number().default(0),
  calls: z.number().default(0),
  input_tokens: z.number().default(0),
  output_tokens: z.number().default(0),
  budget_usd_month: z.number().nullable().default(null),
});
export type UsageReply = z.infer<typeof usageReplySchema>;
