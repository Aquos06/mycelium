// Day or night. The choice (dark, light, or whatever the system is in) is kept in localStorage; the theme it comes
// to is written on <html data-theme>, which is all app/globals.css needs to re-point every token. THEME_SCRIPT does
// that once before the first paint (app/layout.tsx runs it inline), so a page never flashes the other theme;
// <ThemeSync> (components/ui/ThemeSync.tsx) keeps it true afterwards. No hooks here, so the server layout can
// import it; the hook is lib/use-theme.ts.

export type Theme = "dark" | "light";
export type ThemeChoice = Theme | "system";

export const THEME_KEY = "mycelium.theme";
export const DEFAULT_THEME: ThemeChoice = "dark";
/** The browser's own chrome (the phone's status bar) in each theme: the surface token's value. */
export const THEME_COLOR: Record<Theme, string> = { dark: "#101113", light: "#ffffff" };

export const SYSTEM_DARK = "(prefers-color-scheme: dark)";

/** Runs in <head>, before anything is painted. Plain ES5 in a string: it is not part of the bundle. */
export const THEME_SCRIPT = `(function(){try{var c=JSON.parse(localStorage.getItem(${JSON.stringify(THEME_KEY)})||"null")||${JSON.stringify(DEFAULT_THEME)};var t=c==="system"?(matchMedia(${JSON.stringify(SYSTEM_DARK)}).matches?"dark":"light"):c;document.documentElement.dataset.theme=t==="light"?"light":"dark"}catch(e){document.documentElement.dataset.theme="dark"}})()`;
