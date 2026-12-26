// The chat domain: what the gateway answers when you say something (services/web/chat/schemas.py), and
// the bus messages a conversation is assembled from (services/main/schemas.py), read off the socket.

import { z } from "zod";
import { connectSchema } from "./connectors";
import { blocksSchema, envelopeSchema } from "./vocabulary";

export const sentSchema = z.object({
  ok: z.literal(true),
  id: z.string(),
  thread: z.string(),
});
export type Sent = z.infer<typeof sentSchema>;

/** A file attached to a message, as the gateway keeps it (mycelium_sdk/uploads.py): never its bytes. */
export const attachmentSchema = z.object({
  id: z.string(),
  name: z.string(),
  kind: z.enum(["image", "pdf", "text", "office"]), // office: Excel, Word, PowerPoint, read by Main as text
  media_type: z.string(),
  size: z.number(),
});
export type Attachment = z.infer<typeof attachmentSchema>;

/** sense.chat: what you (or any channel) said, and the files that went with it. */
export const senseChatSchema = envelopeSchema.extend({
  channel: z.string(),
  thread: z.string(),
  text: z.string().default(""),
  attachments: z.array(attachmentSchema).catch([]).default([]),
});
export type SenseChat = z.infer<typeof senseChatSchema>;

/** out.say: Main's reply, the blocks under it (a module's data as a table, a chart, ...: vocabulary.ts), and the
 *  module whose page it opens beside the chat, if any. */
export const saySchema = envelopeSchema.extend({
  channel: z.string(),
  thread: z.string(),
  text: z.string().default(""),
  blocks: blocksSchema,
  open: z.string().default(""), // a module whose page opens beside the chat when this arrives (`open_module`)
  connect: connectSchema.nullable().catch(null).default(null), // a connector to add: its form goes under the reply
});
export type Say = z.infer<typeof saySchema>;

/** out.ask: a question with choices; `ref` is what the answer refers to. */
export const askSchema = saySchema.extend({
  choices: z.array(z.string()).default([]),
  ref: z.string().optional(),
});
export type Ask = z.infer<typeof askSchema>;

export const progressStepSchema = z.object({
  text: z.string(),
  state: z.enum(["done", "failed", "active", "pending"]).catch("pending"),
  since: z.string().nullable().optional(), // an active step: when it began
});
export type ProgressStep = z.infer<typeof progressStepSchema>;

/** out.progress: a job you are waiting on (a build Main started), one message that changes in place. Every update
 *  carries the same `ref` and the whole picture; keep the finished one, else the highest `seq`. */
export const progressSchema = envelopeSchema.extend({
  channel: z.string(),
  thread: z.string(),
  ref: z.string(),
  seq: z.number().default(0),
  title: z.string(),
  state: z.enum(["running", "done", "failed"]).catch("running"),
  steps: z.array(progressStepSchema).default([]),
  text: z.string().default(""),
});
export type Progress = z.infer<typeof progressSchema>;

export const toolCallSchema = z.looseObject({
  name: z.string(),
  ok: z.boolean().optional(),
  error: z.string().nullable().optional(),
});

/** trace.plan: how Main made a reply. */
export const planTraceSchema = envelopeSchema.extend({
  channel: z.string().optional(),
  thread: z.string().optional(),
  input: z.string().optional(),
  modules: z.array(z.string()).default([]),
  tools: z.array(toolCallSchema).default([]),
  cost_usd: z.number().default(0),
  rounds: z.number().default(0),
  reply_id: z.string().optional(),
  error: z.string().nullable().default(null),
  latency_ms: z.number().default(0),
  pack: z.looseObject({ items: z.array(z.looseObject({ note: z.string(), why: z.string().optional() })).default([]) }).optional(),
  recall_error: z.string().nullable().optional(),
});
export type PlanTrace = z.infer<typeof planTraceSchema>;
