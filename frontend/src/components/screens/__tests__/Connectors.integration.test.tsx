import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.hoisted(() => {
  process.env.NEXT_PUBLIC_MOCK = "1";
});
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn(), back: vi.fn(), prefetch: vi.fn() }),
  usePathname: () => "/settings/connectors",
}));

import { AskCard } from "@/components/screens/Chat/AskCard";
import { ConnectCard } from "@/components/screens/Chat/ConnectCard";
import { Settings } from "@/components/screens/Settings";
import { fromEvents } from "@/lib/chat";
import { mockBus, mockConnectors, mockSendChat, resetMockConnectors } from "@/lib/mock";
import type { BusEvent } from "@/lib/schemas";
import { hostOf, openSignInTab } from "@/lib/signin";
import { hold, renderScreen } from "./support";

const TOKEN = "ghp_exampleexampleexample";

beforeEach(() => resetMockConnectors());
afterEach(() => vi.restoreAllMocks());

const row = (name: string) => screen.findByRole("button", { name: new RegExp(`^${name}`) });

describe("Settings, Connectors", () => {
  it("lists each connector with where it is and how it is doing", async () => {
    renderScreen(<Settings tab="connectors" />, []);
    const calendar = await row("calendar");
    expect(calendar).toHaveTextContent("calendar.example");
    expect(calendar).toHaveTextContent("3 tools");
    expect(calendar).toHaveTextContent("Connected");
    expect(await row("notes")).toHaveTextContent("Not answering");
  });

  it("a tool that changes something runs only once its box is ticked; one that reads has no box", async () => {
    renderScreen(<Settings tab="connectors" />, []);
    await userEvent.click(await row("calendar"));
    const tools = screen.getByRole("list", { name: "calendar tools" });
    expect(within(tools).getAllByText("Reads only")).toHaveLength(2);
    const box = within(tools).getByRole("checkbox", { name: "Let Main run create_event" });
    expect(box).not.toBeChecked();
    await userEvent.click(box);
    await waitFor(() => expect(screen.getByRole("checkbox", { name: "Let Main run create_event" })).toBeChecked());
    expect(mockConnectors().connectors[0].tools.find((t) => t.name === "create_event")?.allowed).toBe(true);
  });

  it("pauses one, resumes it, and removes it by holding", async () => {
    renderScreen(<Settings tab="connectors" />, []);
    await userEvent.click(await row("calendar"));
    await userEvent.click(screen.getByRole("button", { name: "Pause" }));
    await waitFor(async () => expect(await row("calendar")).toHaveTextContent("Paused"));
    await userEvent.click(screen.getByRole("button", { name: "Resume" }));
    await waitFor(async () => expect(await row("calendar")).toHaveTextContent("Connected"));
    await hold(screen.getByRole("button", { name: "Remove the connector calendar" }));
    await waitFor(() => expect(screen.queryByRole("button", { name: /^calendar/ })).not.toBeInTheDocument());
    expect(mockConnectors().connectors.map((c) => c.name)).toEqual(["notes"]);
  });

  it("adds one with a token: the name and address first, then the token, which the field forgets", async () => {
    renderScreen(<Settings tab="connectors" />, []);
    const form = await screen.findByRole("form", { name: "Add a connector" });
    await userEvent.type(within(form).getByLabelText("Name"), "GitHub");
    await userEvent.type(within(form).getByLabelText("Address"), "http://example.com/mcp");
    await userEvent.click(within(form).getByRole("radio", { name: "Token" }));
    await userEvent.click(within(form).getByRole("button", { name: "Next" }));
    const field = await screen.findByLabelText("github token");
    expect(screen.getByText("example.com")).toBeInTheDocument(); // who gets what is typed, before it is typed
    await userEvent.type(field, TOKEN);
    await userEvent.click(screen.getByRole("button", { name: "Connect" }));
    expect(await screen.findByText(/http:\/\/ is only for a server on this machine/)).toBeInTheDocument(); // the gateway's own refusal
    expect(mockConnectors().connectors.some((c) => c.name === "github")).toBe(false);
  });

  it("a service that lets no app register itself is signed in to with an app of your own, its id and secret typed here", async () => {
    renderScreen(<Settings tab="connectors" />, []);
    const known = await screen.findByRole("group", { name: "Known services" });
    await userEvent.click(within(known).getByRole("button", { name: /Hevy.*Your own app/ }));
    const app = await screen.findByRole("group", { name: "Your app at mcp.hevy.com" });
    expect(await within(app).findByText("https://mycelium.example/api/v1/connectors/oauth/mcphevycom/callback")).toBeInTheDocument(); // the whole callback, for a service that wants it
    expect(within(app).getByText("mycelium.example")).toBeInTheDocument(); // and its domain, for one that wants only that
    const signIn = screen.getByRole("button", { name: "Sign in at mcp.hevy.com" });
    expect(signIn).toBeDisabled(); // nothing to sign in as yet
    await userEvent.type(screen.getByLabelText("hevy client secret"), "x");
    expect(screen.getByText(/Type the client id too/)).toBeInTheDocument(); // a secret alone would be thrown away
    expect(signIn).toBeDisabled();
    await userEvent.clear(screen.getByLabelText("hevy client secret"));
    await userEvent.type(screen.getByLabelText("hevy client id"), "100200");
    await userEvent.type(screen.getByLabelText("hevy client secret"), "s3cret-of-the-app");
    await userEvent.click(signIn);
    await waitFor(() => expect(mockConnectors().connectors.find((c) => c.name === "hevy")?.own_app).toBe(true));
    await waitFor(() => expect(screen.queryByDisplayValue("s3cret-of-the-app")).not.toBeInTheDocument()); // typed once, not kept on the page
  });

  it("a known service is picked from the list, with no address to find", async () => {
    renderScreen(<Settings tab="connectors" />, []);
    const known = await screen.findByRole("group", { name: "Known services" });
    await userEvent.click(within(known).getByRole("button", { name: /GitHub/ }));
    expect(screen.getByText("api.githubcopilot.com")).toBeInTheDocument();
    expect(screen.getByText(/takes a personal access token/)).toBeInTheDocument();
    await userEvent.type(await screen.findByLabelText("github token"), TOKEN);
    await userEvent.click(screen.getByRole("button", { name: "Connect" }));
    expect(await screen.findByText("github is connected. It is in the list above.")).toBeInTheDocument();
    expect(await within(known).findByRole("button", { name: /GitHub.*Added/ })).toBeDisabled();
  });

  it("a long list of known services is searched by name or by what it is for", async () => {
    renderScreen(<Settings tab="connectors" />, []);
    const known = await screen.findByRole("group", { name: "Known services" });
    const find = within(known).getByLabelText("Find a service");
    await userEvent.type(find, "meeting");
    expect(within(known).getByRole("button", { name: /Granola/ })).toBeInTheDocument();
    expect(within(known).queryByRole("button", { name: /GitHub/ })).not.toBeInTheDocument();
    await userEvent.clear(find);
    await userEvent.type(find, "no such thing");
    expect(within(known).getByText(/None by that name/)).toBeInTheDocument();
    expect(within(known).queryAllByRole("button")).toHaveLength(0);
  });

  it("says so when a name is taken or is not one", async () => {
    renderScreen(<Settings tab="connectors" />, []);
    const form = await screen.findByRole("form", { name: "Add a connector" });
    await userEvent.type(within(form).getByLabelText("Address"), "https://x.test/mcp");
    await userEvent.type(within(form).getByLabelText("Name"), "calendar");
    expect(await within(form).findByText("There is a connector calendar already.")).toBeInTheDocument();
    expect(within(form).getByRole("button", { name: "Next" })).toBeDisabled();
    await userEvent.clear(within(form).getByLabelText("Name"));
    await userEvent.type(within(form).getByLabelText("Name"), "9lives");
    expect(within(form).getByText(/A name is 2 to 31 small letters/)).toBeInTheDocument();
  });
});

describe("a connector's form under a reply", () => {
  it("Main's reply to “connect my GitHub” carries the connector, and the thread shows its form", async () => {
    vi.useFakeTimers();
    mockSendChat("connect my GitHub", "t-conn");
    await vi.advanceTimersByTimeAsync(2000);
    vi.useRealTimers();
    const items = fromEvents(mockBus.all(), "t-conn");
    const reply = items.find((i) => i.kind === "assistant" && i.connect);
    expect(reply && reply.kind === "assistant" && reply.connect).toEqual({ name: "github", url: "https://api.githubcopilot.com/mcp/", auth: "token" });
  });

  it("a question card carries the form too, when Main asks something in the same turn", () => {
    const connect = { name: "github", url: "https://api.githubcopilot.com/mcp/", auth: "token" };
    const ask = { id: "a1", ts: "2026-12-26T10:00:00Z", source: "main", cause: "c1", channel: "web", thread: "t-ask", text: "Which account?", choices: ["Work", "Personal"], blocks: [], open: "", connect };
    const [item] = fromEvents([{ subject: "out.ask", data: ask, received: ask.ts, seq: 1 } as BusEvent], "t-ask");
    expect(item.kind === "ask" && item.connect).toEqual(connect);
    renderScreen(<AskCard text={ask.text} choices={ask.choices} answered={null} onAnswer={() => {}} connect={item.kind === "ask" ? item.connect : undefined} />, []);
    expect(within(screen.getByRole("group", { name: "Which account?" })).getByLabelText("github token")).toBeInTheDocument();
  });

  it("a token typed in the card connects it and is gone from the field; the card names who gets it", async () => {
    renderScreen(<ConnectCard connect={{ name: "github", url: "https://api.githubcopilot.com/mcp/", auth: "token" }} />, []);
    const card = screen.getByRole("region", { name: "Connect github" });
    expect(within(card).getByText("api.githubcopilot.com")).toBeInTheDocument();
    const field = within(card).getByLabelText("github token");
    expect(field).toHaveAttribute("type", "password");
    await userEvent.type(field, TOKEN);
    await userEvent.click(within(card).getByRole("button", { name: "Connect" }));
    expect(await within(card).findByText("Connected · 3 tools")).toBeInTheDocument();
    expect(within(card).getByLabelText("github token")).toHaveValue("");
    expect(JSON.stringify(mockConnectors())).not.toContain(TOKEN); // nothing that lists connectors has it
    expect(JSON.stringify(mockBus.all())).not.toContain(TOKEN); // and it was never on the bus
  });

  it("a token the service refuses says so", async () => {
    renderScreen(<ConnectCard connect={{ name: "github", url: "https://api.githubcopilot.com/mcp/", auth: "token" }} />, []);
    await userEvent.type(screen.getByLabelText("github token"), "wrong");
    await userEvent.click(screen.getByRole("button", { name: "Connect" }));
    expect(await screen.findByText("It refused the token")).toBeInTheDocument();
  });

  it("a sign-in opens a tab from the click, cut loose from this page, and the card waits until it is done", async () => {
    const tab = { opener: {} as unknown, closed: false, close: vi.fn(), location: { replace: vi.fn() } };
    const open = vi.spyOn(window, "open").mockReturnValue(tab as unknown as Window);
    renderScreen(<ConnectCard connect={{ name: "notion", url: "https://mcp.notion.com/mcp", auth: "oauth" }} />, []);
    await userEvent.click(await screen.findByRole("button", { name: "Sign in at mcp.notion.com" }));
    expect(open).toHaveBeenCalledWith("about:blank", "_blank");
    expect(tab.opener).toBeNull();
    expect(await screen.findByText("Waiting for you to finish in the other tab…")).toBeInTheDocument();
    expect(await screen.findByText("Connected · 1 tool", {}, { timeout: 6000 })).toBeInTheDocument();
    expect(screen.queryByText(/Waiting for you/)).not.toBeInTheDocument();
  }, 10_000);

  it("the tab goes to the address it is given, or closes when there is none", () => {
    const tab = { opener: {} as unknown, closed: false, close: vi.fn(), location: { replace: vi.fn() } };
    vi.spyOn(window, "open").mockReturnValue(tab as unknown as Window);
    openSignInTab().go("https://login.example/authorize");
    expect(tab.location.replace).toHaveBeenCalledWith("https://login.example/authorize");
    openSignInTab().go("");
    expect(tab.close).toHaveBeenCalledTimes(1);
    expect(hostOf("https://api.example.com:8443/mcp")).toBe("api.example.com:8443");
    expect(hostOf("not an address")).toBe("not an address");
  });
});
