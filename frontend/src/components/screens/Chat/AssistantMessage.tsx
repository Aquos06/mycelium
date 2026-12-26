"use client";

// Main's reply: the mark, the text as markdown, the module page it opened (a button, to open it again), what it
// showed from a module (a table, a chart, ...), the thumbs.

import { Blocks } from "@/components/ui/blocks";
import { Logo } from "@/components/ui/Logo";
import { Markdown } from "@/components/ui/Markdown";
import type { Block, Connect } from "@/lib/schemas";
import { ConnectCard } from "./ConnectCard";
import { OpenModule } from "./OpenModule";
import { Votes } from "./Votes";

export function AssistantMessage({
  text,
  blocks,
  open,
  connect,
  vote,
  onVote,
}: {
  text: string;
  blocks?: Block[];
  open?: string;
  connect?: Connect;
  vote: number | undefined;
  onVote: (v: number) => void;
}) {
  return (
    <div className="group flex gap-3.5" data-kind="assistant">
      <div className="mt-0.5 flex size-6 shrink-0">
        <Logo />
      </div>
      <div className="flex min-w-0 flex-1 flex-col gap-2.5 text-[15px] leading-relaxed text-pretty">
        <Markdown text={text} />
        <OpenModule module={open} />
        <ConnectCard connect={connect} />
        <Blocks blocks={blocks} className="mt-1" />
        <Votes value={vote} onVote={onVote} />
      </div>
    </div>
  );
}
