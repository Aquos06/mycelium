"use client";

// The panel beside a chat: one module's page, opened by Main (`open_module`, on its reply) or from a block it
// showed, and left open while the talk goes on. Only a chat provides it: a block anywhere else has nothing to open.

import { createContext, useContext } from "react";

export interface Panel {
  /** The module whose page is open, or null. */
  module: string | null;
  open: (module: string) => void;
  close: () => void;
}

export const PanelContext = createContext<Panel | null>(null);

/** The chat's panel, or null outside a chat. */
export const usePanel = (): Panel | null => useContext(PanelContext);
