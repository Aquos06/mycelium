import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.hoisted(() => {
  process.env.NEXT_PUBLIC_MOCK = "1";
});
const router = vi.hoisted(() => ({ push: vi.fn(), replace: vi.fn(), back: vi.fn(), prefetch: vi.fn() }));
vi.mock("next/navigation", () => ({
  useRouter: () => router,
  usePathname: () => "/memory",
}));

import { Memory } from "@/components/screens/Memory";
import { MemoryNote } from "@/components/screens/MemoryNote";
import { MemorySummary } from "@/components/screens/MemorySummary";
import { mockBus } from "@/lib/mock";
import { resetMockMemory } from "@/lib/mock/memory";
import { renderScreen, hold } from "./support";

const yesterday = new Date(Date.now() - 86_400_000).toISOString().slice(0, 10);

beforeEach(() => {
  resetMockMemory(); // an edit in one test is not there in the next
  router.replace.mockClear();
});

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
    await userEvent.click(screen.getByRole("radio", { name: "Days" }));
    const days = screen.getByRole("list", { name: "days summaries" });
    const links = await within(days).findAllByRole("link");
    expect(links).toHaveLength(2);
    expect(links[0]).toHaveAttribute("href", `/memory/days/${yesterday}`);
    expect(links[0]).toHaveTextContent("dinner with mei");
    await userEvent.click(screen.getByRole("radio", { name: "Weeks" }));
    expect(await within(screen.getByRole("list", { name: "weeks summaries" })).findByRole("link")).toHaveTextContent(/^Week \d+, \d{4}/);
  });

  it("searches as Main recalls: what was opened, and why", async () => {
    renderScreen(<Memory />, mockBus.all());
    await userEvent.click(screen.getByRole("radio", { name: "Search" }));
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

describe("MemoryNote, put right by hand", () => {
  it("fixes a fact: the row becomes fields, and the saved fact is told by you", async () => {
    renderScreen(<MemoryNote name="mei" />, mockBus.all());
    const facts = await screen.findByRole("region", { name: "Facts" });
    await userEvent.click(within(facts).getAllByRole("button", { name: "Edit fact" })[0]);
    const form = within(facts).getByRole("form", { name: "Edit fact" });
    const text = within(form).getByRole("textbox", { name: "What it says" });
    expect(text).toHaveValue("dinner at [[ramen-place-xinyi]], she's moving to Tainan in Dec");
    expect(within(form).getByRole("button", { name: "Save" })).toBeDisabled(); // nothing changed yet
    await userEvent.clear(text);
    await userEvent.type(text, "dinner at [[[[ramen-place-xinyi]], moving in January");
    await userEvent.click(within(form).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(within(facts).queryByRole("form")).not.toBeInTheDocument());
    expect(within(facts).getByText(/moving in January/)).toBeInTheDocument();
    expect(within(facts).getByText("told by you")).toBeInTheDocument();
    expect(within(facts).queryByText("from message 48213")).not.toBeInTheDocument();
    expect(within(facts).getByRole("link", { name: "ramen-place-xinyi" })).toBeInTheDocument(); // still a link
  });

  it("removes a fact only on the second click", async () => {
    renderScreen(<MemoryNote name="mei" />, mockBus.all());
    const facts = await screen.findByRole("region", { name: "Facts" });
    await userEvent.click(within(facts).getAllByRole("button", { name: "Remove fact" })[1]);
    expect(within(facts).getAllByRole("listitem")).toHaveLength(2);
    await userEvent.click(within(facts).getByRole("button", { name: "Remove?" }));
    await waitFor(() => expect(within(facts).getAllByRole("listitem")).toHaveLength(1));
    expect(within(facts).queryByText(/Project Hail Mary/)).not.toBeInTheDocument();
    expect(screen.getByText("1 fact, newest first")).toBeInTheDocument();
  });

  it("edits what the note is now and its other names", async () => {
    renderScreen(<MemoryNote name="mei" />, mockBus.all());
    await screen.findByRole("heading", { level: 1, name: "mei" });
    await userEvent.click(screen.getByRole("button", { name: "Edit" }));
    const form = screen.getByRole("form", { name: "Edit note" });
    const names = within(form).getByRole("textbox", { name: /Other names/ });
    expect(names).toHaveValue("小美");
    await userEvent.type(names, ", 美美");
    const state = within(form).getByRole("textbox", { name: "What it is now" });
    await userEvent.clear(state);
    await userEvent.type(state, "Friend from the gym, now in Tainan.");
    await userEvent.click(within(form).getByRole("button", { name: "Save" }));
    expect(await screen.findByText("also 小美, 美美")).toBeInTheDocument();
    expect(screen.getByText("Friend from the gym, now in Tainan.")).toBeInTheDocument();
    expect(screen.queryByRole("form")).not.toBeInTheDocument();
  });

  it("a name another note answers to is refused, and the form stays open with why", async () => {
    renderScreen(<MemoryNote name="mei" />, mockBus.all());
    await screen.findByRole("heading", { level: 1, name: "mei" });
    await userEvent.click(screen.getByRole("button", { name: "Edit" }));
    const form = screen.getByRole("form", { name: "Edit note" });
    await userEvent.type(within(form).getByRole("textbox", { name: /Other names/ }), ", jason");
    await userEvent.click(within(form).getByRole("button", { name: "Save" }));
    expect(await within(form).findByRole("alert")).toHaveTextContent("'jason' is already a name of the note jason");
  });

  it("merges the note into another after a dialog, and goes to the note that stays", async () => {
    renderScreen(<MemoryNote name="jason" />, mockBus.all());
    await screen.findByRole("heading", { level: 1, name: "jason" });
    await userEvent.click(screen.getByRole("button", { name: "Merge into another note…" }));
    const dialog = await screen.findByRole("alertdialog");
    expect(within(dialog).getByRole("button", { name: "Merge" })).toBeDisabled(); // no note chosen
    const choose = within(dialog).getByRole("combobox", { name: "Merge into" });
    await within(choose).findByRole("option", { name: /^mei/ });
    expect(within(choose).queryByRole("option", { name: /budget/ })).not.toBeInTheDocument(); // a module's note
    expect(within(choose).queryByRole("option", { name: /^jason/ })).not.toBeInTheDocument();
    await userEvent.selectOptions(choose, "mei");
    await userEvent.click(within(dialog).getByRole("button", { name: "Merge into mei" }));
    await waitFor(() => expect(router.replace).toHaveBeenCalledWith("/memory/notes/mei"));
  });

  it("deletes the note after a dialog and goes back to Memory", async () => {
    renderScreen(<MemoryNote name="bike" />, mockBus.all());
    await screen.findByRole("heading", { level: 1, name: "bike" });
    await userEvent.click(screen.getByRole("button", { name: "Delete note…" }));
    const dialog = await screen.findByRole("alertdialog");
    expect(dialog).toHaveTextContent(".trash/");
    expect(router.replace).not.toHaveBeenCalled();
    await hold(within(dialog).getByRole("button", { name: "Delete bike" }));
    await waitFor(() => expect(router.replace).toHaveBeenCalledWith("/memory"));
  });

  it("your own note and a module's note cannot be merged or deleted", async () => {
    renderScreen(<MemoryNote name="hansen" />, mockBus.all());
    await screen.findByRole("heading", { level: 1, name: "hansen" });
    expect(screen.getAllByRole("button", { name: "Edit fact" }).length).toBeGreaterThan(0);
    expect(screen.queryByRole("region", { name: "Change" })).not.toBeInTheDocument();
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
