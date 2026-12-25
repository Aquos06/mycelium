"use client";

// An action that is confirmed by holding the button down: Delete, Pause, Rebuild. React Bits' Hold Button
// (components/reactbits/HoldButton), in mycelium's colours and sizes. The fill rises while it is held (the pointer,
// or Space / Enter) and falls back if it is let go; a tap does nothing but show how. Replaces asking twice.

import { useState, type ReactNode } from "react";
import HoldButton from "@/components/reactbits/HoldButton";
import { TOKEN } from "@/lib/palette";
import { cn } from "@/lib/utils";

/** How long the button is held, in ms: longer for what cannot be taken back. */
export const HOLD_MS = { neutral: 700, danger: 1100 } as const;

export function HoldConfirm({
  children,
  label,
  onConfirm,
  tone = "neutral",
  disabled = false,
  title,
  className,
}: {
  children: ReactNode;
  label: string; // the action, for a screen reader: "Delete garden"
  onConfirm: () => void;
  tone?: keyof typeof HOLD_MS;
  disabled?: boolean;
  title?: string;
  className?: string;
}) {
  const [hint, setHint] = useState(false);
  const danger = tone === "danger";
  return (
    <HoldButton
      aria-label={label}
      title={title ?? "Press and hold"}
      size="sm"
      radius={8}
      holdTime={HOLD_MS[tone]}
      resetAfter={600}
      waveAmplitude={4}
      glow={danger}
      backgroundColor={danger ? TOKEN.red : TOKEN.surface}
      textColor={danger ? TOKEN.white : TOKEN.ink1}
      fillColor={TOKEN.ink}
      fillTextColor={TOKEN.onInk}
      doneLabel="Done"
      disabled={disabled}
      onHold={onConfirm}
      onTap={() => {
        setHint(true);
        window.setTimeout(() => setHint(false), 1400);
      }}
      className={cn("!h-7 !px-2.5 !text-[12.5px] !tracking-[-0.01em]", !danger && "shadow-seg", className)}
    >
      {hint ? "Keep holding…" : children}
    </HoldButton>
  );
}
