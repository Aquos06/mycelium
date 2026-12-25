// Token colours as values, for a component that takes a colour as a prop and not as a class: React Bits' components
// (components/reactbits).
//
//   TOKEN   the token itself, as a CSS variable. For every prop that ends up in CSS (a background, a custom
//           property, a color-mix), so it follows the theme with no code.
//   SHEEN   the two hex values Shiny Text needs per theme: it parses its colours to blend them in script, which a
//           CSS variable cannot be. The same values as app/globals.css; lib/__tests__/designlaws.unit.test.ts holds
//           them to it.

import type { Theme } from "./theme";

const v = <T extends string>(name: T) => `var(--color-${name})` as const;

export const TOKEN = {
  surface: v("surface"),
  sunken: v("sunken"),
  line: v("line"),
  ink: v("ink"),
  ink1: v("ink1"),
  ink2: v("ink2"),
  ink3: v("ink3"),
  ink4: v("ink4"),
  onInk: v("on-ink"),
  moss: v("moss"),
  red: v("red"),
  white: v("white"),
} as const;

export const SHEEN: Record<Theme, { ink3: string; ink: string }> = {
  light: { ink3: "#8d8d98", ink: "#0f0f12" },
  dark: { ink3: "#858a94", ink: "#f7f8f8" },
};
