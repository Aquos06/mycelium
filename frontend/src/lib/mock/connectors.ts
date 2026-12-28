// The connectors as the mock world has them: a calendar that is connected, a notes app that stopped answering, and
// whatever is added while the page is open. A token is checked for shape and dropped: nothing here keeps one.

import { ApiError } from "@/lib/api/client";
import type { Connector, ConnectorCallback, ConnectorIn, ConnectorOut, ConnectorRemoved, ConnectorSignIn, Connectors, ConnectorTool, KnownConnector } from "@/lib/schemas";

export const MOCK_SIGN_IN_MS = 900; // how long a sign-in "in the other tab" takes here

const TOOLS: Record<string, ConnectorTool[]> = {
  calendar: [
    { name: "list_events", description: "Events between two days, earliest first.", reads: true, allowed: true },
    { name: "find_free_time", description: "Free slots on a day, at least so many minutes long.", reads: true, allowed: true },
    { name: "create_event", description: "Put an event on the calendar.", reads: false, allowed: false },
  ],
  github: [
    { name: "list_issues", description: "Issues of a repository, newest first.", reads: true, allowed: true },
    { name: "search_code", description: "Search code across repositories.", reads: true, allowed: true },
    { name: "create_issue", description: "Open an issue.", reads: false, allowed: false },
  ],
};
const ANY: ConnectorTool[] = [{ name: "search", description: "Search what it holds.", reads: true, allowed: true }];

const seed = (): Connector[] => [
  { name: "calendar", url: "https://calendar.example/mcp", auth: "oauth", state: "ok", error: "", tools: TOOLS.calendar.map((t) => ({ ...t })), added: "2026-12-20T09:00:00Z", own_app: false },
  { name: "notes", url: "https://notes.example/mcp", auth: "token", state: "error", error: "ConnectError: it did not answer", tools: [], added: "2026-12-11T09:00:00Z", own_app: false },
];
let list: Connector[] = seed();

export function resetMockConnectors(): void {
  list = seed();
}

const find = (name: string) => {
  const c = list.find((x) => x.name === name);
  if (!c) throw new ApiError(404, `no connector '${name}'`);
  return c;
};
const put = (c: Connector) => {
  list = [...list.filter((x) => x.name !== c.name), c].sort((a, b) => a.name.localeCompare(b.name));
  return c;
};
const connected = (c: Connector): Connector => ({ ...c, state: "ok", error: "", tools: (TOOLS[c.name] ?? ANY).map((t) => ({ ...t })) });

const known = (name: string, title: string, about: string, group: string, url: string, more: Partial<KnownConnector> = {}): KnownConnector => ({ name, title, about, group, url, auth: "oauth", note: "", ready: true, ...more });

/** Some of mycelium_sdk.connector_catalog's entries: every kind the page draws, and enough of them for its search box. */
export const MOCK_CATALOG: KnownConnector[] = [
  known("strava", "Strava", "your activities, routes and training", "Health", "https://mcp.strava.com/mcp", { note: "needs a Strava subscription; Strava may turn away an app it does not know" }),
  known("hevy", "Hevy", "your workouts", "Health", "https://mcp.hevy.com/mcp", { ready: false, note: "needs an app you register with Hevy yourself: its client id and secret go in Settings > Connectors" }),
  known("notion", "Notion", "pages, notes and databases", "Notes and tasks", "https://mcp.notion.com/mcp"),
  known("todoist", "Todoist", "tasks and projects", "Notes and tasks", "https://ai.todoist.net/mcp"),
  known("linear", "Linear", "issues and projects", "Notes and tasks", "https://mcp.linear.app/mcp"),
  known("calendly", "Calendly", "scheduling links and bookings", "Mail, calendar and files", "https://mcp.calendly.com"),
  known("dropbox", "Dropbox", "your files", "Mail, calendar and files", "https://mcp.dropbox.com/mcp"),
  known("gmail", "Gmail", "your mail", "Mail, calendar and files", "https://gmailmcp.googleapis.com/mcp/v1", { ready: false, note: "needs an app you register with Google (a Cloud project with the Gmail MCP API on) yourself: its client id and secret go in Settings > Connectors" }),
  known("granola", "Granola", "meeting notes", "Meetings and messages", "https://mcp.granola.ai/mcp"),
  known("github", "GitHub", "repositories, issues and pull requests", "Code", "https://api.githubcopilot.com/mcp/", { auth: "token", note: "takes a personal access token, made under GitHub's Settings, Developer settings" }),
  known("sentry", "Sentry", "errors and performance of your apps", "Code", "https://mcp.sentry.dev/mcp"),
  known("exa", "Exa", "web search", "Search and reference", "https://mcp.exa.ai/mcp", { auth: "none" }),
  known("wolfram", "Wolfram", "computation and facts", "Search and reference", "https://agenttools.wolfram.com/mcp", { auth: "none" }),
  known("stripe", "Stripe", "payments, customers and invoices", "Money", "https://mcp.stripe.com"),
  known("canva", "Canva", "your designs", "Design and sites", "https://mcp.canva.com/mcp"),
  known("kiwi", "Kiwi.com", "flight search", "Travel and home", "https://mcp.kiwi.com"),
];

export function mockConnectors(): Connectors {
  return { connectors: list.map((c) => ({ ...c })), oauth: true, returns_to: "https://mycelium.example/api/v1/connectors/oauth/", catalog: MOCK_CATALOG };
}

/** PUT /connectors/{name}: the same refusals as mycelium_sdk.connectors. A token "wrong" is one the service refuses. */
export function mockSaveConnector(name: string, body: ConnectorIn): ConnectorOut {
  if (!/^[a-z][a-z0-9_]{1,30}$/.test(name)) throw new ApiError(422, "a connector's name is 2 to 31 small letters, digits or _, starting with a letter");
  if (!/^https:\/\/\S+$/.test(body.url) && !/^http:\/\/(localhost|127\.|192\.168\.|10\.)/.test(body.url)) throw new ApiError(422, "http:// is only for a server on this machine or your own network; use https://");
  const was = list.find((c) => c.name === name);
  const same = was !== undefined && was.url === body.url && was.auth === body.auth;
  const token = (body.token ?? "").trim();
  if (body.auth === "token" && !token && !same) throw new ApiError(422, "this connector needs its token");
  if (token && !/^[\x21-\x7e]+$/.test(token)) throw new ApiError(422, "the key has a space, a line break or a character no API key has");
  const clientId = body.auth === "oauth" ? (body.client_id ?? "").trim() : "";
  const listed = MOCK_CATALOG.find((k) => k.url === body.url);
  if (body.auth === "oauth" && listed && !listed.ready && !clientId) throw new ApiError(422, `${listed.title} lets no app register itself: register one with ${listed.title} and give its client id and secret here`);
  const base: Connector = { name, url: body.url, auth: body.auth, state: "sign_in", error: "", tools: [], added: was?.added || new Date().toISOString(), own_app: clientId !== "" };
  if (body.auth === "oauth") return { connector: put(same && was && !clientId ? was : { ...base, error: "it wants a sign-in, or refused the token" }) };
  if (body.auth === "token" && token === "wrong") return { connector: put({ ...base, error: "it refused the sign-in (401)" }) };
  return { connector: put(connected(base)) };
}

/** GET /connectors/callback: one address per sign-in host, as the gateway makes them. */
export function mockConnectorCallback(url: string): ConnectorCallback {
  const host = new URL(url).host.replace(/[^a-z0-9]/g, "");
  return { address: `https://mycelium.example/api/v1/connectors/oauth/${host}/callback` };
}

export function mockChangeConnector(name: string, body: { paused?: boolean; allow?: Record<string, boolean> }): ConnectorOut {
  const c = find(name);
  const allow = body.allow ?? {};
  const tools = c.tools.map((t) => (t.name in allow && !t.reads ? { ...t, allowed: allow[t.name] } : t));
  if (body.paused === true) return { connector: put({ ...c, state: "paused", tools: [] }) };
  if (body.paused === false && c.state === "paused") return { connector: put(connected(c)) };
  return { connector: put({ ...c, tools }) };
}

export function mockRemoveConnector(name: string): ConnectorRemoved {
  find(name);
  list = list.filter((c) => c.name !== name);
  return { name };
}

/** POST /connectors/{name}/oauth. There is no other site to go to here: the "sign-in" finishes by itself a moment
 *  later, as if it had been done in the other tab. */
export function mockConnectorSignIn(name: string): ConnectorSignIn {
  const c = find(name);
  if (c.auth !== "oauth") throw new ApiError(400, `${name} does not sign in: it uses ${c.auth === "token" ? "a token" : "no sign-in"}`);
  setTimeout(() => {
    const now = list.find((x) => x.name === name);
    if (now) put(connected(now));
  }, MOCK_SIGN_IN_MS);
  return { url: "" };
}
