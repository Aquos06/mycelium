"use client";

// Words with a sheen passing over them, for something under way ("Thinking…"): React Bits' Shiny Text in ink.

import type { ReactNode } from "react";
import ShinyText from "@/components/reactbits/ShinyText";
import { SHEEN } from "@/lib/palette";
import { useTheme } from "@/lib/use-theme";

export function Shine({ children, className }: { children: ReactNode; className?: string }) {
  const sheen = SHEEN[useTheme().theme];
  return (
    <ShinyText color={sheen.ink3} shineColor={sheen.ink} speed={1.8} shineWidth={36} className={className}>
      {children}
    </ShinyText>
  );
}
