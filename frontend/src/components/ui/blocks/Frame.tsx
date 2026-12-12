"use client";

// The card every block sits in: its title, a control or two on the right, then the block. A container, so a block
// lays itself out by the room it has (a table becomes cards in a narrow chat), not by the window.
// In a chat, a block Main made from a module's data can open that module's page beside the talk (lib/panel).

import { PanelRight } from "lucide-react";
import type { ReactNode } from "react";
import { usePanel } from "@/lib/panel";
import { cn } from "@/lib/utils";

export function Frame({
  kind,
  title,
  module,
  actions,
  footer,
  children,
}: {
  kind: string;
  title: string;
  module?: string;
  actions?: ReactNode;
  footer?: ReactNode;
  children: ReactNode;
}) {
  const panel = usePanel();
  const open = panel && module && (
    <button
      type="button"
      aria-label={`Open ${module} beside the chat`}
      aria-pressed={panel.module === module}
      onClick={() => panel.open(module)}
      className="inline-flex h-7 shrink-0 items-center gap-1.5 rounded-row px-2 text-[12.5px] text-ink3 hover:bg-hover hover:text-ink aria-pressed:bg-sunken aria-pressed:text-ink"
    >
      <PanelRight className="size-3.5" aria-hidden="true" />
      Open
    </button>
  );
  const controls = (actions || open) && (
    <span className="flex shrink-0 items-center gap-1">
      {actions}
      {open}
    </span>
  );
  return (
    <figure className="@container m-0 min-w-0 overflow-hidden rounded-card border border-line bg-surface" data-kind={`block-${kind}`}>
      {(title || controls) && (
        <figcaption className={cn("flex min-h-10 items-center gap-3 border-b border-sunken px-4 py-2", title ? "justify-between" : "justify-end")}>
          {title && <span className="min-w-0 truncate text-[13.5px] font-medium text-ink">{title}</span>}
          {controls}
        </figcaption>
      )}
      {children}
      {footer && <div className="border-t border-sunken px-4 py-2 text-[12.5px] text-ink3">{footer}</div>}
    </figure>
  );
}
