"use client";

// How a connector gets its sign-in, wherever it is offered (under a reply of Main's, on the settings page): a
// field for a token, or a button that takes you to the service's own page, or a plain Add for an open server.
// A token typed here goes to the gateway and is not shown again; it never passes through the chat or a model. The
// same holds for the id and secret of an app you registered yourself, for a service that lets no app register itself.

import { useState, type FormEvent } from "react";
import { connectorError, useConnectorCallback, useConnectorSignIn, useConnectors, useSaveConnector } from "@/lib/queries";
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

export function ConnectorSignIn({ want, ownApp = false }: { want: Connect; ownApp?: boolean }) {
  const [waiting, setWaiting] = useState(false); // a sign-in is open in another tab
  const { data } = useConnectors({ signingIn: waiting });
  const have = data?.connectors.find((c) => c.name === want.name);
  const same = have !== undefined && have.url === want.url && have.auth === want.auth;
  const connected = same && have.state === "ok";
  const save = useSaveConnector();
  const signIn = useConnectorSignIn();
  const [token, setToken] = useState("");
  const [clientId, setClientId] = useState("");
  const [clientSecret, setClientSecret] = useState("");
  const hasApp = same && have.own_app; // an app is stored for it already: the fields may stay empty
  const asksApp = want.auth === "oauth" && (ownApp || hasApp);
  const noApp = asksApp && !hasApp && !clientId.trim();
  const secretAlone = asksApp && clientSecret.trim() !== "" && !clientId.trim(); // a secret is saved with its id
  const callback = useConnectorCallback(want.url, asksApp && data?.oauth === true).data?.address;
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
      if (asksApp && clientId.trim()) {
        await save.mutateAsync({ name: want.name, url: want.url, auth: "oauth", client_id: clientId.trim(), client_secret: clientSecret.trim() });
        setClientId("");
        setClientSecret("");
      } else if (!same) await save.mutateAsync({ name: want.name, url: want.url, auth: "oauth" });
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
      {asksApp && (
        <div className="flex flex-col gap-2" role="group" aria-label={`Your app at ${hostOf(want.url)}`}>
          <span className="text-[12.5px] text-pretty text-ink2">
            {hostOf(want.url)} lets in only an app registered with it. Register one there with the callback below, then type what it gave you.
          </span>
          {callback ? (
            <span className="flex flex-col gap-0.5 text-[12.5px] text-ink2">
              <span>
                Callback address (redirect URI): <span className="font-mono text-[12px] break-all text-ink select-all">{callback}</span>
              </span>
              <span>
                Where only a domain is asked for: <strong className="font-mono text-[12px] font-medium text-ink">{hostOf(callback)}</strong>
              </span>
            </span>
          ) : (
            data?.returns_to && (
              <span className="text-[12.5px] text-ink2">
                Callback domain: <strong className="font-mono text-[12px] font-medium text-ink">{hostOf(data.returns_to)}</strong>
              </span>
            )
          )}
          <div className="flex flex-wrap items-center gap-2">
            <input autoComplete="off" spellCheck={false} placeholder={hasApp ? "a new client id replaces the app" : "client id"} aria-label={`${want.name} client id`} value={clientId} onChange={(e) => setClientId(e.target.value)} disabled={busy} className={FIELD} />
            <input type="password" autoComplete="off" spellCheck={false} placeholder="client secret" aria-label={`${want.name} client secret`} value={clientSecret} onChange={(e) => setClientSecret(e.target.value)} disabled={busy} className={FIELD} />
          </div>
        </div>
      )}
      {want.auth === "oauth" && (
        <div className="flex flex-wrap items-center gap-2.5">
          <Button type="button" variant={connected ? "default" : "primary"} disabled={busy || noOauth || noApp || secretAlone} onClick={() => void connect()}>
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
      {secretAlone && <ErrorLine>Type the client id too: a secret is saved together with its id.</ErrorLine>}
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
