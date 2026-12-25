"use client";

// A page written for a view, beside the chat: the same locked frame as under the reply (ui/blocks/PageFrame), with
// the room of the panel. Beside the thread on a wide screen, over it on a phone. Esc or the cross closes it.

import { X } from "lucide-react";
import { useEffect, useRef } from "react";
import { PageFrame } from "@/components/ui/blocks/PageFrame";
import type { PageBlock } from "@/lib/schemas";

const COVERS = "(max-width: 767px)"; // below md, where the panel is over the thread

export function PagePanel({ page, onClose }: { page: PageBlock; onClose: () => void }) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !e.defaultPrevented && !e.isComposing) onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const closer = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (!window.matchMedia?.(COVERS).matches) return;
    const before = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    closer.current?.focus();
    return () => before?.focus();
  }, []);

  return (
    <aside
      aria-label={page.title || "A page"}
      data-kind="page-panel"
      className="fixed inset-0 z-30 flex min-w-0 animate-fade flex-col bg-surface md:static md:z-auto md:w-[min(50%,640px)] md:shrink-0 md:border-l md:border-sunken"
    >
      <header className="flex h-12 shrink-0 items-center gap-2 border-b border-sunken pr-2 pl-4">
        <span className="min-w-0 truncate font-medium">{page.title || "A page"}</span>
        {page.module && <span className="shrink-0 font-mono text-[12.5px] text-ink3">{page.module}</span>}
        <button
          ref={closer}
          type="button"
          onClick={onClose}
          aria-label="Close the panel"
          className="ml-auto inline-flex size-8 shrink-0 items-center justify-center rounded-row text-ink3 hover:bg-hover hover:text-ink"
        >
          <X className="size-4" aria-hidden="true" />
        </button>
      </header>
      <PageFrame block={page} fill />
    </aside>
  );
}
