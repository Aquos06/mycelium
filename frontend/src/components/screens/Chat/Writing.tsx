"use client";

// The reply being written: the text so far from stream.llm, as markdown with its open marks closed and a caret
// after the last word, beside an orb. Replaced by the reply itself.

import { StatusOrb } from "@/components/ui/StatusOrb";
import { Markdown } from "@/components/ui/Markdown";

export function Writing({ text }: { text: string }) {
  return (
    <div className="flex gap-3.5" data-kind="stream" role="status" aria-label="Main is writing">
      {/* the orb while it writes; the mark is for a reply that is there (AssistantMessage) */}
      <div className="mt-0.5 flex size-6 shrink-0 items-center justify-center">
        <StatusOrb state="working" size={20} />
      </div>
      <Markdown text={text} streaming className="flex-1 text-[15px] leading-relaxed text-pretty text-ink1" />
    </div>
  );
}
