"use client";

// Keeps <html data-theme> and the browser's own chrome colour in step with the chosen theme (lib/theme.ts): after
// a change in Settings, the command palette, another tab, or the system going dark. Draws nothing.

import { useEffect } from "react";
import { THEME_COLOR } from "@/lib/theme";
import { useTheme } from "@/lib/use-theme";

export function ThemeSync() {
  const { theme } = useTheme();
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    document.querySelector('meta[name="theme-color"]')?.setAttribute("content", THEME_COLOR[theme]);
  }, [theme]);
  return null;
}
