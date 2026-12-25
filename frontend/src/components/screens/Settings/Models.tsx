"use client";

// The slots and their providers, as the gateway holds them; the month's spend against the budget. Each slot has
// one dropdown: every model every one of its providers serves, grouped by provider. A pick makes that provider
// the one that answers, on that model, and the gateway keeps it. The vendors are asked when the dropdown opens.

import CountUp from "@/components/reactbits/CountUp";
import { Popover } from "@base-ui/react/popover";
import { ChevronDown } from "lucide-react";
import { useState } from "react";
import { usd } from "@/lib/format";
import { gatewayError, useGatewayConfig, useSetGatewayConfig, useSlotModels, useUsage } from "@/lib/queries";
import type { ModelInfo, SlotInfo } from "@/lib/schemas";
import { cn } from "@/lib/utils";
import { Card, Empty, ErrorLine, Mono, Note, Spinner, Tag } from "@/components/ui/Primitives";
import { Heading } from "./index";
import { SLOT_WORDS } from "./env";

type SetConfig = ReturnType<typeof useSetGatewayConfig>;

export function Models() {
  const config = useGatewayConfig();
  const { data: usage } = useUsage();
  const set = useSetGatewayConfig();
  const error = gatewayError(config.error);
  return (
    <>
      <Heading
        title="Models"
        lead="Each slot is one job the system needs a model for. The active provider answers; a shadow gets every request too and only logs. Pick a slot's model from its list: every model each of its providers serves. Keys stay in the stack's environment, this page only sees whether they are set."
      />
      {error && <ErrorLine>{error}</ErrorLine>}
      {set.error && <ErrorLine>{gatewayError(set.error)}</ErrorLine>}
      {usage && (
        <Card className="flex flex-col gap-3 px-[18px] py-4" aria-label="Monthly budget">
          <div className="flex flex-wrap items-baseline gap-2">
            <span className="text-[14px] font-semibold">Monthly budget</span>
            <Mono className="text-[11.5px] text-ink3">budget_usd_month</Mono>
            <span className="ml-auto text-[20px] font-semibold tracking-[-0.02em]">
              <CountUp to={usage.usd} prefix="$" decimals={2} duration={0.9} trigger="load" aria-label={usd(usage.usd)} />{" "}
              <small className="text-[13px] font-normal text-ink3">of {usage.budget_usd_month === null ? "no limit" : usd(usage.budget_usd_month)}</small>
            </span>
          </div>
          <div className="flex h-1.5 overflow-hidden rounded-[3px] bg-sunken">
            <div
              className="origin-left animate-fill rounded-[3px] bg-brain transition-[width] duration-500"
              style={{ width: usage.budget_usd_month ? `${Math.min(100, (usage.usd / usage.budget_usd_month) * 100).toFixed(1)}%` : "0%" }}
            />
          </div>
          <div className="flex flex-wrap gap-4 text-[12.5px] text-ink2">
            <span>
              <span className="mr-1.5 inline-block size-2 rounded-[2px] bg-brain align-middle" />
              {usage.calls} {usage.calls === 1 ? "call" : "calls"} in {usage.month}
            </span>
            <span>
              {(usage.input_tokens / 1000).toFixed(1)}k tokens in · {(usage.output_tokens / 1000).toFixed(1)}k out
            </span>
            <span className="ml-auto text-ink3">Resets on the 1st</span>
          </div>
        </Card>
      )}
      {config.data &&
        Object.entries(config.data.slots).map(([name, slot]) => <Slot key={name} name={name} slot={slot} set={set} />)}
      {config.isPending && <Empty>Asking the gateway…</Empty>}
      <Note className="rounded-card border border-line">
        The seed is <Mono>services/gateway/providers.yaml</Mono> and <Mono>&lt;SLOT&gt;_PROVIDER</Mono> in <Mono>.env</Mono>. A choice made
        here is kept by the gateway across restarts and applies from the next call; choose the seed&apos;s again to go back to it.
      </Note>
    </>
  );
}

function Slot({ name, slot, set }: { name: string; slot: SlotInfo; set: SetConfig }) {
  const [title, desc] = SLOT_WORDS[name] ?? [name[0].toUpperCase() + name.slice(1), `The ${name} slot.`];
  const p = slot.providers[slot.active];
  const busy = set.isPending && set.variables?.slot === name;
  const key = !p
    ? null
    : p.key_state === "not-needed"
      ? { cls: "text-ink3", text: "Local · no key" }
      : p.key_state === "ok"
        ? { cls: "text-moss", text: `${p.key_env} set` }
        : { cls: "text-amber", text: `${p.key_env} missing` };
  const price = !p
    ? ""
    : !p.price_known
      ? "price not known · not counted"
      : p.price_in_per_m || p.price_out_per_m
        ? perMillion(p.price_in_per_m, p.price_out_per_m)
        : p.key_state === "not-needed"
          ? "free"
          : "—";
  return (
    <section className="flex flex-col gap-2.5" aria-label={title}>
      <div className="flex flex-wrap items-baseline gap-2.5">
        <h2 className="m-0 text-[15px] font-semibold">{title}</h2>
        <Mono className="text-[11.5px] text-ink3">{name.toUpperCase()}_PROVIDER</Mono>
        {slot.task !== "complete" && <Tag>{slot.task}</Tag>}
      </div>
      <span className="-mt-1.5 text-[13px] text-pretty text-ink2">{desc}</span>
      <Card className="overflow-hidden">
        <div className="flex flex-col gap-2 px-4 py-3" data-active={slot.active}>
          <ModelPicker slotName={name} title={title} slot={slot} busy={busy} disabled={set.isPending} onPick={(provider, model) => set.mutate({ slot: name, active: provider, provider, model })} />
          {p && key && (
            <div className="flex flex-wrap items-center gap-x-3 gap-y-0.5 text-[12px] text-ink3">
              <Mono className="min-w-0 truncate text-[11.5px]">
                {p.endpoint ?? "Anthropic SDK"} · max_tokens {p.max_tokens}
                {p.seed_model && p.seed_model !== p.model && ` · seed ${p.seed_model}`}
              </Mono>
              <span className={cn("ml-auto inline-flex items-center gap-[5px]", key.cls)}>
                <span className="size-1.5 rounded-full bg-current" />
                {key.text}
              </span>
              <span className={cn(!p.price_known && "text-amber")}>{price}</span>
            </div>
          )}
        </div>
        <Note>
          {slot.locked
            ? `Fixed: ${slot.locked}.`
            : slot.shadow
              ? `${slot.shadow} (${slot.providers[slot.shadow]?.model ?? "?"}) shadows ${slot.active}: it gets every request and only logs, for comparing before you switch.`
              : "No shadow. To try another provider side by side, set `shadow:` on this slot in providers.yaml."}
          {slot.seed_active && slot.seed_active !== slot.active && ` The seed's provider is ${slot.seed_active}.`}
        </Note>
      </Card>
    </section>
  );
}

const TRIGGER =
  "group flex h-10 w-full items-center gap-2 rounded-btn border border-line-strong bg-surface px-3 text-left enabled:cursor-pointer enabled:hover:bg-sidebar disabled:cursor-default";

/** The slot's dropdown: what answers now on its face, and every provider's models behind it. */
function ModelPicker({
  slotName,
  title,
  slot,
  busy,
  disabled,
  onPick,
}: {
  slotName: string;
  title: string;
  slot: SlotInfo;
  busy: boolean; // this slot's change is on its way to the gateway
  disabled: boolean;
  onPick: (provider: string, model: string) => void;
}) {
  const [open, setOpen] = useState(false);
  const [filter, setFilter] = useState("");
  const names = Object.keys(slot.providers);
  // a provider without its key cannot be asked for a list, nor answer
  const lists = useSlotModels(
    slotName,
    names.map((n) => ({ name: n, ask: slot.providers[n].key_state !== "missing" })),
    open,
  );
  const active = slot.providers[slot.active];
  const face = (
    <>
      <Mono className="min-w-0 truncate text-[13.5px] font-medium text-ink">{active?.model ?? slot.active}</Mono>
      <Tag>{active && slot.active !== active.kind ? `${slot.active} · ${active.kind}` : slot.active}</Tag>
    </>
  );
  if (slot.locked) return <div className={cn(TRIGGER, "border-dashed")}>{face}</div>;
  const needle = filter.trim().toLowerCase();
  const matches = (m: ModelInfo) => !needle || m.id.toLowerCase().includes(needle) || (m.name ?? "").toLowerCase().includes(needle);
  return (
    <Popover.Root
      open={open}
      onOpenChange={(o) => {
        setOpen(o);
        if (!o) setFilter("");
      }}
    >
      <Popover.Trigger className={TRIGGER} disabled={disabled} aria-label={`Model for ${title}`}>
        {face}
        {busy ? <Spinner ink className="ml-auto" /> : <ChevronDown className="ml-auto size-4 shrink-0 text-ink3 transition-transform duration-200 ease-spring group-data-[popup-open]:rotate-180" aria-hidden="true" />}
      </Popover.Trigger>
      <Popover.Portal>
        <Popover.Positioner align="start" sideOffset={6} className="z-50">
          <Popover.Popup
            aria-label={`Models for ${title}`}
            className="flex max-h-[min(460px,var(--available-height))] w-[min(600px,calc(100vw-32px))] flex-col overflow-hidden origin-top animate-slide-down rounded-card border border-line-strong bg-raised shadow-raised outline-none"
          >
            <input
              type="search"
              autoFocus
              value={filter}
              onChange={(e) => setFilter(e.target.value)}
              placeholder="Filter models"
              aria-label={`Filter models for ${title}`}
              className="h-9 shrink-0 border-b border-line bg-surface px-3 text-[13px] text-ink outline-none"
            />
            <div className="min-h-0 flex-1 overflow-y-auto">
              {names.map((pname, i) => {
                const p = slot.providers[pname];
                const list = lists[i];
                const shadow = slot.shadow === pname;
                const why = p.key_state === "missing" ? `${p.key_env} missing` : shadow ? "shadow · cannot also answer" : null;
                // without a list (no key, still asking, the vendor did not answer) the provider's own model is the one row
                const models = (list.data?.models ?? [{ id: p.model, name: null, created: null, context: null, price_in_per_m: null, price_out_per_m: null }]).filter(matches);
                return (
                  <div key={pname} role="group" aria-label={`${pname} models`} data-provider={pname} className="border-b border-sunken last:border-b-0">
                    <div className="sticky top-0 flex flex-wrap items-center gap-2 bg-paper px-3 py-1.5 text-[12px] text-ink3">
                      <span className="font-medium text-ink2">{pname}</span>
                      {pname !== p.kind && <Tag>{p.kind}</Tag>}
                      {list.data?.listed && <span>{list.data.models.length} {list.data.models.length === 1 ? "model" : "models"}</span>}
                      {list.isFetching && <Spinner ink />}
                      {why && <span className="ml-auto text-amber">{why}</span>}
                    </div>
                    {list.error && <ErrorLine className="block px-3 py-1.5">{gatewayError(list.error)}</ErrorLine>}
                    <ul className="m-0 list-none p-0">
                      {models.map((m) => (
                        <ModelRow
                          key={m.id}
                          m={m}
                          provider={pname}
                          current={slot.active === pname && m.id === p.model}
                          disabled={disabled || why !== null}
                          onPick={() => {
                            setOpen(false);
                            setFilter("");
                            onPick(pname, m.id);
                          }}
                        />
                      ))}
                      {models.length === 0 && <li className="px-3 py-1.5 text-[12.5px] text-ink3">Nothing matches “{filter}”.</li>}
                    </ul>
                  </div>
                );
              })}
            </div>
          </Popover.Popup>
        </Popover.Positioner>
      </Popover.Portal>
    </Popover.Root>
  );
}

function ModelRow({ m, provider, current, disabled, onPick }: { m: ModelInfo; provider: string; current: boolean; disabled: boolean; onPick: () => void }) {
  const facts = [
    m.context ? `${window(m.context)} context` : null,
    m.price_in_per_m !== null && m.price_out_per_m !== null ? (m.price_in_per_m || m.price_out_per_m ? perMillion(m.price_in_per_m, m.price_out_per_m) : "free") : null,
    m.created ? m.created.slice(0, 10) : null,
  ].filter(Boolean);
  return (
    <li data-model={m.id}>
      <button
        type="button"
        aria-pressed={current}
        aria-label={`${m.id} on ${provider}`}
        disabled={disabled || current}
        onClick={onPick}
        className={cn(
          "flex w-full flex-wrap items-center gap-x-2.5 gap-y-0.5 px-3 py-1.5 text-left enabled:cursor-pointer enabled:hover:bg-sidebar disabled:cursor-default",
          current && "bg-paper",
          disabled && !current && "opacity-50",
        )}
      >
        <Mono className="text-[12.5px] font-medium text-ink">{m.id}</Mono>
        {m.name && <span className="text-[12.5px] text-ink2">{m.name}</span>}
        {current && <Tag variant="ink">current</Tag>}
        <span className="ml-auto text-[12px] text-ink3">{facts.join(" · ")}</span>
      </button>
    </li>
  );
}

/** A context window in the unit people say it in: 1M, 200k, 32k. */
function window(tokens: number): string {
  return tokens >= 1_000_000 ? `${+(tokens / 1_000_000).toFixed(1)}M` : `${Math.round(tokens / 1000)}k`;
}

function perMillion(input: number, output: number): string {
  return `$${input} in · $${output} out / M`;
}
