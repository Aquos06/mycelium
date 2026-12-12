"use client";

// A module's page beside the chat: what it is and what it has (its views of its data, kept fresh as on its own
// page), so you can look at all of it and keep talking. Beside the thread on a wide screen, over it on a phone.
// Esc or the cross closes it (an Esc something else took, a chart's point or a word being composed, is not ours);
// the arrow goes to the module's full page. Over the thread, it takes the focus and gives it back when it closes.

import { ArrowUpRight, X } from "lucide-react";
import Link from "next/link";
import { useEffect, useRef } from "react";
import { ROUTES } from "@/lib/nav";
import { useModules } from "@/lib/queries";
import { Data } from "@/components/screens/ModuleDetail/Data";

const COVERS = "(max-width: 767px)"; // below md, where the panel is over the thread
const control = "inline-flex size-8 shrink-0 items-center justify-center rounded-row text-ink3 hover:bg-hover hover:text-ink";

export function ModulePanel({ name, onClose }: { name: string; onClose: () => void }) {
  const mods = useModules();
  const m = mods.modules.find((x) => x.name === name);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !e.defaultPrevented && !e.isComposing) onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  // on a phone the panel covers the thread: typing must not go on into a composer nobody sees
  const closer = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (!window.matchMedia?.(COVERS).matches) return;
    const before = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    closer.current?.focus();
    return () => before?.focus();
  }, []);

  return (
    <aside
      aria-label={`${name} module`}
      data-kind="module-panel"
      className="fixed inset-0 z-30 flex min-w-0 flex-col bg-surface md:static md:z-auto md:w-[min(46%,520px)] md:shrink-0 md:border-l md:border-sunken"
    >
      <header className="flex h-12 shrink-0 items-center gap-2 border-b border-sunken pr-2 pl-4">
        <span className="min-w-0 truncate font-mono font-medium">{name}</span>
        {m && <span className="shrink-0 text-[12.5px] text-ink3">v{m.version}</span>}
        <span className="ml-auto flex items-center gap-0.5">
          <Link href={ROUTES.module(name)} aria-label={`Go to the ${name} page`} className={control}>
            <ArrowUpRight className="size-4" aria-hidden="true" />
          </Link>
          <button ref={closer} type="button" onClick={onClose} aria-label="Close the panel" className={control}>
            <X className="size-4" aria-hidden="true" />
          </button>
        </span>
      </header>
      <div className="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto px-4 py-4">
        {m?.manifest.purpose && <p className="m-0 text-[13.5px] text-pretty text-ink2">{m.manifest.purpose}</p>}
        <Data key={name} name={name} />
      </div>
    </aside>
  );
}
