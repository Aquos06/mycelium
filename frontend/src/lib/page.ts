// A page written for a view (services/main/tools/page.py) is a document a model wrote, so it is run where it can
// do nothing but draw: an <iframe sandbox="allow-scripts"> with no origin of its own (it cannot read this app, its
// storage or the session), under a policy that loads nothing from anywhere (no fetch, no script, style, image or
// font by URL), and the app's own policy keeps the frame from being sent to another address (next.config.ts:
// frame-src). It is handed the module's data as `DATA` and the theme's colours as CSS variables, and tells the
// app one thing back: how tall it is. What this does not rule out is said at NO_PEERS below.

/** What the frame may do: run the scripts and styles written into it, show pictures it carries itself. No more:
 *  nothing by address, no form sent, no peer connection (which would reach a server of its choosing). */
export const PAGE_POLICY = "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:; font-src data:; form-action 'none'; base-uri 'none'; webrtc 'block'";

/** The frame's permissions: scripts, and nothing else (no same origin, no forms, no popups, no top navigation). */
export const PAGE_SANDBOX = "allow-scripts";

/** The message a page's frame sends: its height, so the app can give it the room. */
export const PAGE_HEIGHT = "mycelium:page-height";

/** The variables a page may use, and the theme token each one is. */
export const PAGE_VARS: Record<string, string> = {
  "--bg": "--color-surface",
  "--raised": "--color-raised",
  "--line": "--color-line",
  "--ink": "--color-ink",
  "--ink2": "--color-ink2",
  "--ink3": "--color-ink3",
  "--accent": "--color-moss",
  "--good": "--color-moss",
  "--warn": "--color-amber",
  "--bad": "--color-red",
  "--series-1": "--color-series-1",
  "--series-2": "--color-series-2",
  "--series-3": "--color-series-3",
  "--series-4": "--color-series-4",
  "--series-5": "--color-series-5",
  "--series-6": "--color-series-6",
};

/** JSON that is safe inside a <script>: no `<` to end the element early, no line separators a script cannot hold. */
export function scriptJson(data: unknown): string {
  return (JSON.stringify(data ?? null) ?? "null").replace(/</g, "\\u003c").replace(/\u2028/g, "\\u2028").replace(/\u2029/g, "\\u2029");
}

// The page's own height (its body, padding and all), not the frame's: a frame taller than its page must be able
// to come back down, and a page must not grow by being measured.
const LINKS = /<link\b[^>]*>/gi; // nothing loads by address anyway; a prefetch hint would still name a host

// A peer connection asks a server of the page's choosing for a route, and no policy stops it in every browser
// (`webrtc 'block'` is in PAGE_POLICY for those that know it). So the frame has none, before the page's own
// script runs. This is the one way out that is closed by taking the door off, not by the browser: a page that set
// out to get round it (a frame of its own has a fresh one) could, which is why Main refuses a document that
// names either (services/main/tools/page.py) and why a page is only ever one Hansen asked for.
const NO_PEERS = '["RTCPeerConnection","webkitRTCPeerConnection","RTCDataChannel","RTCIceTransport"].forEach(function(n){try{Object.defineProperty(window,n,{value:undefined,writable:false,configurable:false})}catch(e){}});';

const safeCss = (v: string) => v.replace(/[<>{};]/g, "").trim();

/** The frame's whole document: the policy first (it governs everything after it), the theme, the data, the height
 *  report, then the page as it was written. `vars` are the page's variables with their values now; `font` the
 *  app's own. */
export function pageDocument(html: string, data: unknown, vars: Record<string, string> = {}, font = "system-ui, sans-serif"): string {
  const theme = Object.entries(vars)
    .map(([k, v]) => `${safeCss(k)}:${safeCss(v)}`)
    .join(";");
  return [
    "<!doctype html>",
    '<meta charset="utf-8">',
    `<meta http-equiv="Content-Security-Policy" content="${PAGE_POLICY}">`,
    '<meta name="viewport" content="width=device-width, initial-scale=1">',
    `<style>:root{${theme}}html,body{margin:0;background:var(--bg);color:var(--ink)}body{padding:16px;font:14px/1.5 ${safeCss(font)};-webkit-font-smoothing:antialiased}*{box-sizing:border-box}</style>`,
    `<script>${NO_PEERS}window.DATA=${scriptJson(data)};</script>`,
    `<script>(function(){var last=0,say=function(){var h=document.body?document.body.offsetHeight:0;if(h&&h!==last){last=h;parent.postMessage({type:"${PAGE_HEIGHT}",height:h},"*")}};addEventListener("load",function(){say();if(window.ResizeObserver)new ResizeObserver(say).observe(document.body)})})();</script>`,
    html.replace(LINKS, ""),
  ].join("\n");
}

/** A height a frame reported, kept within reason: a page cannot make itself a sliver or the length of the thread. */
export function pageHeight(reported: unknown, min = 120, max = 1600): number | null {
  return typeof reported === "number" && Number.isFinite(reported) ? Math.min(max, Math.max(min, Math.ceil(reported))) : null;
}
