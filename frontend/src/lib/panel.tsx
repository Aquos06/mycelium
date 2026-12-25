"use client";

// The panel beside a chat: one module's page, opened by Main (`open_module`, on its reply) or from a block it
// showed, or a page written for a view (a `page` block), given the room it wants. One at a time, left open while
// the talk goes on. Only a chat provides it: a block anywhere else has nothing to open.

import { createContext, useContext } from "react";
import type { PageBlock } from "@/lib/schemas";

export interface Panel {
  /** The module whose page is open, or null. */
  module: string | null;
  open: (module: string) => void;
  /** The written page that is open, or null. */
  page: PageBlock | null;
  openPage: (page: PageBlock) => void;
  close: () => void;
}

export const PanelContext = createContext<Panel | null>(null);

/** The chat's panel, or null outside a chat. */
export const usePanel = (): Panel | null => useContext(PanelContext);
