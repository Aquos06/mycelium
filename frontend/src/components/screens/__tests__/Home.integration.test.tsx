import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.hoisted(() => {
  process.env.NEXT_PUBLIC_MOCK = "1";
});
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn(), back: vi.fn(), prefetch: vi.fn() }),
  usePathname: () => "/",
}));

import { Home } from "@/components/screens/Home";
import { dropOn, place } from "@/components/screens/Home/Pinned";
import { mockBus, mockRpc, resetMockViews } from "@/lib/mock";
import type { HomeLayout } from "@/lib/schemas";
import { renderScreen } from "./support";

describe("Home", () => {
  beforeEach(() => {
    window.localStorage.clear();
    resetMockViews();
  });
  /** How Home is arranged, as Main keeps it. */
  const kept = () => mockRpc("rpc.main.layout", {}) as unknown as HomeLayout;

  it("greets by name, reads the bus, and shows what needs you", async () => {
    renderScreen(<Home />, mockBus.all());

    expect(await screen.findByRole("heading", { level: 1 })).toHaveTextContent(/Good \w+, Hansen/);
    const needs = screen.getByRole("region", { name: "Needs you" });
    expect(within(needs).getByText("Should I keep the Friday reminder for the garden watering?")).toBeInTheDocument();
    expect(within(needs).getByText(/Yesterday's notes are consolidated/)).toBeInTheDocument();

    const timeline = screen.getByRole("list", { name: "Timeline" });
    expect(within(timeline).getByText("You said “dinner with Mei at 7, remind me at 6” on telegram")).toBeInTheDocument();
    expect(within(timeline).getByText("Planned a reply and remembered it")).toBeInTheDocument();
    expect(within(timeline).queryByText(/trace\.plan/)).not.toBeInTheDocument(); // the machine's side only in raw mode

    // the alive tile and the senses come from the same events
    expect(await screen.findByText("hello")).toBeInTheDocument();
    expect(screen.getByTitle("telegram")).toHaveTextContent("Chat");
  });

  it("raw mode shows subjects instead of sentences", async () => {
    renderScreen(<Home />, mockBus.all());
    await screen.findByRole("list", { name: "Timeline" });
    await userEvent.click(screen.getByRole("button", { name: "raw bus" }));
    expect(screen.getAllByText("sense.chat").length).toBeGreaterThan(0);
  });

  it("answering a question publishes sense.feedback with the ask's ref", async () => {
    const before = mockBus.all().filter((e) => e.subject === "sense.feedback").length;
    renderScreen(<Home />, mockBus.all());
    const needs = await screen.findByRole("region", { name: "Needs you" });
    await userEvent.click(within(needs).getByRole("button", { name: "Keep it" }));
    await waitFor(() => {
      const fb = mockBus.all().filter((e) => e.subject === "sense.feedback");
      expect(fb).toHaveLength(before + 1);
      expect(fb.at(-1)!.data.answer).toBe("Keep it");
      expect(fb.at(-1)!.data.ref).toBe(mockBus.all().find((e) => e.subject === "out.ask")!.data.ref);
    });
  });

  it("a missing key for an active provider is a card; a missing one for a shadow is not", async () => {
    renderScreen(<Home />, mockBus.all());
    await screen.findByRole("region", { name: "Needs you" });
    // the fixture's planner slot is active on claude (key ok); openai (key missing) is neither active nor shadow
    await waitFor(() => expect(screen.queryByText(/OPENAI_API_KEY is not set/)).not.toBeInTheDocument());
  });

  it("place puts a key before another, or at the end, wherever it was", () => {
    expect(place(["a", "b", "c"], "c", "a")).toEqual(["c", "a", "b"]);
    expect(place(["a", "b", "c"], "a", null)).toEqual(["b", "c", "a"]);
    expect(place(["a", "b"], "x", "b")).toEqual(["a", "x", "b"]);
    expect(place(["a", "b"], "a", "gone")).toEqual(["b", "a"]);
    // dropped on another it takes that place, from either side
    expect(dropOn(["a", "b", "c"], "a", "c")).toEqual(["b", "c", "a"]);
    expect(dropOn(["a", "b", "c"], "c", "a")).toEqual(["c", "a", "b"]);
    expect(dropOn(["a", "b"], "x", "b")).toEqual(["a", "x", "b"]);
  });

  it("the sections of Home are dragged into another order, which is kept, and put back", async () => {
    const shown = (c: HTMLElement) => [...c.querySelectorAll<HTMLElement>("[data-section]")].map((s) => s.dataset.section);
    const { container, unmount } = renderScreen(<Home />, mockBus.all());
    await screen.findByRole("region", { name: "Your views" });
    expect(shown(container)).toEqual(["hero", "needs", "views", "today", "side"]);

    await userEvent.click(screen.getByRole("button", { name: "Arrange Home" }));
    // Today's handle dropped on Needs you: Today takes its place
    fireEvent.dragStart(screen.getByText("Today", { selector: "[draggable] span" }).parentElement!);
    fireEvent.drop(container.querySelector("[data-section=needs]")!);
    await waitFor(() => expect(shown(container)).toEqual(["hero", "today", "needs", "views", "side"])); // shown
    await waitFor(() => expect(kept().sections).toEqual(["hero", "today", "needs", "views", "side"])); // and Main has it

    await userEvent.click(screen.getByRole("button", { name: "Move Greeting and composer down" }));
    await waitFor(() => expect(kept().sections).toEqual(["today", "hero", "needs", "views", "side"]));

    // another browser (nothing of its own kept) opens Home as it was arranged
    unmount();
    window.localStorage.clear();
    const again = renderScreen(<Home />, mockBus.all());
    await waitFor(() => expect(shown(again.container)).toEqual(["today", "hero", "needs", "views", "side"]));

    await userEvent.click(screen.getByRole("button", { name: "Arrange Home" }));
    await userEvent.click(screen.getByRole("button", { name: "Back to how it was" }));
    expect(shown(again.container)).toEqual(["hero", "needs", "views", "today", "side"]);
  });

  it("a section is hidden, stays hidden when Arrange is closed, and is shown again", async () => {
    renderScreen(<Home />, mockBus.all());
    await screen.findByRole("list", { name: "Timeline" });
    await userEvent.click(screen.getByRole("button", { name: "Arrange Home" }));
    await userEvent.click(screen.getByRole("button", { name: "Hide Today" }));
    await waitFor(() => expect(kept().hidden).toEqual(["today"]));
    expect(screen.queryByRole("list", { name: "Timeline" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Show Today" })).toBeInTheDocument(); // still there to bring back

    await userEvent.click(screen.getAllByRole("button", { name: "Done" }).at(-1)!); // Home's own, under the views' one
    expect(screen.queryByRole("region", { name: "Today" })).not.toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 1 })).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Arrange Home" }));
    await userEvent.click(screen.getByRole("button", { name: "Show Today" }));
    expect(await screen.findByRole("list", { name: "Timeline" })).toBeInTheDocument();
  });

  it("a kept view is dragged onto Home, stays there, and is taken off again", async () => {
    renderScreen(<Home />, mockBus.all());
    const mine = await screen.findByRole("region", { name: "Your views" });
    expect(within(mine).getByText(/None on Home yet/)).toBeInTheDocument();

    await userEvent.click(within(mine).getByRole("button", { name: "Arrange" }));
    const tray = within(mine).getByRole("group", { name: "Kept views not on Home" });
    const onHome = within(mine).getByRole("list", { name: "Views on Home" });

    // dragged in from the tray
    fireEvent.dragStart(within(tray).getByRole("button", { name: "By channel" }));
    fireEvent.drop(onHome);
    await waitFor(() => expect(kept().views).toEqual(["hello.by_channel"]));
    expect(onHome.children).toHaveLength(1); // its cards, not the rows a chart lists inside one

    // the other by its button, then moved to the front
    await userEvent.click(within(tray).getByRole("button", { name: "Beds watered" }));
    await waitFor(() => expect(kept().views).toEqual(["hello.by_channel", "garden.beds"]));
    expect(within(onHome).getByRole("alert")).toHaveTextContent("garden is not running"); // one that cannot be shown says why
    await userEvent.click(within(onHome).getByRole("button", { name: "Move Beds watered earlier" }));
    await waitFor(() => expect(kept().views).toEqual(["garden.beds", "hello.by_channel"]));

    // dragged back to the tray: off Home
    fireEvent.dragStart(onHome.children[0]);
    fireEvent.drop(tray);
    await waitFor(() => expect(kept().views).toEqual(["hello.by_channel"]));
  });
});
