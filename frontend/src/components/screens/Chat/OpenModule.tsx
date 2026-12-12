"use client";

// The way back to a module's page a reply opened: under Main's reply or on its card, pressed while that page is open.

import { PanelRight } from "lucide-react";
import { usePanel } from "@/lib/panel";
import { cn } from "@/lib/utils";

export function OpenModule({ module, className }: { module: string | undefined; className?: string }) {
  const panel = usePanel();
  if (!module || !panel) return null;
  return (
    <button
      type="button"
      onClick={() => panel.open(module)}
      aria-pressed={panel.module === module}
      className={cn("inline-flex h-8 items-center gap-2 self-start rounded-row border border-line px-2.5 text-[13px] text-ink1 hover:bg-hover aria-pressed:bg-sunken", className)}
    >
      <PanelRight className="size-3.5 text-ink3" aria-hidden="true" />
      Open <span className="font-mono text-[12.5px]">{module}</span>
    </button>
  );
}
