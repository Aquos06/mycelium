"use client";

// How a connector gets its sign-in, wherever it is offered (under a reply of Main's, on the settings page): a
// field for a token, or a button that takes you to the service's own page, or a plain Add for an open server.
// A token typed here goes to the gateway and is not shown again; it never passes through the chat or a model.

import { useState, type FormEvent } from "react";
import { connectorError, useConnectorSignIn, useConnectors, useSaveConnector } from "@/lib/queries";
import type { Connect, Connector } from "@/lib/schemas";
import { hostOf, openSignInTab } from "@/lib/signin";
import { Button } from "@/components/ui/Button";
import { ErrorLine, Spinner } from "@/components/ui/Primitives";

const FIELD = "h-8 min-w-0 flex-1 rounded-btn border border-line-strong bg-surface px-2.5 font-mono text-[12.5px] outline-none focus:border-ink3";

/** What a connector is doing now, in a few words. */
export function connectorState(c: Connector | undefined): string {
  if (!c) return "Not added yet";
  if (c.state === "ok") return `Connected · ${c.tools.length} ${c.tools.length === 1 ? "tool" : "tools"}`;
  if (c.state === "paused") return "Paused";
  if (c.state === "sign_in") return c.auth === "token" ? "It refused the token" : "Needs signing in";
  return c.error || "Not answering";
}

export function ConnectorSignIn({ want }: { want: Connect }) {
  const [waiting, setWaiting] = useState(false); // a sign-in is open in another tab
  const { data } = useConnectors({ signingIn: waiting });
  const have = data?.connectors.find((c) => c.name === want.name);
  const same = have !== undefined && have.url === want.url && have.auth === want.auth;
  const connected = same && have.state === "ok";
  const save = useSaveConnector();
  const signIn = useConnectorSignIn();
  const [token, setToken] = useState("");
  const busy = save.isPending || signIn.isPending;
  const error = connectorError(save.error ?? signIn.error);
  const noOauth = want.auth === "oauth" && data !== undefined && !data.oauth;
  if (waiting && connected) setWaiting(false);

  function submitToken(e: FormEvent) {
    e.preventDefault();
    if (!token.trim() || busy) return;
    save.mutate({ name: want.name, url: want.url, auth: "token", token: token.trim() }, { onSuccess: () => setToken("") });
  }

  async function connect() {
    const tab = openSignInTab(); // now, in the click: a browser opens no tab later
    signIn.reset();
    try {
      if (!same) await save.mutateAsync({ name: want.name, url: want.url, auth: "oauth" });
      tab.go((await signIn.mutateAsync(want.name)).url);
      setWaiting(true);
    } catch {
      tab.close(); // the hooks hold the error
    }
  }

  return (
    <div className="flex flex-col gap-2" data-connector={want.name}>
      {want.auth === "token" && (
        <form className="flex flex-wrap items-center gap-2" onSubmit={submitToken} aria-label={`Token for ${want.name}`}>
          <input
            type="password"
            autoComplete="off"
            spellCheck={false}
            placeholder={connected ? "a new token replaces it" : "paste the token"}
            aria-label={`${want.name} token`}
            value={token}
            onChange={(e) => setToken(e.target.value)}
            disabled={save.isPending}
            className={FIELD}
          />
          <Button type="submit" variant="primary" disabled={!token.trim() || busy}>
            {save.isPending && <Spinner />} {connected ? "Replace" : "Connect"}
          </Button>
        </form>
      )}
      {want.auth === "oauth" && (
        <div className="flex flex-wrap items-center gap-2.5">
          <Button type="button" variant={connected ? "default" : "primary"} disabled={busy || noOauth} onClick={() => void connect()}>
            {busy && <Spinner ink={connected} />} {connected ? "Sign in again" : waiting ? "Open the sign-in again" : `Sign in at ${hostOf(want.url)}`}
          </Button>
          {waiting && <span className="text-[12.5px] text-ink3">Waiting for you to finish in the other tab…</span>}
        </div>
      )}
      {want.auth === "none" && !connected && (
        <Button type="button" variant="primary" className="self-start" disabled={busy} onClick={() => save.mutate({ name: want.name, url: want.url, auth: "none" })}>
          {save.isPending && <Spinner />} Add it
        </Button>
      )}
      {noOauth && <ErrorLine>This gateway does not know its own address, so it cannot run a sign-in: set WEB_PUBLIC_URL in .env.</ErrorLine>}
      {error && <ErrorLine>{error}</ErrorLine>}
      {same && !error && (
        <span className="text-[12.5px] text-ink2" role="status">
          {connectorState(have)}
        </span>
      )}
    </div>
  );
}
