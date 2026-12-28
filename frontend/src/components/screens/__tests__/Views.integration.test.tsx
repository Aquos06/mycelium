import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.hoisted(() => {
  process.env.NEXT_PUBLIC_MOCK = "1";
});
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn(), back: vi.fn(), prefetch: vi.fn() }),
  usePathname: () => "/views",
}));

import { ModuleDetail } from "@/components/screens/ModuleDetail";
import { Views } from "@/components/screens/Views";
import { Blocks } from "@/components/ui/blocks";
import { MOCK_SAVE_IT, mockBus, mockFeedback, mockKeptViews, mockSendChat, resetMockViews } from "@/lib/mock";
import { blockSchema, type BusEvent } from "@/lib/schemas";
import { hold, renderScreen } from "./support";

beforeEach(() => resetMockViews());

const row = (name: RegExp) => screen.findByRole("button", { name });

describe("Views", () => {
  it("lists what was kept: whose data, what it draws, the period, and whether it can be shown", async () => {
    renderScreen(<Views />, mockBus.all());
    const kept = screen.getByRole("region", { name: "Kept views" });
    const channel = await within(kept).findByRole("button", { name: /By channel/ });
    expect(channel).toHaveTextContent("hello");
    expect(channel).toHaveTextContent("Bars, two periods");
    expect(channel).toHaveTextContent("This month vs last month");
    expect(channel).toHaveTextContent("Live");
    const beds = within(kept).getByRole("button", { name: /Beds watered/ });
    expect(beds).toHaveTextContent("garden");
    expect(beds).toHaveTextContent("Can't show");
  });

  it("a row opens to the view itself, with how far each name moved; one that cannot be shown says why", async () => {
    renderScreen(<Views />, mockBus.all());
    await userEvent.click(await row(/By channel/));
    const bars = screen.getByRole("list", { name: "By channel · this month vs last month" });
    expect(within(bars).getAllByRole("listitem")[0]).toHaveTextContent(/web.*214.*\+30%.*165/);
    expect(within(bars).getAllByRole("listitem")[2]).toHaveTextContent(/voice.*47.*new/);
    expect(screen.getByText("show my by channel")).toBeInTheDocument();
    await userEvent.click(await row(/Beds watered/)); // one open at a time
    expect(screen.queryByRole("list", { name: /this month vs last month/ })).not.toBeInTheDocument();
    expect(screen.getByText("garden is not running: there is no one to ask")).toBeInTheDocument();
  });

  it("a view over a period can be looked at over another, and the row still says what was kept", async () => {
    renderScreen(<Views />, mockBus.all());
    await userEvent.click(await row(/By channel/));
    const periods = screen.getByRole("radiogroup", { name: "Period of By channel" });
    expect(within(periods).getByRole("radio", { name: "Month" })).toBeChecked(); // its own
    await userEvent.click(within(periods).getByRole("radio", { name: "Year" }));
    expect(await screen.findByRole("list", { name: "By channel · this year vs last year" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /By channel/, expanded: true })).toHaveTextContent("This month vs last month");
    await userEvent.click(within(periods).getByRole("radio", { name: "Month" })); // back to its own: the list's drawing
    expect(await screen.findByRole("list", { name: "By channel · this month vs last month" })).toBeInTheDocument();
  });

  it("holding Delete takes the view away; a tap does not", async () => {
    renderScreen(<Views />, mockBus.all());
    await userEvent.click(await row(/By channel/));
    const del = screen.getByRole("button", { name: "Delete the view By channel" });
    await userEvent.click(del);
    expect(mockKeptViews().views).toHaveLength(2);
    await hold(del);
    await waitFor(() => expect(screen.queryByRole("button", { name: /By channel/ })).not.toBeInTheDocument());
    expect(mockKeptViews().views.map((v) => v.id)).toEqual(["beds"]);
    expect(screen.getByRole("button", { name: /Beds watered/ })).toBeInTheDocument();
  });

  it("says how to keep one when nothing is kept", async () => {
    for (const v of mockKeptViews().views) (await import("@/lib/mock")).mockDeleteKeptView(v.module, v.id);
    renderScreen(<Views />, mockBus.all());
    expect(await screen.findByText(/Nothing kept yet/)).toHaveTextContent("save a pie of my spending by category");
  });
});

describe("a view kept in chat", () => {
  it("asking for a pie draws it with a card, and Save it puts it under Views and on its module's page", async () => {
    vi.useFakeTimers();
    const said: BusEvent[] = [];
    const stop = mockBus.subscribe((e) => void said.push(e));
    mockSendChat("save a pie of my messages by channel", "web");
    await vi.advanceTimersByTimeAsync(2000);
    const card = said.find((e) => e.subject === "out.ask")!;
    expect(card.data.choices).toEqual([MOCK_SAVE_IT, "Not now"]);
    expect((card.data.blocks as { chart: string }[])[0].chart).toBe("pie");
    expect(mockKeptViews().views.map((v) => v.id)).toEqual(["by_channel", "beds"]); // nothing kept until the tap
    mockFeedback(String(card.data.ref), "web", { answer: MOCK_SAVE_IT });
    await vi.advanceTimersByTimeAsync(2000);
    stop();
    vi.useRealTimers();
    expect(said.at(-1)!.data.text).toMatch(/^Saved "Messages pie"/);
    expect(mockKeptViews().views.map((v) => v.id)).toEqual(["by_channel", "beds", "messages_pie"]);

    renderScreen(<ModuleDetail name="hello" />, mockBus.all());
    const data = await screen.findByRole("region", { name: "Data" });
    expect(await within(data).findByRole("img", { name: /Messages by channel by Channel: web 214 \(52%\)/ })).toBeInTheDocument();
  });
});

describe("a pie", () => {
  const pie = blockSchema.parse({
    kind: "chart",
    chart: "pie",
    title: "Where it went",
    x: { key: "category", label: "Category", format: "text" },
    series: [{ key: "total", label: "Total", format: "money", prefix: "NT$" }],
    points: [
      { x: { v: "food", s: "food" }, y: [{ v: 1820, s: "NT$1,820" }] },
      { x: { v: "coffee", s: "coffee" }, y: [{ v: 740, s: "NT$740" }] },
      { x: { v: null, s: "Other" }, y: [{ v: 40, s: "NT$40" }], other: true },
    ],
    total: 9,
  });

  it("is a ring with the largest share in the middle and every part named beside it", () => {
    renderScreen(<Blocks blocks={[pie]} />, []);
    const ring = screen.getByRole("img", { name: "Where it went by Category: food NT$1,820 (70%), coffee NT$740 (28%), Other NT$40 (2%)" });
    expect(ring.querySelectorAll("circle")).toHaveLength(3);
    const legend = screen.getByRole("list", { name: "Legend" });
    expect(within(legend).getAllByRole("listitem").map((li) => li.textContent)).toEqual(["foodNT$1,82070%", "coffeeNT$74028%", "OtherNT$402%"]);
    expect(screen.getByText("The largest 2 of 9, the rest as Other")).toBeInTheDocument();
  });

  it("has its table view like every chart", async () => {
    renderScreen(<Blocks blocks={[pie]} />, []);
    await userEvent.click(screen.getByRole("button", { name: "Table" }));
    expect(screen.getByRole("table", { name: "Where it went" })).toHaveTextContent("coffeeNT$740");
  });
});
