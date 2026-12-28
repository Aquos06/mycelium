"use client";

// The connectors: outside services Main can use. Add one by its address and how it signs in, see what it can do,
// and say which of its tools that change something may run. A token is typed here and not shown again.

import { ChevronDown } from "lucide-react";
import { useState, type FormEvent } from "react";
import { connectorError, useChangeConnector, useConnectors, useRemoveConnector } from "@/lib/queries";
import type { Connect, Connector, ConnectorAuth, KnownConnector } from "@/lib/schemas";
import { hostOf } from "@/lib/signin";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/Button";
import { ConnectorSignIn, connectorState } from "@/components/ui/ConnectorSignIn";
import { HoldConfirm } from "@/components/ui/HoldConfirm";
import { Card, Empty, ErrorLine, Mono, Note, Pill, Seg } from "@/components/ui/Primitives";
import { Heading } from "./index";

const FIELD = "h-8 min-w-0 rounded-btn border border-line-strong bg-surface px-2.5 text-[13px] outline-none focus:border-ink3";
const AUTH: { id: ConnectorAuth; label: string }[] = [
  { id: "oauth", label: "Sign in" },
  { id: "token", label: "Token" },
  { id: "none", label: "None" },
];
const NAME = /^[a-z][a-z0-9_]{1,30}$/;
const SEARCH_FROM = 12; // a longer list of known services gets a search box and scrolls

export function Connectors() {
  const { data, error, isPending } = useConnectors();
  const [open, setOpen] = useState<string | null>(null);
  const [adding, setAdding] = useState<Connect | null>(null);
  const list = data?.connectors ?? [];
  const added = adding !== null && list.some((c) => c.name === adding.name && c.state === "ok");
  const listed = adding && data?.catalog.find((k) => k.name === adding.name && k.url === adding.url);
  const note = listed?.note;
  return (
    <>
      <Heading
        title="Connectors"
        lead="Outside services Main can use: a calendar, a code host, a notes app. Each is an MCP server, reached by its address. You can also ask in chat: “connect my GitHub”."
      />
      <Card>
        {isPending && <Empty className="p-4">Asking the connectors service…</Empty>}
        {error && <ErrorLine className="p-4">{connectorError(error)}</ErrorLine>}
        {data && list.length === 0 && <Empty className="p-4">Nothing connected yet.</Empty>}
        {list.map((c) => (
          <Row key={c.name} c={c} ownApp={c.own_app || data?.catalog.find((k) => k.url === c.url)?.ready === false} open={open === c.name} onToggle={() => setOpen(open === c.name ? null : c.name)} />
        ))}
      </Card>
      <Heading title="Add one" lead="Pick a service, or give the address of any MCP server. You can also ask in chat: “connect my Strava”." level={2} />
      <Card className="flex flex-col gap-3 p-[18px]">
        <Known catalog={data?.catalog ?? []} taken={list.map((c) => c.name)} picked={adding?.name ?? null} onPick={setAdding} />
        <span className="text-[12.5px] text-ink2">Or any other, by its address. Its name is what you and Main call it.</span>
        <AddForm taken={list.map((c) => c.name)} onNamed={setAdding} />
        {adding && !added && (
          <div className="flex flex-col gap-2 border-t border-sunken pt-3">
            <span className="text-[12.5px] text-ink2">
              <span className="font-mono text-[12.5px] text-ink">{adding.name}</span>: what you type or sign in to goes to <strong className="font-medium text-ink">{hostOf(adding.url)}</strong>.
              {note && <> It {note}.</>}
            </span>
            <ConnectorSignIn want={adding} ownApp={listed ? !listed.ready : false} />
          </div>
        )}
        {added && <span className="text-[12.5px] text-ink2">{adding.name} is connected. It is in the list above.</span>}
      </Card>
      <Note className="rounded-card border border-line">
        A token or a sign-in is kept in a file only the connectors service reads. It is never put on the bus, never shown to a model and never
        sent back to this page. A tool that only reads runs when Main asks; one that changes something there runs only after you allow it here.
      </Note>
    </>
  );
}

/** The services whose address is known, by what they are for. One that is added already is shown and cannot be
 *  picked; one that lets no app register itself says it wants an app of your own. */
function Known({ catalog, taken, picked, onPick }: { catalog: KnownConnector[]; taken: string[]; picked: string | null; onPick: (c: Connect) => void }) {
  const [find, setFind] = useState("");
  if (catalog.length === 0) return null;
  const words = find.toLowerCase().split(/\s+/).filter(Boolean);
  const shown = catalog.filter((k) => words.every((w) => `${k.title} ${k.name} ${k.about} ${k.group}`.toLowerCase().includes(w)));
  const groups = [...new Set(shown.map((k) => k.group))];
  return (
    <div className="flex flex-col gap-3" role="group" aria-label="Known services">
      {catalog.length > SEARCH_FROM && (
        <input aria-label="Find a service" type="search" placeholder={`Find among ${catalog.length} services`} value={find} onChange={(e) => setFind(e.target.value)} autoComplete="off" spellCheck={false} className={cn(FIELD, "w-full sm:w-[280px]")} />
      )}
      {shown.length === 0 && <span className="text-[12.5px] text-ink2">None by that name. Any MCP server can still be added by its address, below.</span>}
      <div className={cn("flex flex-col gap-3", catalog.length > SEARCH_FROM && "max-h-[420px] overflow-y-auto pr-1")}>
      {groups.map((g) => (
        <div key={g} className="flex flex-col gap-1.5">
          <span className="text-[11.5px] font-medium tracking-wide text-ink3 uppercase">{g}</span>
          <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-3">
            {shown
              .filter((k) => k.group === g)
              .map((k) => {
                const have = taken.includes(k.name);
                return (
                  <button
                    key={k.name}
                    type="button"
                    disabled={have}
                    aria-pressed={picked === k.name}
                    title={k.ready ? k.url : `It ${k.note}`}
                    onClick={() => onPick({ name: k.name, url: k.url, auth: k.auth })}
                    className="flex min-h-[52px] flex-col items-start justify-center gap-0.5 rounded-row border border-line px-3 py-2 text-left enabled:hover:bg-hover disabled:opacity-55 aria-pressed:border-ink3 aria-pressed:bg-sunken"
                  >
                    <span className="flex w-full items-center gap-2 text-[13.5px] font-medium">
                      {k.title}
                      {(have || !k.ready) && <span className="ml-auto text-[11.5px] font-normal text-ink3">{have ? "Added" : "Your own app"}</span>}
                    </span>
                    <span className="text-[12px] leading-snug text-ink2">{k.about}</span>
                  </button>
                );
              })}
          </div>
        </div>
      ))}
      </div>
    </div>
  );
}

function AddForm({ taken, onNamed }: { taken: string[]; onNamed: (c: Connect) => void }) {
  const [name, setName] = useState("");
  const [url, setUrl] = useState("");
  const [auth, setAuth] = useState<ConnectorAuth>("oauth");
  const clean = name.trim().toLowerCase().replace(/[\s-]+/g, "_");
  const problem = !clean || !url.trim() ? null : !NAME.test(clean) ? "A name is 2 to 31 small letters, digits or _, starting with a letter." : taken.includes(clean) ? `There is a connector ${clean} already.` : !/^https?:\/\/\S+$/.test(url.trim()) ? "The address starts with https://" : null;

  function submit(e: FormEvent) {
    e.preventDefault();
    if (!clean || !url.trim() || problem) return;
    onNamed({ name: clean, url: url.trim(), auth });
  }

  return (
    <form className="flex flex-col gap-3" onSubmit={submit} aria-label="Add a connector">
      <div className="flex flex-wrap gap-2.5">
        <input aria-label="Name" placeholder="github" value={name} onChange={(e) => setName(e.target.value)} autoComplete="off" spellCheck={false} className={cn(FIELD, "w-[150px] font-mono text-[12.5px]")} />
        <input aria-label="Address" placeholder="https://…/mcp" value={url} onChange={(e) => setUrl(e.target.value)} autoComplete="off" spellCheck={false} inputMode="url" className={cn(FIELD, "flex-[1_1_260px] font-mono text-[12.5px]")} />
      </div>
      <div className="flex flex-wrap items-center gap-3">
        <span className="text-[12.5px] text-ink2">It signs in with</span>
        <Seg value={auth} options={AUTH} onChange={setAuth} label="How it signs in" />
        <Button type="submit" className="ml-auto" disabled={!clean || !url.trim() || problem !== null}>
          Next
        </Button>
      </div>
      {problem && <ErrorLine>{problem}</ErrorLine>}
    </form>
  );
}

const PILL = { ok: "running", paused: "paused", sign_in: "growing", error: "failed" } as const;
const WORD = { ok: "Connected", paused: "Paused", sign_in: "Sign in", error: "Not answering" } as const;

function Row({ c, ownApp, open, onToggle }: { c: Connector; ownApp: boolean; open: boolean; onToggle: () => void }) {
  const change = useChangeConnector();
  const remove = useRemoveConnector();
  const busy = change.isPending || remove.isPending;
  const error = connectorError(change.error ?? remove.error);
  const panel = `connector-${c.name}`;
  const writes = c.tools.filter((t) => !t.reads);
  return (
    <div className="border-b border-sunken last:border-b-0" data-connector-row={c.name}>
      <button type="button" aria-expanded={open} aria-controls={panel} onClick={onToggle} className={cn("group flex min-h-12 w-full items-center gap-3.5 px-[18px] py-2.5 text-left hover:bg-paper", open && "bg-paper")}>
        <span className="flex min-w-0 flex-1 flex-col leading-[1.35]">
          <span className="font-mono text-[13.5px] font-medium">{c.name}</span>
          <span className="truncate text-[12px] text-ink3">{hostOf(c.url)}</span>
        </span>
        <span className="hidden text-[12.5px] text-ink2 sm:block">{c.state === "ok" ? `${c.tools.length} ${c.tools.length === 1 ? "tool" : "tools"}` : ""}</span>
        <Pill kind={PILL[c.state]} label={WORD[c.state]} />
        <ChevronDown className={cn("size-3.5 shrink-0 text-ink4 transition-[rotate,color] duration-150 group-hover:text-ink2", open && "rotate-180 text-ink2")} aria-hidden="true" />
      </button>
      {open && (
        <div id={panel} className="flex animate-rise flex-col gap-4 border-t border-sunken bg-paper px-[18px] py-4">
          <div className="flex flex-col gap-1">
            <Mono className="text-[11.5px] break-all text-ink3">{c.url}</Mono>
            {c.state !== "ok" && <span className="text-[12.5px] text-ink2">{connectorState(c)}</span>}
          </div>
          {c.state !== "paused" && c.auth !== "none" && <ConnectorSignIn want={{ name: c.name, url: c.url, auth: c.auth }} ownApp={ownApp} />}
          {c.tools.length > 0 && (
            <ul className="m-0 flex list-none flex-col p-0" aria-label={`${c.name} tools`}>
              {c.tools.map((t) => (
                <li key={t.name} className="flex items-start gap-3 border-t border-sunken py-2 first:border-t-0">
                  <span className="flex min-w-0 flex-1 flex-col leading-snug">
                    <Mono className="text-[12.5px]">{t.name}</Mono>
                    {t.description && <span className="text-[12.5px] text-pretty text-ink2">{t.description}</span>}
                  </span>
                  {t.reads ? (
                    <span className="shrink-0 pt-0.5 text-[12px] text-ink3">Reads only</span>
                  ) : (
                    <label className="flex shrink-0 cursor-pointer items-center gap-2 pt-0.5 text-[12.5px] text-ink2">
                      <input
                        type="checkbox"
                        className="size-3.5 accent-[var(--color-ink)]"
                        checked={t.allowed}
                        disabled={busy}
                        aria-label={`Let Main run ${t.name}`}
                        onChange={(e) => change.mutate({ name: c.name, allow: { [t.name]: e.target.checked } })}
                      />
                      Let Main run it
                    </label>
                  )}
                </li>
              ))}
            </ul>
          )}
          {writes.length > 0 && <span className="text-[12px] text-ink3">A tool that is not marked as reading only may change something at {hostOf(c.url)}. Main can run it only when its box is ticked.</span>}
          <div className="flex flex-wrap items-center gap-2">
            <Button type="button" size="sm" disabled={busy} onClick={() => change.mutate({ name: c.name, paused: c.state !== "paused" })}>
              {c.state === "paused" ? "Resume" : "Pause"}
            </Button>
            <span className="ml-auto flex items-center gap-2">
              {error && <ErrorLine>{error}</ErrorLine>}
              <HoldConfirm tone="danger" label={`Remove the connector ${c.name}`} title="Hold to remove this connector and forget its sign-in" disabled={busy} onConfirm={() => remove.mutate(c.name)}>
                Hold to remove
              </HoldConfirm>
            </span>
          </div>
        </div>
      )}
    </div>
  );
}
