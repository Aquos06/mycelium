// The structure, enforced as a test. Every rule here is one someone would otherwise re-break in six months.

import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

const SRC = join(process.cwd(), "src");

function walk(dir: string, out: string[] = []): string[] {
  for (const name of readdirSync(dir)) {
    const p = join(dir, name);
    if (statSync(p).isDirectory()) walk(p, out);
    else if (/\.(ts|tsx|css)$/.test(name)) out.push(p);
  }
  return out;
}

const FILES = walk(SRC);
const rel = (p: string) => p.slice(SRC.length + 1);
/** Source with comments stripped, so a law does not trip on its own explanation. */
const code = (p: string) =>
  readFileSync(p, "utf8")
    .replace(/\/\*[\s\S]*?\*\//g, "")
    .replace(/^\s*\/\/.*$/gm, "");
const CODE = FILES.filter((p) => !rel(p).includes("__tests__"));
const files = (prefix: string) => CODE.filter((p) => rel(p).startsWith(prefix));

describe("the network", () => {
  it("is touched only in lib/api", () => {
    const offenders = CODE.filter((p) => !rel(p).startsWith("lib/api/") && /\bfetch\(|new WebSocket\(/.test(code(p))).map(rel);
    // lib/bus.tsx owns the one socket; that is its whole job.
    expect(offenders).toEqual(["lib/bus.tsx"]);
  });

  it("components call lib/queries or lib/auth, never lib/api", () => {
    const offenders = files("components/")
      .filter((p) => /from "@\/lib\/api/.test(code(p)))
      .map(rel);
    expect(offenders).toEqual([]);
  });

  it("the barrels are the public surface: no import reaches inside lib/api, lib/queries or lib/schemas", () => {
    const offenders = CODE.filter((p) => {
      const r = rel(p);
      const inside = /from "@\/lib\/(api|queries|schemas)\/[^"]+"/.test(code(p));
      // lib/mock reads the token store straight from client.ts: going through the barrel would import
      // lib/api, whose thunks import lib/mock, a cycle at module load.
      return inside && !r.startsWith("lib/api/") && !r.startsWith("lib/queries/") && !r.startsWith("lib/schemas/") && !r.startsWith("lib/mock/");
    }).map(rel);
    expect(offenders).toEqual([]);
  });
});

describe("the fixtures", () => {
  it("are imported lazily, and only by lib/api thunks and the bus", () => {
    const offenders = CODE.filter((p) => {
      const r = rel(p);
      if (r.startsWith("lib/mock/")) return false;
      const src = code(p);
      const staticImport = /^import [^;]*from "@\/lib\/mock"/m.test(src);
      const lazy = /import\("@\/lib\/mock"\)/.test(src);
      const allowed = r.startsWith("lib/api/") || r === "lib/bus.tsx";
      return staticImport || (lazy && !allowed);
    }).map(rel);
    expect(offenders).toEqual([]);
  });
});

describe("colour", () => {
  // components/reactbits is React Bits' own source, installed as it is published (its defaults are its own):
  // our components give it colours from lib/palette, which the next law holds to the tokens.
  it("comes from the tokens: no hex literal in a component", () => {
    const offenders = files("components/")
      .filter((p) => !rel(p).startsWith("components/reactbits/"))
      .filter((p) => /#[0-9a-fA-F]{3,8}\b/.test(code(p)))
      .map(rel);
    expect(offenders).toEqual([]);
  });

  const css = readFileSync(join(SRC, "app/globals.css"), "utf8");
  const [day, night] = css.split('[data-theme="dark"] {');
  const token = (sheet: string, name: string) => new RegExp(`--color-${name}:\\s*(#[0-9a-f]{6})`).exec(sheet)?.[1];

  it("lib/palette.ts names tokens that exist, and its sheen carries their values by day and by night", async () => {
    const { TOKEN, SHEEN } = await import("@/lib/palette");
    for (const ref of Object.values(TOKEN)) {
      const name = /^var\(--color-([a-z0-9-]+)\)$/.exec(ref)?.[1];
      expect(name && token(day, name), ref).toBeTruthy();
    }
    for (const [name, value] of Object.entries(SHEEN.light)) expect(token(day, name), name).toBe(value);
    for (const [name, value] of Object.entries(SHEEN.dark)) expect(token(night, name), name).toBe(value);
  });

  it("lib/theme.ts gives the browser's chrome the surface's colour in each theme", async () => {
    const { THEME_COLOR } = await import("@/lib/theme");
    expect(THEME_COLOR.light).toBe(token(day, "surface"));
    expect(THEME_COLOR.dark).toBe(token(night, "surface"));
  });

  it("night re-points only tokens that day declares", () => {
    const names = (sheet: string) => [...sheet.matchAll(/^\s*(--(?:color|shadow)-[a-z0-9-]+):/gm)].map((m) => m[1]);
    const declared = new Set(names(day));
    expect(names(night.split("}")[0]).filter((n) => !declared.has(n))).toEqual([]);
  });

  it("lib/domains.ts names each domain's hue as its token", () => {
    const domains = code(join(SRC, "lib/domains.ts"));
    for (const [d, t] of [
      ["sense", "sense"],
      ["brain", "brain"],
      ["mod", "moss"],
      ["build", "build"],
      ["sys", "sys"],
      ["out", "out"],
      ["rpc", "rpc"],
    ]) {
      expect(domains, d).toContain(`${d}: { ...hue("${t}")`);
      expect(token(day, t), t).toBeTruthy();
      expect(token(day, `${t}-soft`), t).toBeTruthy();
    }
  });
});

describe("the screens", () => {
  it("every route renders a screen from components/screens, and every screen has a route", () => {
    const pages = walk(join(SRC, "app")).filter((p) => p.endsWith("page.tsx"));
    const screens = readdirSync(join(SRC, "components/screens")).filter((n) => !n.startsWith("__"));
    const rendered = new Set<string>();
    for (const p of pages) {
      const m = /@\/components\/screens\/(\w+)/.exec(readFileSync(p, "utf8"));
      if (m) rendered.add(m[1]);
    }
    expect([...rendered].sort()).toEqual(screens.sort());
  });

  it("the gateway's API version appears in one place", () => {
    const offenders = CODE.filter((p) => rel(p) !== "lib/api/client.ts" && /["`]\/api\/v1/.test(code(p))).map(rel);
    expect(offenders).toEqual([]);
  });
});
