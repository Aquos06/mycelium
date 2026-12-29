"use client";

// What Main is doing for your message, as it does it: a line per tool call (Main's stream.step), the one running
// under an orb, the ones done ticked, one that failed marked. They stay while it thinks and writes, and go when
// the reply lands: what was done is then in the trace row above it.
//
// Only the line that is running is announced: the list is outside the live region, or every new step would read
// the earlier ones again.

import { Check, X } from "lucide-react";
import { Shine } from "@/components/ui/Shine";
import { StatusOrb } from "@/components/ui/StatusOrb";
import type { LiveStep } from "@/lib/schemas";

export function Steps({ steps }: { steps: LiveStep[] }) {
  if (!steps.length) return null;
  return (
    <ol className="flex flex-col gap-1.5 text-[13px] text-ink3 md:ml-[38px]" aria-label="What Main is doing" aria-live="off" data-kind="steps">
      {steps.map((s) => (
        <li key={s.seq} className="flex items-center gap-2.5" data-state={s.state}>
          {s.state === "running" ? (
            <>
              <StatusOrb state="using" />
              <span role="status">
                <Shine>{s.text}…</Shine>
              </span>
            </>
          ) : (
            <>
              <span className="flex size-[18px] shrink-0 items-center justify-center" aria-hidden="true">
                {s.state === "failed" ? <X className="size-3.5 text-amber" strokeWidth={2} /> : <Check className="size-3.5 text-moss" strokeWidth={2} />}
              </span>
              <span>
                {s.text}
                {s.state === "failed" && <span className="text-ink4"> · did not work</span>}
              </span>
            </>
          )}
        </li>
      ))}
    </ol>
  );
}
