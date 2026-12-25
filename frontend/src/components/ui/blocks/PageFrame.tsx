"use client";

// A page written for a view no block can draw, run in a locked frame (lib/page.ts): it draws from the data it is
// handed and can reach nothing else. The frame is as tall as the page says it is; `fill` gives it the room it
// stands in instead (the panel beside a chat). The theme's colours are read here and handed in, so a page follows
// light and dark like everything around it.

import { useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import { PAGE_HEIGHT, PAGE_SANDBOX, PAGE_VARS, pageDocument, pageHeight } from "@/lib/page";
import type { PageBlock } from "@/lib/schemas";
import { cn } from "@/lib/utils";

// The theme's colours as they are on the document now, and again whenever the theme on it changes.
const onTheme = (changed: () => void) => {
  const seen = new MutationObserver(changed);
  seen.observe(document.documentElement, { attributes: true, attributeFilter: ["class", "data-theme", "style"] });
  return () => seen.disconnect();
};
const themeNow = () => {
  const root = getComputedStyle(document.documentElement);
  const vars = Object.fromEntries(Object.entries(PAGE_VARS).map(([name, token]) => [name, root.getPropertyValue(token).trim()]));
  return JSON.stringify({ vars, font: getComputedStyle(document.body).fontFamily }); // a string: the same theme is the same value
};

export function PageFrame({ block, fill = false }: { block: PageBlock; fill?: boolean }) {
  const frame = useRef<HTMLIFrameElement>(null);
  const look = useSyncExternalStore(onTheme, themeNow, () => null); // nothing on the server: the frame is the browser's
  const [height, setHeight] = useState(320);

  useEffect(() => {
    const onMessage = (e: MessageEvent) => {
      if (e.source !== frame.current?.contentWindow || e.data?.type !== PAGE_HEIGHT) return; // only this frame, only its height
      const h = pageHeight(e.data.height);
      if (h !== null) setHeight(h);
    };
    window.addEventListener("message", onMessage);
    return () => window.removeEventListener("message", onMessage);
  }, []);

  const doc = useMemo(() => {
    if (!look) return null;
    const { vars, font } = JSON.parse(look) as { vars: Record<string, string>; font: string };
    return pageDocument(block.html, block.data, vars, font);
  }, [block.html, block.data, look]);
  if (!doc) return <div className={cn("bg-surface", fill ? "min-h-0 flex-1" : "h-40")} aria-hidden="true" />;
  return (
    <iframe
      ref={frame}
      title={block.title || "A page made for this view"}
      sandbox={PAGE_SANDBOX}
      srcDoc={doc}
      referrerPolicy="no-referrer"
      loading="lazy"
      className={cn("block w-full border-0 bg-surface", fill ? "min-h-0 flex-1" : "max-w-[680px]")} // a page is written for a column, not a wide screen
      style={fill ? undefined : { height }}
      data-kind="page-frame"
    />
  );
}
