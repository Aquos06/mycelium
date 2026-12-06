import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

vi.hoisted(() => {
  process.env.NEXT_PUBLIC_MOCK = "1";
});
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn(), back: vi.fn(), prefetch: vi.fn() }),
  usePathname: () => "/memory",
}));

import { Memory } from "@/components/screens/Memory";
import { MemoryNote } from "@/components/screens/MemoryNote";
import { MemorySummary } from "@/components/screens/MemorySummary";
import { mockBus } from "@/lib/mock";
import { renderScreen } from "./support";

const yesterday = new Date(Date.now() - 86_400_000).toISOString().slice(0, 10);

describe("Memory", () => {
  it("lists the notes by kind, each a link to the note with how much it holds", async () => {
    renderScreen(<Memory />, mockBus.all());
    const people = await screen.findByRole("region", { name: "People" });
    const mei = within(people).getByRole("link", { name: /mei/ });
    expect(mei).toHaveAttribute("href", "/memory/notes/mei");
    expect(mei).toHaveTextContent("小美");
    expect(mei).toHaveTextContent("2 facts");
    expect(within(people).getAllByRole("link").map((a) => a.textContent)).toHaveLength(2); // mei and jason
    expect(screen.getByRole("region", { name: "You" })).toHaveTextContent("hansen");
    expect(screen.getByRole("region", { name: "Modules" })).toHaveTextContent("budget");
    // a [[link]] inside a row reads as its words: the row is a link already
    expect(within(screen.getByRole("region", { name: "Routines" })).getAllByRole("link")).toHaveLength(1);
  });

  it("narrows the list as you type, by alias too", async () => {
    renderScreen(<Memory />, mockBus.all());
    await screen.findByRole("region", { name: "People" });
    await userEvent.type(screen.getByRole("textbox", { name: "Filter notes" }), "那家拉麵");
    expect(screen.getByRole("region", { name: "Places" })).toHaveTextContent("ramen-place-xinyi");
    expect(screen.queryByRole("region", { name: "People" })).not.toBeInTheDocument();
    expect(screen.getByText("1 of 8 notes")).toBeInTheDocument();
  });

  it("lists the summaries of a period, newest first, each a link to it", async () => {
    renderScreen(<Memory />, mockBus.all());
    await userEvent.click(screen.getByRole("tab", { name: "Days" }));
    const days = screen.getByRole("list", { name: "days summaries" });
    const links = await within(days).findAllByRole("link");
    expect(links).toHaveLength(2);
    expect(links[0]).toHaveAttribute("href", `/memory/days/${yesterday}`);
    expect(links[0]).toHaveTextContent("dinner with mei");
    await userEvent.click(screen.getByRole("tab", { name: "Weeks" }));
    expect(await within(screen.getByRole("list", { name: "weeks summaries" })).findByRole("link")).toHaveTextContent(/^Week \d+, \d{4}/);
  });

  it("searches as Main recalls: what was opened, and why", async () => {
    renderScreen(<Memory />, mockBus.all());
    await userEvent.click(screen.getByRole("tab", { name: "Search" }));
    await userEvent.type(screen.getByRole("textbox", { name: "Search memory" }), "what did 小美 do yesterday");
    await userEvent.click(screen.getByRole("button", { name: /Search/ }));
    const found = await screen.findByLabelText("Recalled");
    expect(within(found).getByText("小美 is an alias of mei")).toBeInTheDocument();
    expect(within(found).getByRole("link", { name: /^mei/ })).toHaveAttribute("href", "/memory/notes/mei");
    expect(within(found).getByRole("link", { name: /yesterday/ })).toHaveAttribute("href", `/memory/days/${yesterday}`);
    expect(found).toHaveTextContent("2 opened");
  });
});

describe("MemoryNote", () => {
  it("shows the note, its facts by day with where each came from, and its links both ways", async () => {
    renderScreen(<MemoryNote name="mei" />, mockBus.all());
    expect(await screen.findByRole("heading", { level: 1, name: "mei" })).toBeInTheDocument();
    expect(screen.getByText("also 小美")).toBeInTheDocument();
    const facts = screen.getByRole("region", { name: "Facts" });
    expect(within(facts).getAllByRole("listitem")).toHaveLength(2);
    expect(within(facts).getAllByText("from message 48213")).toHaveLength(1);
    // the fact's [[link]] goes to the note it names
    expect(within(facts).getByRole("link", { name: "ramen-place-xinyi" })).toHaveAttribute("href", "/memory/notes/ramen-place-xinyi");
    expect(within(screen.getByRole("region", { name: "Names" })).getByRole("link", { name: /ramen-place-xinyi/ })).toBeInTheDocument();
    const namedBy = screen.getByRole("region", { name: "Named by" });
    expect(within(namedBy).getAllByRole("link").map((a) => a.getAttribute("href"))).toEqual([
      "/memory/notes/climbing",
      "/memory/notes/ramen-place-xinyi",
    ]);
  });

  it("a link to a note that does not exist yet is words, not a link", async () => {
    renderScreen(<MemoryNote name="hansen" />, mockBus.all());
    await screen.findByRole("heading", { level: 1, name: "hansen" });
    expect(screen.getByTitle("no note named taipei yet")).toHaveTextContent("taipei");
    expect(within(screen.getByRole("region", { name: "Names" })).getByText("no note yet")).toBeInTheDocument();
  });

  it("says when memory has no such note", async () => {
    renderScreen(<MemoryNote name="nobody" />, mockBus.all());
    expect(await screen.findByRole("alert")).toHaveTextContent("no note named 'nobody'");
  });
});

describe("MemorySummary", () => {
  it("shows the day as written and what each note got that day", async () => {
    renderScreen(<MemorySummary period="day" id={yesterday} />, mockBus.all());
    expect(await screen.findByRole("heading", { level: 1 })).toHaveTextContent(new Date(`${yesterday}T00:00:00Z`).getUTCDate().toString());
    const meis = screen.getAllByRole("link", { name: "mei" }); // in the text, in what the notes got, in the names
    expect(meis.length).toBeGreaterThanOrEqual(2);
    expect(meis.every((a) => a.getAttribute("href") === "/memory/notes/mei")).toBe(true);
    const got = screen.getByRole("region", { name: "What the notes got" });
    expect(within(got).getAllByRole("listitem").map((li) => li.querySelector("a")?.textContent)).toEqual([
      "climbing",
      "hansen",
      "mei",
      "ramen-place-xinyi",
    ]);
  });

  it("says when there is no summary for it", async () => {
    renderScreen(<MemorySummary period="month" id="1999-01" />, mockBus.all());
    expect(await screen.findByRole("alert")).toHaveTextContent("no month summary for 1999-01");
  });
});
