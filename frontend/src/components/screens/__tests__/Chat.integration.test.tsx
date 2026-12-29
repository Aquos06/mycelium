import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.hoisted(() => {
  process.env.NEXT_PUBLIC_MOCK = "1";
});
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn(), back: vi.fn(), prefetch: vi.fn() }),
  usePathname: () => "/chat/web",
}));

import { Chat } from "@/components/screens/Chat";
import { here } from "@/lib/chat";
import { mockBuilds, mockBus } from "@/lib/mock";
import { envelope, event, renderScreen } from "./support";

function aTurn() {
  const u = envelope("u1");
  const a = envelope("a1", "u1");
  const q = envelope("q1");
  return [
    event("sense.chat", { ...u, channel: "web", thread: "web", text: "what is running?" }),
    event("out.say", { ...a, channel: "web", thread: "web", text: "hello is running.\n\nbudget is building." }),
    event("trace.plan", { ...envelope("t1", "u1"), channel: "web", thread: "web", rounds: 1, tools: [{ name: "sys.list" }], cost_usd: 0.002, latency_ms: 640, error: null }),
    event("out.ask", { ...q, channel: "web", thread: "web", text: "Pause garden?", choices: ["Yes", "No"], ref: "q1" }),
    event("sense.chat", { ...envelope("tg"), channel: "telegram", thread: "web", text: "not this channel" }),
  ];
}

describe("Chat", () => {
  beforeEach(() => {
    window.localStorage.clear();
    here.reset();
  });

  it("renders a turn in order: you, the plan, the reply, then the question", () => {
    renderScreen(<Chat thread="web" />, aTurn());
    const kinds = [...document.querySelectorAll("[data-kind]")].map((el) => el.getAttribute("data-kind"));
    expect(kinds).toEqual(["user", "trace", "assistant", "ask"]);
    expect(screen.getByText("what is running?")).toBeInTheDocument();
    expect(screen.getByText("Planned with sys.list")).toBeInTheDocument();
    expect(screen.getByText("hello is running.")).toBeInTheDocument();
    expect(screen.getByText("budget is building.")).toBeInTheDocument();
    expect(screen.queryByText("not this channel")).not.toBeInTheDocument();
    expect(screen.getByRole("group", { name: "Pause garden?" })).toBeInTheDocument();
  });

  it("answers a question and votes on a reply through sense.feedback", async () => {
    renderScreen(<Chat thread="web" />, aTurn());
    const before = mockBus.all().filter((e) => e.subject === "sense.feedback").length;
    await userEvent.click(within(screen.getByRole("group", { name: "Pause garden?" })).getByRole("button", { name: "Yes" }));
    await userEvent.click(screen.getByRole("button", { name: "Good answer" }));
    await waitFor(() => {
      const fb = mockBus.all().filter((e) => e.subject === "sense.feedback").slice(before);
      expect(fb.map((e) => [e.data.ref, e.data.answer ?? e.data.vote])).toEqual([
        ["q1", "Yes"],
        ["a1", 1],
      ]);
    });
    expect(screen.getByRole("button", { name: "Good answer" })).toHaveAttribute("aria-pressed", "true");
  });

  it("shows the reply being written while your last message is unanswered, Planning… before the first piece", () => {
    const u = envelope("u2");
    const mine = [event("sense.chat", { ...u, ts: new Date().toISOString(), channel: "web", thread: "web", text: "what is running?" })];
    const { unmount } = renderScreen(<Chat thread="web" />, mine, "live", {});
    expect(screen.getByRole("status")).toHaveTextContent("Planning…");
    unmount();
    renderScreen(<Chat thread="web" />, mine, "live", { u2: { request: "r1", provider: "claude", text: "hello is run", thinking: "", done: false } });
    const live = screen.getByRole("status", { name: "Main is writing" });
    expect(live).toHaveTextContent("hello is run");
    expect(live).toHaveAttribute("data-kind", "stream");
    expect(screen.queryByText("Planning…")).not.toBeInTheDocument();
    expect(live.querySelector("[data-orb]")).not.toBeNull(); // an orb while it writes: the mark is for a reply that is there
    expect(live.querySelector("rect.fill-moss")).toBeNull(); // not the mark (ui/Logo)
  });

  it("shows what Main is doing as it does it: the call that is running, the ones done, one that failed", () => {
    const u = envelope("u9");
    const mine = [event("sense.chat", { ...u, ts: new Date().toISOString(), channel: "web", thread: "web", text: "how was my run?" })];
    const running = { cause: "u9", seq: 1, tool: "use_connector", text: "Asking strava: list_activities", state: "running" as const };
    const { restream } = renderScreen(<Chat thread="web" />, mine, "live", {}, { u9: [running] });
    const doing = screen.getByRole("list", { name: "What Main is doing" });
    expect(within(doing).getByRole("status")).toHaveTextContent("Asking strava: list_activities…");
    expect(screen.queryByText("Planning…")).not.toBeInTheDocument(); // the running step says more than that
    const next = [
      { ...running, state: "done" as const },
      { cause: "u9", seq: 2, tool: "ask_module", text: "Asking training-plan: log", state: "failed" as const },
    ];
    restream({}, { u9: next });
    const lines = within(screen.getByRole("list", { name: "What Main is doing" })).getAllByRole("listitem");
    expect(lines.map((l) => l.getAttribute("data-state"))).toEqual(["done", "failed"]);
    expect(lines[1]).toHaveTextContent("Asking training-plan: log · did not work");
    expect(screen.getByText("Planning…")).toBeInTheDocument(); // between two calls it is planning again
    restream({ u9: { request: "r1", provider: "claude", text: "Your run", thinking: "", done: false } }, { u9: next });
    expect(screen.getByRole("status", { name: "Main is writing" })).toHaveTextContent("Your run");
    expect(screen.getByRole("list", { name: "What Main is doing" })).toBeInTheDocument(); // they stay until the reply lands
  });

  it("shows the thinking in place of Planning…, then folds it away once the reply is being written", async () => {
    const u = envelope("u4");
    const mine = [event("sense.chat", { ...u, ts: new Date().toISOString(), channel: "web", thread: "web", text: "hi" })];
    const { unmount } = renderScreen(<Chat thread="web" />, mine, "live", {
      u4: { request: "r1", provider: "vllm", text: "", thinking: "The user says hi. Keep it short.", done: false },
    });
    const status = screen.getByRole("status", { name: "Main is thinking" });
    expect(status).toHaveTextContent("Thinking…");
    expect(status).not.toHaveTextContent("The user says hi."); // the text is shown, not announced frame by frame
    expect(screen.getByText("The user says hi. Keep it short.")).toHaveAttribute("aria-live", "off");
    expect(screen.queryByText("Planning…")).not.toBeInTheDocument();
    unmount();

    const { restream } = renderScreen(<Chat thread="web" />, mine, "live", {
      u4: { request: "r1", provider: "vllm", text: "Hi!", thinking: "The user says hi. Keep it short.", done: false },
    });
    expect(screen.getByRole("status", { name: "Main is writing" })).toHaveTextContent("Hi!");
    expect(screen.queryByRole("status", { name: "Main is thinking" })).not.toBeInTheDocument();
    expect(screen.queryByText("The user says hi. Keep it short.")).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Show thinking" }));
    expect(screen.getByText("The user says hi. Keep it short.")).toBeInTheDocument();

    // the next planner round thinks again, and once it writes, its thinking is folded, not left open
    restream({ u4: { request: "r2", provider: "vllm", text: "", thinking: "Saved. Now answer.", done: false } });
    expect(screen.getByRole("status", { name: "Main is thinking" })).toBeInTheDocument();
    restream({ u4: { request: "r2", provider: "vllm", text: "Done.", thinking: "Saved. Now answer.", done: false } });
    expect(screen.getByRole("button", { name: "Show thinking" })).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByText("Saved. Now answer.")).not.toBeInTheDocument();
  });

  it("takes blank lines for nothing: no empty bubble after the thinking, Planning… before any real thought", () => {
    const u = envelope("u5");
    const mine = [event("sense.chat", { ...u, ts: new Date().toISOString(), channel: "web", thread: "web", text: "hi" })];
    const { unmount } = renderScreen(<Chat thread="web" />, mine, "live", {
      u5: { request: "r1", provider: "vllm", text: "\n\n", thinking: "Remember the name first.", done: false },
    });
    expect(screen.getByRole("status", { name: "Main is thinking" })).toBeInTheDocument();
    expect(screen.getByText("Remember the name first.")).toBeInTheDocument();
    expect(screen.queryByRole("status", { name: "Main is writing" })).not.toBeInTheDocument();
    unmount();

    renderScreen(<Chat thread="web" />, mine, "live", { u5: { request: "r1", provider: "vllm", text: "", thinking: "\n", done: false } });
    expect(screen.getByRole("status")).toHaveTextContent("Planning…");
    expect(document.querySelector("[data-kind=thinking]")).toBeNull();
  });

  it("drops the live text once the reply itself is there", () => {
    const u = envelope("u3");
    const a = envelope("a3", "u3");
    const done = [
      event("sense.chat", { ...u, ts: new Date().toISOString(), channel: "web", thread: "web", text: "hi" }),
      event("out.say", { ...a, ts: new Date().toISOString(), channel: "web", thread: "web", text: "Hello there." }),
    ];
    renderScreen(<Chat thread="web" />, done, "live", { u3: { request: "r1", provider: "claude", text: "Hello th", thinking: "", done: true } });
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
    expect(screen.getByText("Hello there.")).toBeInTheDocument();
  });

  it("sending shows your message at once and asks the gateway", async () => {
    renderScreen(<Chat thread="web" />, []);
    const before = mockBus.all().filter((e) => e.subject === "sense.chat").length;
    await userEvent.type(screen.getByRole("textbox", { name: "Message" }), "coffee 85{Enter}");
    expect(await screen.findByText("coffee 85")).toBeInTheDocument();
    await waitFor(() => expect(mockBus.all().filter((e) => e.subject === "sense.chat")).toHaveLength(before + 1));
    await waitFor(() => expect(JSON.parse(window.localStorage.getItem("mycelium.threads") ?? "[]")[0]?.title).toBe("coffee 85"));
  });

  it("a picked file is attached, shown while it uploads, and sent with the message", async () => {
    URL.createObjectURL = vi.fn(() => "blob:preview");
    URL.revokeObjectURL = vi.fn();
    renderScreen(<Chat thread="web" />, []);
    const before = mockBus.all().filter((e) => e.subject === "sense.chat").length;
    const receipt = new File(["png"], "receipt.png", { type: "image/png" });
    await userEvent.upload(screen.getByLabelText("Choose files"), receipt);
    const row = screen.getByLabelText("Attached files");
    expect(within(row).getByText("receipt.png")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Send" })).toBeDisabled(); // not before the gateway has the file
    await waitFor(() => expect(screen.getByRole("button", { name: "Send" })).toBeEnabled()); // a file alone is a message
    await userEvent.type(screen.getByRole("textbox", { name: "Message" }), "what did i buy?{Enter}");
    await waitFor(() => {
      const [sent] = mockBus.all().filter((e) => e.subject === "sense.chat").slice(before);
      expect(sent.data.text).toBe("what did i buy?");
      expect(sent.data.attachments).toMatchObject([{ name: "receipt.png", kind: "image", media_type: "image/png" }]);
    });
    await waitFor(() => expect(screen.queryByLabelText("Attached files")).not.toBeInTheDocument()); // the row empties
    await waitFor(() => expect(document.querySelector("[data-kind=user] [data-file='receipt.png']")).not.toBeNull());
    expect(within(document.querySelector("[data-kind=user]") as HTMLElement).getByText("what did i buy?")).toBeInTheDocument();
  });

  it("pasting a screenshot attaches it; pasting cells copied in Excel, which bring a picture of themselves, pastes the text", async () => {
    URL.createObjectURL = vi.fn(() => "blob:preview");
    URL.revokeObjectURL = vi.fn();
    renderScreen(<Chat thread="web" />, []);
    const box = screen.getByRole("textbox", { name: "Message" });
    const shot = new File(["png"], "image.png", { type: "image/png" });
    const paste = (text: string) =>
      fireEvent.paste(box, { clipboardData: { files: [shot], getData: (type: string) => (type === "text/plain" ? text : "") } });
    expect(paste("coffee\t85")).toBe(true); // not prevented: the browser pastes the text
    expect(screen.queryByLabelText("Attached files")).not.toBeInTheDocument();
    expect(paste("")).toBe(false);
    expect(await within(await screen.findByLabelText("Attached files")).findByText("image.png")).toBeInTheDocument();
  });

  it("a file taken off the row before sending is forgotten by the gateway", async () => {
    URL.createObjectURL = vi.fn(() => "blob:preview");
    URL.revokeObjectURL = vi.fn();
    const { mockUpload, mockUploaded } = await import("@/lib/mock");
    renderScreen(<Chat thread="web" />, []);
    await userEvent.upload(screen.getByLabelText("Choose files"), new File(["png"], "oops.png", { type: "image/png" }));
    await waitFor(() => expect(screen.getByRole("button", { name: "Send" })).toBeEnabled());
    const kept = mockUpload(new File(["x"], "probe.txt", { type: "text/plain" })); // ids count up: ours is the one before
    const mine = (parseInt(kept.id, 16) - 1).toString(16).padStart(32, "0");
    expect(() => mockUploaded(mine)).not.toThrow();
    await userEvent.click(screen.getByRole("button", { name: "Remove oops.png" }));
    await waitFor(() => expect(() => mockUploaded(mine)).toThrow(/not here any more/));
  });

  it("a file the gateway refuses stays with its reason and holds the message until it is removed", async () => {
    renderScreen(<Chat thread="web" />, []);
    const before = mockBus.all().filter((e) => e.subject === "sense.chat").length;
    await userEvent.upload(screen.getByLabelText("Choose files"), new File(["MZ"], "setup.exe", { type: "application/x-msdownload" }), {
      applyAccept: false,
    });
    expect(await screen.findByText(/only a picture/)).toBeInTheDocument();
    await userEvent.type(screen.getByRole("textbox", { name: "Message" }), "look{Enter}");
    expect(screen.getByRole("button", { name: "Send" })).toBeDisabled();
    expect(mockBus.all().filter((e) => e.subject === "sense.chat")).toHaveLength(before);
    await userEvent.click(screen.getByRole("button", { name: "Remove setup.exe" }));
    await userEvent.click(screen.getByRole("button", { name: "Send" }));
    await waitFor(() => expect(mockBus.all().filter((e) => e.subject === "sense.chat")).toHaveLength(before + 1));
  });

  it("shows the files of a message the bus holds: a text file by name and size, with or without words", () => {
    const list = { id: "a".repeat(32), name: "list.txt", kind: "text", media_type: "text/plain", size: 2048 };
    const book = { id: "b".repeat(32), name: "expenses.xlsx", kind: "office", media_type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", size: 5120 };
    renderScreen(<Chat thread="web" />, [
      event("sense.chat", { ...envelope("u1"), channel: "web", thread: "web", text: "", attachments: [list, book] }),
    ]);
    const bubble = document.querySelector("[data-kind=user]") as HTMLElement;
    expect(within(bubble).getByText("list.txt")).toBeInTheDocument();
    expect(within(bubble).getByText("2 KB")).toBeInTheDocument();
    expect(within(bubble).getByText("expenses.xlsx")).toBeInTheDocument();
    expect(within(bubble).getByText("Excel · 5 KB")).toBeInTheDocument();
  });

  it("shows a build Main follows as one card: the rounds, the step it is on, the steps to come", () => {
    const since = new Date(Date.now() - 190_000).toISOString();
    const progress = (id: string, seq: number, state: string, title: string, steps: { text: string; state: string; since?: string }[]) =>
      event("out.progress", { ...envelope(id), channel: "web", thread: "web", ref: "b1", seq, state, title, steps, text: title });
    renderScreen(<Chat thread="web" />, [
      progress("p1", 1, "running", "Building water", [{ text: "Round 1 of 6: writing the module", state: "active", since }]),
      progress("p2", 2, "running", "Building water", [
        { text: "Round 1: tests failed: 1 failed, 4 passed", state: "failed" },
        { text: "Round 2 of 6: fixing what failed", state: "active", since },
        { text: "Save it", state: "pending" },
      ]),
    ]);
    const cards = document.querySelectorAll("[data-kind=progress]");
    expect(cards).toHaveLength(1); // one card per build, whatever the number of updates
    const card = screen.getByRole("group", { name: "Building water" });
    expect([...card.querySelectorAll("li")].map((li) => li.getAttribute("data-state"))).toEqual(["failed", "active", "pending"]);
    expect(within(card).getByText(/fixing what failed/)).toHaveTextContent("now: Round 2 of 6: fixing what failed");
    expect(within(card).getByText("3 min")).toBeInTheDocument(); // how long the step it is on has taken
  });

  it("a running card that has heard nothing for a while asks the builder, and ends the way the build did", async () => {
    const quiet = new Date(Date.now() - 20 * 60_000).toISOString(); // its last update, long gone from the bus
    mockBuilds.set("b-quiet", { id: "b-quiet", name: "water", status: "failed", stage: "tests", error: "no working module after 6 rounds", finished: quiet });
    renderScreen(<Chat thread="web" />, [
      event("out.progress", {
        ...envelope("p1"),
        ts: quiet,
        channel: "web",
        thread: "web",
        ref: "b-quiet",
        seq: 3,
        state: "running",
        title: "Building water",
        steps: [
          { text: "Round 6 of 6: building it and running its tests", state: "active", since: quiet },
          { text: "Save it", state: "pending" },
        ],
        text: "Building water",
      }),
    ]);
    const card = screen.getByRole("group", { name: "Building water" });
    expect(await within(card).findByText(/: no working module after 6 rounds$/)).toBeInTheDocument();
    expect(card).toHaveAttribute("data-state", "failed");
    expect([...card.querySelectorAll("li")].map((li) => li.getAttribute("data-state"))).toEqual(["failed", "pending"]);
  });

  it("shows what Main showed from a module under its reply, and a question's blocks above its buttons", () => {
    const stats = { kind: "stats", title: "This week", stats: [{ label: "Total", value: { v: 3420, s: "NT$3,420" } }] };
    renderScreen(<Chat thread="web" />, [
      event("out.say", { ...envelope("a1"), channel: "web", thread: "web", text: "Food was most of it.", blocks: [stats, { kind: "hologram" }] }),
      event("out.ask", { ...envelope("q1"), channel: "web", thread: "web", text: "Delete the taxi?", choices: ["Yes", "No"], ref: "q1", blocks: [stats] }),
    ]);
    const reply = document.querySelector("[data-kind=assistant]")!;
    expect(within(reply as HTMLElement).getByText("NT$3,420")).toBeInTheDocument();
    expect(reply.querySelectorAll("figure")).toHaveLength(1); // a kind the app does not know is left out
    const ask = screen.getByRole("group", { name: "Delete the taxi?" });
    expect(within(ask).getByText("NT$3,420")).toBeInTheDocument();
  });

  const opensHello = () => [
    event("sense.chat", { ...envelope("u1"), channel: "web", thread: "web", text: "open hello" }),
    event("out.say", { ...envelope("a1", "u1"), channel: "web", thread: "web", text: "hello is open beside the chat.", open: "hello" }),
  ];

  it("opens a module's page beside the chat when Main's reply to you says so, and closes it on the cross or Esc", async () => {
    here.sent("u1"); // sent from this page
    renderScreen(<Chat thread="web" />, opensHello());
    const panel = await screen.findByRole("complementary", { name: "hello module" });
    expect(await within(panel).findByText("Last 7 days")).toBeInTheDocument(); // its views, as on its own page
    expect(within(panel).getByRole("link", { name: "Go to the hello page" })).toHaveAttribute("href", "/modules/hello");
    const again = screen.getByRole("button", { name: /^Open hello$/ });
    expect(again).toHaveAttribute("aria-pressed", "true");

    await userEvent.click(within(panel).getByRole("button", { name: "Close the panel" }));
    expect(screen.queryByRole("complementary", { name: "hello module" })).not.toBeInTheDocument();
    await userEvent.click(again); // the reply keeps a way back to it
    expect(screen.getByRole("complementary", { name: "hello module" })).toBeInTheDocument();
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("complementary", { name: "hello module" })).not.toBeInTheDocument();
  });

  it("a panel you closed stays closed when you leave the chat and come back", async () => {
    here.sent("u1");
    const first = renderScreen(<Chat thread="web" />, opensHello());
    await userEvent.click(within(await screen.findByRole("complementary")).getByRole("button", { name: "Close the panel" }));
    first.unmount();
    renderScreen(<Chat thread="web" />, opensHello());
    expect(screen.getByRole("button", { name: /^Open hello$/ })).toBeInTheDocument();
    expect(screen.queryByRole("complementary")).not.toBeInTheDocument();
  });

  it("opens nothing for a reply this page did not ask for (another tab, a reload, an older talk), but keeps its button", async () => {
    renderScreen(<Chat thread="web" />, opensHello());
    expect(screen.queryByRole("complementary")).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /^Open hello$/ }));
    expect(screen.getByRole("complementary", { name: "hello module" })).toBeInTheDocument();
  });

  it("leaves an Esc that something else took: the panel stays", async () => {
    here.sent("u1");
    renderScreen(<Chat thread="web" />, opensHello());
    await screen.findByRole("complementary", { name: "hello module" });
    const taken = new KeyboardEvent("keydown", { key: "Escape", bubbles: true, cancelable: true });
    taken.preventDefault();
    window.dispatchEvent(taken);
    window.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true, isComposing: true }));
    expect(screen.getByRole("complementary", { name: "hello module" })).toBeInTheDocument();
  });

  it("a card that came after open_module opens the page too", async () => {
    here.sent("u1");
    renderScreen(<Chat thread="web" />, [
      event("sense.chat", { ...envelope("u1"), channel: "web", thread: "web", text: "open hello and drop the old ones" }),
      event("out.ask", { ...envelope("q1", "u1"), channel: "web", thread: "web", text: "Drop them?", choices: ["Yes", "No"], ref: "q1", open: "hello" }),
    ]);
    expect(await screen.findByRole("complementary", { name: "hello module" })).toBeInTheDocument();
    expect(within(screen.getByRole("group", { name: "Drop them?" })).getByRole("button", { name: /^Open hello$/ })).toHaveAttribute("aria-pressed", "true");
  });

  it("opens the module a block's data came from, from the block", async () => {
    const stats = { kind: "stats", title: "Messages", stats: [{ label: "Today", value: { v: 14, s: "14" } }], module: "hello" };
    const bare = { kind: "stats", title: "From nowhere", stats: [{ label: "Total", value: { v: 1, s: "1" } }] };
    renderScreen(<Chat thread="web" />, [event("out.say", { ...envelope("a1"), channel: "web", thread: "web", text: "14 so far.", blocks: [stats, bare] })]);
    expect(screen.queryByRole("complementary")).not.toBeInTheDocument(); // showing a block opens nothing by itself
    const buttons = screen.getAllByRole("button", { name: "Open hello beside the chat" });
    expect(buttons).toHaveLength(1); // a block that names no module has nothing to open
    await userEvent.click(buttons[0]);
    const panel = screen.getByRole("complementary", { name: "hello module" });
    expect(await within(panel).findByText("Last 7 days")).toBeInTheDocument();
    expect(within(panel).queryByRole("button", { name: /beside the chat/ })).not.toBeInTheDocument(); // not from inside it
  });
});
