// What a screen needs around it to render in jsdom: the query client, a bus with fixed events, and
// Next's navigation hooks replaced (there is no router here). MOCK mode is on, so every call answers
// from lib/mock without a gateway.

import { fireEvent } from "@testing-library/react";
import { HOLD_MS } from "@/components/ui/HoldConfirm";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import type { ReactNode } from "react";
import { vi } from "vitest";
import { BusContext, type BusState } from "@/lib/bus";
import type { BusEvent } from "@/lib/schemas";

export const router = { push: vi.fn(), replace: vi.fn(), back: vi.fn(), prefetch: vi.fn() };

export function mockNavigation(pathname = "/") {
  vi.mock("next/navigation", () => ({
    useRouter: () => router,
    usePathname: () => pathname,
    useSearchParams: () => new URLSearchParams(),
    redirect: vi.fn(),
    notFound: vi.fn(),
  }));
}

export function renderScreen(ui: ReactNode, events: BusEvent[], status: BusState["status"] = "live", streams: BusState["streams"] = {}, steps: BusState["steps"] = {}) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  const tree = (now: BusState["streams"], doing: BusState["steps"] = steps) => (
    <QueryClientProvider client={client}>
      <BusContext.Provider value={{ events, streams: now, steps: doing, status, name: "Hansen", retry: () => {} }}>{ui}</BusContext.Provider>
    </QueryClientProvider>
  );
  const view = render(tree(streams));
  /** The same mounted screen, with the replies being written moved on (the next frame, the next planner round). */
  const restream = (next: BusState["streams"], doing: BusState["steps"] = steps) => view.rerender(tree(next, doing));
  return { ...view, restream, client };
}

let seq = 0;
/** A bus event on channel web, stamped a minute ago. */
export function event(subject: string, data: BusEvent["data"], received = new Date(Date.now() - 60_000).toISOString()): BusEvent {
  return { seq: ++seq, subject, data, received };
}

export function envelope(id: string, cause: string | null = null) {
  return { id, ts: new Date(Date.now() - 60_000).toISOString(), source: "main", cause, hops: 0 };
}

/** Hold a HoldConfirm button down until it confirms (Space, as a keyboard user would), then let go. */
export async function hold(button: HTMLElement) {
  button.focus();
  fireEvent.keyDown(button, { key: " " });
  await new Promise((done) => setTimeout(done, HOLD_MS.danger + 250));
  fireEvent.keyUp(button, { key: " " });
}
