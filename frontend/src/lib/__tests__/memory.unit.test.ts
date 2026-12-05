import { describe, expect, it } from "vitest";
import { byKind, matching, periodTitle, pieces, recalled, sourceWord } from "@/lib/memory";
import type { NoteRow } from "@/lib/schemas";

const row = (name: string, type: string, extra: Partial<NoteRow> = {}): NoteRow => ({
  name,
  path: `${name}.md`,
  type,
  aliases: [],
  summary: "",
  facts: 0,
  last_day: null,
  ...extra,
});

describe("memory's text", () => {
  it("cuts [[links]] out of the text, each with its note's name and the words it shows", () => {
    expect(pieces("dinner with [[mei]] at [[people/Ramen-Place|the ramen place]].")).toEqual([
      { text: "dinner with " },
      { name: "mei", label: "mei" },
      { text: " at " },
      { name: "ramen-place", label: "the ramen place" },
      { text: "." },
    ]);
    expect(pieces("[[mei#moving]]")).toEqual([{ name: "mei", label: "mei" }]);
    expect(pieces("no links here")).toEqual([{ text: "no links here" }]);
    expect(pieces("a [[broken link")).toEqual([{ text: "a [[broken link" }]);
  });
});

describe("the notes list", () => {
  it("groups by kind in the page's order, an unknown kind last", () => {
    const groups = byKind([row("mei", "person"), row("hansen", "self"), row("x", "gadget"), row("ramen", "place"), row("jason", "person")]);
    expect(groups.map((g) => [g.title, g.notes.map((n) => n.name)])).toEqual([
      ["You", ["hansen"]],
      ["People", ["mei", "jason"]],
      ["Places", ["ramen"]],
      ["gadget", ["x"]],
    ]);
  });

  it("narrows to notes holding every word typed, in the name, an alias or what it says", () => {
    const notes = [row("mei", "person", { aliases: ["小美"], summary: "Friend from the climbing gym" }), row("jason", "person", { summary: "Works with Hansen" })];
    expect(matching(notes, "").map((n) => n.name)).toEqual(["mei", "jason"]);
    expect(matching(notes, "小美").map((n) => n.name)).toEqual(["mei"]);
    expect(matching(notes, "climbing FRIEND").map((n) => n.name)).toEqual(["mei"]);
    expect(matching(notes, "climbing hansen")).toEqual([]);
  });
});

describe("periods and sources in words", () => {
  it.each([
    ["day", "2026-10-14", "Wed 14 Oct 2026"],
    ["week", "2026-W42", "Week 42, 2026"],
    ["month", "2026-10", "October 2026"],
    ["month", "2026-13", "2026-13"],
    ["day", "yesterday", "yesterday"],
  ])("%s %s reads %s", (period, key, title) => {
    expect(periodTitle(period, key)).toBe(title);
  });

  it("says where a fact came from", () => {
    expect(sourceWord("ev:48213")).toBe("from message 48213");
    expect(sourceWord("hansen")).toBe("told by you");
    expect(sourceWord("consolidation")).toBe("from the nightly review");
    expect(sourceWord(null)).toBeNull();
  });

  it("finds the page for a file recall opened", () => {
    expect(recalled("people/mei.md")).toEqual({ kind: "note", name: "mei" });
    expect(recalled("hansen.md")).toEqual({ kind: "note", name: "hansen" });
    expect(recalled("summaries/2026/10/14.md")).toEqual({ kind: "summary", period: "day", key: "2026-10-14" });
    expect(recalled("summaries/2026/W42.md")).toEqual({ kind: "summary", period: "week", key: "2026-W42" });
    expect(recalled("summaries/2026/10.md")).toEqual({ kind: "summary", period: "month", key: "2026-10" });
    expect(recalled("nonsense")).toBeNull();
  });
});
