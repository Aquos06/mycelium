"use client";

// Which keys the gateway needs, whether each one is set, and a field to set one. Never a value: a key typed
// here goes to the gateway and is not shown again, here or anywhere.

import { useState, type FormEvent } from "react";
import { gatewayError, useGatewayConfig, useRemoveKey, useSetKey } from "@/lib/queries";
import type { KeySource } from "@/lib/schemas";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/Button";
import { Card, Empty, ErrorLine, Mono, Note, Spinner } from "@/components/ui/Primitives";
import { Heading } from "./index";
import { KIND_NAMES } from "./env";

interface Row {
  vendors: Set<string>;
  slots: Set<string>;
  ok: boolean;
  source: KeySource | null;
}

const FIELD = "h-[30px] min-w-0 flex-1 rounded-btn border border-line-strong bg-surface px-2.5 font-mono text-[12.5px] outline-none focus:border-ink3";

export function Keys() {
  const { data: config } = useGatewayConfig();
  const rows = new Map<string, Row>();
  if (config) {
    for (const [slot, s] of Object.entries(config.slots)) {
      for (const p of Object.values(s.providers)) {
        if (!p.key_env) continue; // a local kind that reads no key; one that names a key_env (a vLLM with --api-key) has a row
        const r = rows.get(p.key_env) ?? { vendors: new Set(), slots: new Set(), ok: p.key_state === "ok" || p.key_source !== null, source: p.key_source };
        r.vendors.add(KIND_NAMES[p.kind] ?? p.kind);
        r.slots.add(slot);
        rows.set(p.key_env, r);
      }
    }
  }
  return (
    <>
      <Heading
        title="API keys"
        lead={
          <>
            A key comes from the stack&apos;s environment (<Mono>.env</Mono>) or from this page. One saved here is used at once and wins over the
            one in <Mono>.env</Mono>. The gateway reports only whether each key is set, never the key.
          </>
        }
      />
      <Card>
        {rows.size === 0 && <Empty className="p-4">{config ? "No provider in providers.yaml needs a key." : "Asking the gateway…"}</Empty>}
        {[...rows.entries()].map(([env, r]) => (
          <KeyRow key={env} env={env} r={r} />
        ))}
      </Card>
      <Note className="rounded-card border border-line">
        A key saved here is written to a file only the gateway reads; it is never put on the bus and never sent back to this page. Remove takes
        it out again, and the one in <Mono>.env</Mono> is used if there is one. The coding agents&apos; own key (Claude Code) is still{" "}
        <Mono>ANTHROPIC_API_KEY</Mono> in <Mono>.env</Mono>, read by the supervisor when it starts.
      </Note>
    </>
  );
}

function KeyRow({ env, r }: { env: string; r: Row }) {
  const [value, setValue] = useState("");
  const save = useSetKey();
  const remove = useRemoveKey();
  const busy = save.isPending || remove.isPending;
  const error = gatewayError(save.error ?? remove.error);
  const state = !r.ok ? "not set" : r.source === "settings" ? "set here" : "set in .env";

  function submit(e: FormEvent) {
    e.preventDefault();
    const key = value.trim();
    if (!key || busy) return;
    remove.reset();
    save.mutate({ env, value: key }, { onSuccess: () => setValue("") }); // the field (disabled meanwhile) forgets it once saved
  }

  return (
    <div className="flex flex-col gap-2.5 border-b border-sunken px-[18px] py-3 last:border-b-0" data-key={env}>
      <div className="flex flex-wrap items-center gap-3.5">
        <span className={cn("size-[7px] shrink-0 rounded-full", r.ok ? "bg-moss" : "bg-line-strong")} />
        <div className="flex min-w-0 flex-[1_1_200px] flex-col leading-[1.35]">
          <span className="text-[13.5px] font-medium">{[...r.vendors].join(", ")}</span>
          <span className="text-[12px] text-ink3">
            <Mono>{env}</Mono> · used by {[...r.slots].join(", ")}
          </span>
        </div>
        <Mono className={cn("text-[12.5px]", !r.ok && "text-ink3")}>{state}</Mono>
      </div>
      <form className="flex flex-wrap items-center gap-2 pl-[21px]" onSubmit={submit} aria-label={`Set ${env}`}>
        <input
          type="password"
          autoComplete="off"
          spellCheck={false}
          placeholder={r.ok ? "a new key replaces it" : "paste the key"}
          aria-label={`${env} key`}
          value={value}
          onChange={(e) => setValue(e.target.value)}
          disabled={save.isPending}
          className={FIELD}
        />
        <Button type="submit" size="sm" variant="primary" disabled={!value.trim() || busy}>
          {save.isPending && <Spinner />} Save
        </Button>
        {r.source === "settings" && (
          <Button
            type="button"
            size="sm"
            disabled={busy}
            aria-label={`Remove ${env}`}
            onClick={() => {
              save.reset();
              remove.mutate(env);
            }}
          >
            {remove.isPending && <Spinner ink />} Remove
          </Button>
        )}
      </form>
      {error && <ErrorLine className="pl-[21px]">{error}</ErrorLine>}
    </div>
  );
}
