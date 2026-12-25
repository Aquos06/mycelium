"use client";

// What Main (or the builder) is doing right now, as a small animated orb: Thinking Orbs (@yogesharc/thinking-orbs,
// MIT, no dependencies). One place for it, so every wait in the chat has the same size and colour. The orb draws
// in the text colour and holds still under reduced motion; it is decoration beside words that say the same, so
// it is hidden from a screen reader unless it is given a label.

import { Orb, type OrbState } from "@yogesharc/thinking-orbs";
import { cn } from "@/lib/utils";

export function StatusOrb({ state, size = 18, label, className }: { state: OrbState; size?: number; label?: string; className?: string }) {
  return (
    <span className={cn("inline-flex shrink-0 text-moss", className)} aria-hidden={label ? undefined : true} data-orb={state}>
      <Orb state={state} size={size} label={label} />
    </span>
  );
}
