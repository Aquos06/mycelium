"use client";

// The theme as a hook: the stored choice, and what it comes to right now (lib/theme.ts has the rest).

import { useSyncExternalStore } from "react";
import { useStored } from "./storage";
import { DEFAULT_THEME, SYSTEM_DARK, THEME_KEY, type Theme, type ThemeChoice } from "./theme";

function onSystem(cb: () => void) {
  const mq = window.matchMedia(SYSTEM_DARK);
  mq.addEventListener("change", cb);
  return () => mq.removeEventListener("change", cb);
}
const systemDark = () => window.matchMedia(SYSTEM_DARK).matches;

/** The choice, the theme it comes to right now, and the setter. */
export function useTheme(): { choice: ThemeChoice; theme: Theme; setChoice: (c: ThemeChoice) => void } {
  const [stored, setChoice] = useStored<ThemeChoice>(THEME_KEY, DEFAULT_THEME);
  const choice: ThemeChoice = stored === "light" || stored === "system" ? stored : "dark";
  const sysDark = useSyncExternalStore(onSystem, systemDark, () => true);
  const theme: Theme = choice === "system" ? (sysDark ? "dark" : "light") : choice;
  return { choice, theme, setChoice };
}
