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
import type { Attachment, PageBlock } from "@/lib/schemas";
import { Composer } from "@/components/ui/Composer";
import { useThreads } from "@/components/ui/Sidebar";
import { ChatHeader } from "./ChatHeader";
import { EmptyThread } from "./EmptyThread";
import { Messages } from "./Messages";
import { ModulePanel } from "./ModulePanel";
import { Planning } from "./Planning";
import { Steps } from "./Steps";
import { Thinking } from "./Thinking";
import { Writing } from "./Writing";
import { PagePanel } from "./PagePanel";
import { useConversation } from "./useConversation";

const NEAR_END = 80; // px from the end that still counts as reading the end

export function Chat({ thread }: { thread: string }) {
  const router = useRouter();
  const list = useThreads();
  const { items, pendingId, live, steps, votes, say, vote, answer } = useConversation(thread);
  const scroller = useRef<HTMLDivElement>(null);
  const content = useRef<HTMLDivElement>(null);
  const [module, setModule] = useState<string | null>(null);
  const [page, setPage] = useState<PageBlock | null>(null);
  const panel = useMemo<Panel>(
    () => ({
      module,
      page,
      open: (m) => (setPage(null), setModule(m)), // one thing beside the chat at a time
      openPage: (p) => (setModule(null), setPage(p)),
      close: () => (setModule(null), setPage(null)),
    }),
    [module, page],
  );

  // a reply of Main's that opens a module's page does so once, when it answers what you sent from here; closing
  // it then is yours
  const opens = opening(items);
  const [opened, setOpened] = useState(() => here.opened(thread));
  if (opens && opens.id !== opened) {
    setOpened(opens.id);
    setPage(null);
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

  // The thread opens at its end and stays there while it grows (the history arriving, a reply being written, a
  // chart drawn a moment later), until you scroll up to read; back at the end, it follows again.
  const follow = useRef(true);
  useEffect(() => {
    const box = scroller.current;
    const inner = content.current;
    if (!box || !inner) return;
    const toEnd = () => {
      if (follow.current) box.scrollTop = box.scrollHeight;
    };
    const onScroll = () => {
      follow.current = box.scrollHeight - box.scrollTop - box.clientHeight < NEAR_END;
    };
    toEnd();
    box.addEventListener("scroll", onScroll, { passive: true });
    const grown = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(toEnd);
    grown?.observe(inner);
    return () => {
      box.removeEventListener("scroll", onScroll);
      grown?.disconnect();
    };
  }, []);
  // without a ResizeObserver, and for what you just sent: your own message always takes you to the end
  useEffect(() => {
    const box = scroller.current;
    if (box && follow.current) box.scrollTop = box.scrollHeight;
  }, [items.length, text, thought]);
  // Sending takes you to the end at once, wherever you were reading, and again when the message is in the thread:
  // it is added only after the gateway took it, and a scroll in between must not leave you above it.
  const send = async (message: string, attachments: Attachment[]) => {
    const toEnd = () => {
      follow.current = true;
      if (scroller.current) scroller.current.scrollTop = scroller.current.scrollHeight;
    };
    toEnd();
    await say(message, attachments);
    toEnd(); // the effect above then follows the new message, and the reply after it
  };

  return (
    <PanelContext.Provider value={panel}>
      <div className="flex min-h-0 flex-1">
        <div className="flex min-w-0 flex-1 flex-col">
          <ChatHeader title={title} onNew={() => router.push(ROUTES.chat(threads.fresh()))} />
          <div className="min-h-0 flex-1 overflow-y-auto" ref={scroller}>
            <div className="mx-auto flex max-w-[720px] flex-col gap-[22px] px-4 pt-6 pb-6 md:px-6 md:pt-9" aria-live="polite" ref={content}>
              {items.length === 0 && <EmptyThread />}
              <Messages items={items} votes={votes} onVote={vote} onAnswer={answer} />
              {busy && <Steps steps={steps} />}
              {busy && thought && <Thinking key={live?.request} text={thought} writing={text !== ""} />}
              {busy && (text ? <Writing text={text} /> : !thought && !steps.some((s) => s.state === "running") && <Planning />)}
            </div>
          </div>
          <div className="px-4 pb-[18px] md:px-6">
            <Composer placeholder="Message mycelium, or log “coffee 85”" onSend={send} attach autoFocus className="mx-auto max-w-[720px]" />
          </div>
        </div>
        {module && <ModulePanel key={module} name={module} onClose={panel.close} />}
        {page && <PagePanel page={page} onClose={panel.close} />}
      </div>
    </PanelContext.Provider>
  );
}
