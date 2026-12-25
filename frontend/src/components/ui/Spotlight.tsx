"use client";

// A card with a soft light that follows the pointer over it and catches its edge: React Bits' Spotlight Card, as
// one of mycelium's cards (the radius, the hairline, a faint moss light). For cards you go to or act on.

import type { CSSProperties, HTMLAttributes } from "react";
import SpotlightCard from "@/components/reactbits/SpotlightCard";
import { TOKEN } from "@/lib/palette";
import { useTheme } from "@/lib/use-theme";
import { cn } from "@/lib/utils";

// the card's own ground and hairline are ours, in either theme
const GROUND = { "--spotlight-card-surface": TOKEN.surface, "--spotlight-card-border": TOKEN.line } as CSSProperties;

export function Spotlight({ className, children, ...rest }: HTMLAttributes<HTMLDivElement>) {
  const { theme } = useTheme();
  return (
    <SpotlightCard
      theme={theme}
      spotlightColor={TOKEN.moss}
      intensity={theme === "dark" ? 0.16 : 0.1}
      spotlightSize={260}
      borderGlow={0.5}
      flare={false}
      style={GROUND}
      className={cn("!rounded-card !p-0 !shadow-card transition-[translate,box-shadow] duration-200 hover:-translate-y-px hover:!shadow-lift", className)}
      {...rest}
    >
      {children}
    </SpotlightCard>
  );
}
