"use client";

// A page under a reply or on a page of views: its frame in the card every block sits in. In a chat it can be
// opened beside the talk, where it has the room a page wants (lib/panel).

import { Maximize2 } from "lucide-react";
import { usePanel } from "@/lib/panel";
import type { PageBlock } from "@/lib/schemas";
import { Frame } from "./Frame";
import { PageFrame } from "./PageFrame";

export function PageCard({ block }: { block: PageBlock }) {
  const panel = usePanel();
  const expand = panel && (
    <button
      type="button"
      aria-label={`Open ${block.title || "the page"} beside the chat`}
      aria-pressed={panel.page === block}
      onClick={() => panel.openPage(block)}
      className="inline-flex h-7 shrink-0 items-center gap-1.5 rounded-row px-2 text-[12.5px] text-ink3 hover:bg-hover hover:text-ink aria-pressed:bg-sunken aria-pressed:text-ink"
    >
      <Maximize2 className="size-3.5" aria-hidden="true" />
      Expand
    </button>
  );
  return (
    <Frame kind="page" title={block.title} actions={expand || undefined}>
      <PageFrame block={block} />
    </Frame>
  );
}
