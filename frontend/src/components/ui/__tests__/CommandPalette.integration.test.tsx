import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

vi.hoisted(() => {
  process.env.NEXT_PUBLIC_MOCK = "1";
});
const nav = vi.hoisted(() => ({ push: vi.fn() }));
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: nav.push, replace: vi.fn(), back: vi.fn(), prefetch: vi.fn() }),
  usePathname: () => "/",
}));

// before support: its own next/navigation mock would take over what is imported after it
import { CommandPalette } from "@/components/ui/CommandPalette";
import { ThemeSync } from "@/components/ui/ThemeSync";
import { renderScreen } from "@/components/screens/__tests__/support";
import { mockBus } from "@/lib/mock";
import { THEME_KEY } from "@/lib/theme";

const onOpenChange = vi.fn();
const open = () =>
  renderScreen(
    <>
      <ThemeSync />
      <CommandPalette open onOpenChange={onOpenChange} />
    </>,
    mockBus.all(),
  );

afterEach(() => {
  nav.push.mockClear();
  onOpenChange.mockClear();
  window.localStorage.clear();
});

describe("CommandPalette", () => {
  it("lists the places, the modules and the core services, and goes to the one you pick with the keyboard", async () => {
    open();
    const list = await screen.findByRole("listbox", { name: "Commands" });
    expect(within(list).getByRole("option", { name: /^Home/ })).toHaveAttribute("aria-selected", "true");
    expect(await within(list).findByRole("option", { name: /hello/ })).toBeInTheDocument();
    expect(within(list).getByRole("option", { name: /supervisor/ })).toBeInTheDocument();
    await userEvent.keyboard("{ArrowDown}{ArrowDown}{Enter}"); // Home, Chat, Modules
    expect(nav.push).toHaveBeenCalledWith("/modules");
    expect(onOpenChange).toHaveBeenCalledWith(false);
  });

  it("narrows as you type, a name before a description that only mentions it", async () => {
    open();
    await screen.findByRole("option", { name: /hello/ });
    await userEvent.type(screen.getByRole("combobox"), "gat");
    const options = screen.getAllByRole("option");
    expect(options[0]).toHaveTextContent("gateway");
    expect(options[0]).toHaveAttribute("aria-selected", "true");
    expect(screen.queryByRole("option", { name: /^Home/ })).not.toBeInTheDocument();
    await userEvent.keyboard("{Enter}");
    expect(nav.push).toHaveBeenCalledWith("/modules/gateway");
  });

  it("says so when nothing matches", async () => {
    open();
    await userEvent.type(await screen.findByRole("combobox"), "zzzz");
    expect(screen.queryByRole("option")).not.toBeInTheDocument();
    expect(screen.getByText(/Nothing called/)).toBeInTheDocument();
  });

  it("switches the theme: the choice is kept and <html> wears it", async () => {
    open();
    await vi.waitFor(() => expect(document.documentElement.dataset.theme).toBe("dark")); // the default
    await userEvent.type(await screen.findByRole("combobox"), "light");
    await userEvent.keyboard("{Enter}");
    expect(JSON.parse(window.localStorage.getItem(THEME_KEY)!)).toBe("light");
    await vi.waitFor(() => expect(document.documentElement.dataset.theme).toBe("light"));
  });
});
