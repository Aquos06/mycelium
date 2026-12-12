"use client";

// Chat: one thread with Main. Your messages, the plan it made, the reply or the question it asked back.
// Mounted with `key={thread}` by its page, so a new thread is a fresh component: no state to reset.
//
// The state lives in useConversation; every piece on screen is its own component in this folder:
// ChatHeader · Messages (UserBubble, TraceRow, AssistantMessage + Votes, AskCard, ProgressCard) · Thinking · Writing ·
// Planning · EmptyThread, and the Composer from ui. Beside them, ModulePanel: a module's page, opened by a reply
// of Main's (`open_module`) or from a block it showed (lib/panel).

import { useRouter } from "next/navigation";
import { useEffect, useMemo, useRef, useState } from "react";
import { here, opening, threads } from "@/lib/chat";
import { ROUTES } from "@/lib/nav";
import { PanelContext, type Panel } from "@/lib/panel";
import { Composer } from "@/components/ui/Composer";
import { useThreads } from "@/components/ui/Sidebar";
import { ChatHeader } from "./ChatHeader";
import { EmptyThread } from "./EmptyThread";
import { Messages } from "./Messages";
import { ModulePanel } from "./ModulePanel";
import { Planning } from "./Planning";
import { Thinking } from "./Thinking";
import { Writing } from "./Writing";
import { useConversation } from "./useConversation";

export function Chat({ thread }: { thread: string }) {
  const router = useRouter();
  const list = useThreads();
  const { items, pendingId, live, votes, say, vote, answer } = useConversation(thread);
  const scroller = useRef<HTMLDivElement>(null);
  const [module, setModule] = useState<string | null>(null);
  const panel = useMemo<Panel>(() => ({ module, open: setModule, close: () => setModule(null) }), [module]);

  // a reply of Main's that opens a module's page does so once, when it answers what you sent from here; closing
  // it then is yours
  const opens = opening(items);
  const [opened, setOpened] = useState(() => here.opened(thread));
  if (opens && opens.id !== opened) {
    setOpened(opens.id);
    setModule(opens.module);
  }
  useEffect(() => {
    if (opened) here.keep(thread, opened);
  }, [opened, thread]);

  const title = list.find((t) => t.id === thread)?.title ?? (thread === "web" ? "Here" : thread);
  const busy = pendingId !== null;
  // a reasoning model leads its reply with blank lines (Main strips them too): neither the reply nor thinking yet
  const text = live?.text.trimStart() ?? "";
  const thought = live?.thinking.trim() ?? "";

  return (
    <PanelContext.Provider value={panel}>
      <div className="flex min-h-0 flex-1">
        <div className="flex min-w-0 flex-1 flex-col">
          <ChatHeader title={title} onNew={() => router.push(ROUTES.chat(threads.fresh()))} />
          <div className="min-h-0 flex-1 overflow-y-auto" ref={scroller}>
            <div className="mx-auto flex max-w-[720px] flex-col gap-[22px] px-4 pt-6 pb-6 md:px-6 md:pt-9" aria-live="polite">
              {items.length === 0 && <EmptyThread />}
              <Messages items={items} votes={votes} onVote={vote} onAnswer={answer} />
              {busy && thought && <Thinking key={live?.request} text={thought} writing={text !== ""} />}
              {busy && (text ? <Writing text={text} /> : !thought && <Planning />)}
            </div>
          </div>
          <div className="px-4 pb-[18px] md:px-6">
            <Composer placeholder="Message mycelium, or log “coffee 85”" onSend={say} autoFocus className="mx-auto max-w-[720px]" />
          </div>
        </div>
        {module && <ModulePanel key={module} name={module} onClose={panel.close} />}
      </div>
    </PanelContext.Provider>
  );
}
