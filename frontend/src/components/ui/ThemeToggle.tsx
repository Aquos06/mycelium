"use client";

// The sun or the moon at the right end of every top bar: one press for the other theme. The three-way choice
// (dark, light, the system's) stays under Settings, This app.

import { Moon, Sun } from "lucide-react";
import { useTheme } from "@/lib/use-theme";
import { cn } from "@/lib/utils";

export function ThemeToggle({ className }: { className?: string }) {
  const { theme, setChoice } = useTheme();
  const dark = theme === "dark";
  const Icon = dark ? Sun : Moon;
  return (
    <button
      type="button"
      onClick={() => setChoice(dark ? "light" : "dark")}
      aria-label={dark ? "Switch to the light theme" : "Switch to the dark theme"}
      title={dark ? "Light theme" : "Dark theme"}
      className={cn("flex size-8 shrink-0 items-center justify-center rounded-btn border border-line text-ink2 hover:bg-hover hover:text-ink active:scale-95", className)}
    >
      <Icon className="size-4" strokeWidth={1.9} />
    </button>
  );
}
