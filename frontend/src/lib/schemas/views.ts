// The views kept in chat (services/web/views): a way of seeing a module's data that was asked for, drawn, and
// saved with a tap. Each comes with its block, built by the gateway from what its module answers now, or with why
// it cannot be shown.

import { z } from "zod";
import { viewRangeSchema } from "./modules";
import { blockSchema, replySchema } from "./vocabulary";

export const keptViewSchema = z
  .object({
    id: z.string(), // within its module: spending_pie
    name: z.string(), // as it was called when it was kept
    module: z.string(),
    look: z.string().default(""), // pie, bar, line, table, stats…
    compare: z.boolean().default(false), // a range beside the one before it
    range: viewRangeSchema.nullable().catch(null).default(null),
    created: z.string().default(""),
    title: z.string().default(""),
    block: z.unknown().optional(),
    error: z.string().nullable().default(null),
  })
  .transform(({ block, ...v }) => {
    if (block === null || block === undefined) return { ...v, block: null };
    const b = blockSchema.safeParse(block);
    return b.success ? { ...v, block: b.data } : { ...v, block: null, error: v.error ?? "this app cannot show this kind of view yet" };
  });
export type KeptView = z.infer<typeof keptViewSchema>;

/** GET /views */
export const keptViewsSchema = z.object({ views: z.array(keptViewSchema).default([]) });
export type KeptViews = z.infer<typeof keptViewsSchema>;

/** DELETE /views/{module}/{id} */
export const deletedViewSchema = z.object({ module: z.string(), id: z.string() });
export type DeletedView = z.infer<typeof deletedViewSchema>;

/** How Home is arranged (services/main/views.py HomeLayout): its parts in order, the ones hidden, and the kept
 *  views put there (`module.id`). Names only; one this app does not know is skipped where it is read. */
export const homeLayoutSchema = z.object({
  // strict: a list that does not read is an error, never an empty list that the next change would send back
  sections: z.array(z.string()).default([]),
  hidden: z.array(z.string()).default([]),
  views: z.array(z.string()).default([]),
});
export type HomeLayout = z.infer<typeof homeLayoutSchema>;

/** rpc.main.layout and rpc.main.layout.set both answer with the arrangement as Main keeps it. */
export const homeLayoutReplySchema = replySchema.extend(homeLayoutSchema.shape);
export type HomeLayoutReply = z.infer<typeof homeLayoutReplySchema>;
