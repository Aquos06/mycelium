"""Looking at a page before Hansen does. A page written for a view (services/main/tools/page.py) is a document a
model wrote and nobody has seen: `rpc.page.check` runs it in a headless browser (services/pages), as the web app's
frame would (frontend/src/lib/page.ts: the same policy, the data as `DATA`, the theme's variables), and says what
went wrong: a script that threw, a page that drew nothing. Main then has the writer mend it, once.

The document and the data travel on the bus as they do in the block that shows the page; nothing is kept."""

from __future__ import annotations

import json
import re
from typing import Any, Literal

from pydantic import BaseModel, Field

CHECK = "rpc.page.check"
BUDGET_S = 14.0  # the service answers within this, whatever the page does: with what it saw, or that it saw none
CHECK_TIMEOUT_S = BUDGET_S + 6.0  # for the caller: past this the service itself is stuck, not the page

# as frontend/src/lib/page.ts PAGE_POLICY: nothing by address, the page's own scripts and styles only
POLICY = (
    "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:; "
    "font-src data:; form-action 'none'; base-uri 'none'"
)  # without the frame's `webrtc 'block'`: the browser here does not know the word and says so on every page. Peer
# connections are closed by NO_PEERS below, by how the browser is started and by a network with no way out
# as NO_PEERS there: a peer connection reaches a server of the page's choosing, so the page has none
NO_PEERS = (
    '["RTCPeerConnection","webkitRTCPeerConnection","RTCDataChannel","RTCIceTransport"].forEach(function(n){'
    "try{Object.defineProperty(window,n,{value:undefined,writable:false,configurable:false})}catch(e){}});"
)
# the variables a page may use, with the dark theme's values: what they are does not matter to a check, that they
# are set does (a page drawn in `var(--ink)` on nothing is invisible)
VARS = {
    "--bg": "#101114", "--raised": "#16181c", "--line": "#26282d", "--ink": "#f2f2f2", "--ink2": "#b5b7bd",
    "--ink3": "#8a8d94", "--accent": "#4fd08a", "--good": "#4fd08a", "--warn": "#e0a83a", "--bad": "#e5484d",
    "--series-1": "#4fd08a", "--series-2": "#6aa9f0", "--series-3": "#e0a83a", "--series-4": "#c58af9",
    "--series-5": "#f0768a", "--series-6": "#5fd0c8",
}  # fmt: skip
_LINKS = re.compile(r"<link\b[^>]*>", re.I)


class PageCheck(BaseModel):
    html: str = Field(min_length=1)
    data: Any = None  # what the page is handed as `DATA`


class PageChecked(BaseModel):
    ok: Literal[True] = True  # it was looked at; whether it is sound is `problems`
    problems: list[str] = Field(default_factory=list)  # wrong now, with its data: in words for the writer
    later: list[str] = Field(default_factory=list)  # wrong only once the data is empty: worth mending, not fatal
    height: int = 0  # of the page as drawn, in pixels
    text: str = ""  # the start of what it shows, as words

    @property
    def sound(self) -> bool:
        return not self.problems and not self.later


def script_json(data: Any) -> str:
    """JSON that is safe inside a <script>: no `<` to end the element early, no separator a script cannot hold."""
    return (
        json.dumps(data, ensure_ascii=False, default=str)
        .replace("<", "\\u003c")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def page_document(html: str, data: Any) -> str:
    """The whole document a page runs in, as the web app's frame builds it (frontend/src/lib/page.ts)."""
    theme = ";".join(f"{k}:{v}" for k, v in VARS.items())
    return "\n".join(
        [
            "<!doctype html>",
            '<meta charset="utf-8">',
            f'<meta http-equiv="Content-Security-Policy" content="{POLICY}">',
            '<meta name="viewport" content="width=device-width, initial-scale=1">',
            f"<style>:root{{{theme}}}html,body{{margin:0;background:var(--bg);color:var(--ink)}}"
            "body{padding:16px;font:14px/1.5 system-ui,sans-serif}*{box-sizing:border-box}</style>",
            f"<script>{NO_PEERS}window.DATA={script_json(data)};</script>",
            _LINKS.sub("", html),
        ]
    )


def emptied(data: Any) -> Any:
    """The same data with nothing in it yet: every list empty, the rest as it is. What a page is handed on the
    first day of a week, which is when a script that takes the first of its rows throws."""
    if isinstance(data, list):
        return []
    if isinstance(data, dict):
        return {k: emptied(v) for k, v in data.items()}
    return data
