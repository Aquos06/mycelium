import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

vi.hoisted(() => {
  process.env.NEXT_PUBLIC_MOCK = "1";
});
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn(), back: vi.fn(), prefetch: vi.fn() }),
  usePathname: () => "/settings/builder",
}));

import { Settings } from "@/components/screens/Settings";
import { mockBus, resetMockCoders, resetMockKeys } from "@/lib/mock";
import { renderScreen } from "./support";

describe("Settings → Builder", () => {
  afterEach(resetMockCoders); // a test that chooses a coder leaves the next one at BUILDER_CODER again

  it("has one top-level heading: the variables below are a section of it", async () => {
    renderScreen(<Settings tab="builder" />, mockBus.all());
    await screen.findByRole("region", { name: "Coders" });
    expect(screen.getAllByRole("heading", { level: 1 }).map((h) => h.textContent)).toEqual(["Builder"]);
    expect(screen.getByRole("heading", { level: 2, name: "Set at start" })).toBeInTheDocument();
  });

  it("lists every coder, which can build now and why not, and the default", async () => {
    renderScreen(<Settings tab="builder" />, mockBus.all());
    const coders = await screen.findByRole("region", { name: "Coders" });
    const rows = within(coders).getAllByText(/^(mycelium|opencode|codex|aider|claude_code)$/).map((n) => n.textContent);
    expect(rows).toEqual(["mycelium", "opencode", "codex", "aider", "claude_code"]);
    const ours = coders.querySelector("[data-coder=mycelium]") as HTMLElement;
    expect(within(ours).getByText("default")).toBeInTheDocument();
    expect(within(ours).queryByRole("button", { name: /Use/ })).not.toBeInTheDocument(); // already the default
    const claude = coders.querySelector("[data-coder=claude_code]") as HTMLElement;
    expect(claude).toHaveTextContent("Not ready");
    expect(claude).toHaveTextContent("set ANTHROPIC_API_KEY for the supervisor");
    expect(screen.getByText("BUILDER_AGENTS")).toBeInTheDocument(); // the variables, never their values
  });

  it("choosing a coder makes it the default", async () => {
    renderScreen(<Settings tab="builder" />, mockBus.all());
    await userEvent.click(await screen.findByRole("button", { name: "Use opencode" }));
    const coders = screen.getByRole("region", { name: "Coders" });
    const opencode = coders.querySelector("[data-coder=opencode]") as HTMLElement;
    expect(await within(opencode).findByText("default")).toBeInTheDocument();
    const ours = coders.querySelector("[data-coder=mycelium]") as HTMLElement;
    expect(within(ours).queryByText("default")).not.toBeInTheDocument();
    expect(within(ours).getByRole("button", { name: "Use mycelium" })).toBeEnabled();
  });
});

describe("Settings → API keys", () => {
  afterEach(resetMockKeys);

  const row = (env: string) => document.querySelector(`[data-key=${env}]`) as HTMLElement;

  it("says where each key is set, and never shows one", async () => {
    renderScreen(<Settings tab="keys" />, mockBus.all());
    await screen.findByLabelText("OPENAI_API_KEY key");
    expect(row("ANTHROPIC_API_KEY")).toHaveTextContent("set in .env");
    expect(row("OPENAI_API_KEY")).toHaveTextContent("not set");
    expect(screen.getByLabelText("ANTHROPIC_API_KEY key")).toHaveValue(""); // a set key is not sent back
    expect(screen.getByLabelText("OPENAI_API_KEY key")).toHaveAttribute("type", "password");
    expect(screen.queryByRole("button", { name: /^Remove/ })).not.toBeInTheDocument(); // none was set here
  });

  it("saving a key sets it, empties the field, and it can be removed again", async () => {
    renderScreen(<Settings tab="keys" />, mockBus.all());
    const field = await screen.findByLabelText("OPENAI_API_KEY key");
    const save = within(row("OPENAI_API_KEY")).getByRole("button", { name: "Save" });
    expect(save).toBeDisabled(); // nothing typed
    await userEvent.type(field, "sk-test-123");
    await userEvent.click(save);
    expect(await within(row("OPENAI_API_KEY")).findByText("set here")).toBeInTheDocument();
    expect(screen.getByLabelText("OPENAI_API_KEY key")).toHaveValue("");
    expect(document.body).not.toHaveTextContent("sk-test-123");

    await userEvent.click(screen.getByRole("button", { name: "Remove OPENAI_API_KEY" }));
    expect(await within(row("OPENAI_API_KEY")).findByText("not set")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Remove OPENAI_API_KEY" })).not.toBeInTheDocument();
  });

  it("a key over the one in .env wins, and removing it gives .env back", async () => {
    renderScreen(<Settings tab="keys" />, mockBus.all());
    await userEvent.type(await screen.findByLabelText("ANTHROPIC_API_KEY key"), "sk-ant-new");
    await userEvent.click(within(row("ANTHROPIC_API_KEY")).getByRole("button", { name: "Save" }));
    expect(await within(row("ANTHROPIC_API_KEY")).findByText("set here")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Remove ANTHROPIC_API_KEY" }));
    expect(await within(row("ANTHROPIC_API_KEY")).findByText("set in .env")).toBeInTheDocument();
  });

  it("a key the gateway refuses says why and keeps what was typed", async () => {
    renderScreen(<Settings tab="keys" />, mockBus.all());
    const field = await screen.findByLabelText("OPENAI_API_KEY key");
    await userEvent.type(field, "two words");
    await userEvent.click(within(row("OPENAI_API_KEY")).getByRole("button", { name: "Save" }));
    expect(await within(row("OPENAI_API_KEY")).findByRole("alert")).toHaveTextContent("no API key has");
    expect(row("OPENAI_API_KEY")).toHaveTextContent("not set");
    expect(field).toHaveValue("two words");
  });
});
