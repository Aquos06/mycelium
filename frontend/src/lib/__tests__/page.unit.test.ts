import { describe, expect, it } from "vitest";
import { PAGE_HEIGHT, PAGE_POLICY, PAGE_SANDBOX, pageDocument, pageHeight, scriptJson } from "@/lib/page";

describe("a page's frame", () => {
  it("may run scripts and nothing else", () => {
    expect(PAGE_SANDBOX).toBe("allow-scripts"); // never allow-same-origin: with scripts it would undo the sandbox
    expect(PAGE_POLICY).toContain("default-src 'none'");
    expect(PAGE_POLICY).toContain("webrtc 'block'");
    expect(pageDocument('<link rel="dns-prefetch" href="//x.test"><p>a</p>', null)).not.toContain("<link");
    expect(PAGE_POLICY).not.toMatch(/https?:|\*|connect-src/); // nothing by address, and fetch falls to default-src
  });

  it("puts the policy before anything the page wrote, then the theme, the data and the page", () => {
    const doc = pageDocument("<p id='x'>hi</p>", { a: 1 }, { "--ink": "#111", "--bg": "#fff" }, "Inter, sans-serif");
    const at = (s: string) => doc.indexOf(s);
    expect(at("Content-Security-Policy")).toBeGreaterThan(0);
    expect(at("Content-Security-Policy")).toBeLessThan(at("<style>"));
    expect(at("<style>")).toBeLessThan(at('window.DATA={"a":1}'));
    expect(at('window.DATA={"a":1}')).toBeLessThan(at("<p id='x'>hi</p>"));
    expect(doc).toContain("--ink:#111;--bg:#fff");
    expect(doc).toContain("Inter, sans-serif");
    expect(doc).toContain(PAGE_HEIGHT);
  });

  it("hands data over so that nothing in it can end the script or the style", () => {
    expect(scriptJson({ note: "</script><script>alert(1)</script>" })).not.toContain("<");
    expect(JSON.parse(scriptJson({ note: "</script>", n: [1, null] }))).toEqual({ note: "</script>", n: [1, null] });
    expect(scriptJson(undefined)).toBe("null");
    expect(scriptJson("a\u2028b")).toBe('"a\\u2028b"');
    const doc = pageDocument("<p></p>", null, { "--ink": "red}</style><script>x()</script>" }, "x;} body{display:none");
    expect(doc).not.toContain("<script>x()");
    expect(doc).not.toContain("body{display:none");
  });

  it("takes a height the frame reports only within reason", () => {
    expect(pageHeight(412.2)).toBe(413);
    expect(pageHeight(3)).toBe(120);
    expect(pageHeight(99999)).toBe(1600);
    expect(pageHeight("400")).toBeNull();
    expect(pageHeight(Number.NaN)).toBeNull();
  });
});
