"use client";

// A connector Main named in its reply (`add_connector`), with the form that connects it. The address is shown in
// full, host first: it is where a token typed here is sent, and Main chose it from what was said in the chat.

import { Plug } from "lucide-react";
import Link from "next/link";
import { ROUTES } from "@/lib/nav";
import type { Connect } from "@/lib/schemas";
import { hostOf } from "@/lib/signin";
import { cn } from "@/lib/utils";
import { ConnectorSignIn } from "@/components/ui/ConnectorSignIn";

const HOW = { token: "It signs in with a token you paste here.", oauth: "You sign in on its own page.", none: "It needs no sign-in." } as const;

export function ConnectCard({ connect, className }: { connect: Connect | undefined; className?: string }) {
  if (!connect) return null;
  return (
    <section aria-label={`Connect ${connect.name}`} data-kind="connect" className={cn("mt-1 flex flex-col gap-3 rounded-card border border-line bg-raised p-4", className)}>
      <div className="flex items-start gap-3">
        <span className="mt-0.5 flex size-7 shrink-0 items-center justify-center rounded-row bg-sunken text-ink2">
          <Plug className="size-3.5" aria-hidden="true" />
        </span>
        <div className="flex min-w-0 flex-col gap-0.5 leading-snug">
          <span className="text-[14px] font-medium">
            Connect <span className="font-mono text-[13px]">{connect.name}</span>
          </span>
          <span className="text-[12.5px] text-ink2">
            {HOW[connect.auth]} It goes to <strong className="font-medium text-ink">{hostOf(connect.url)}</strong> and nowhere else: not into this chat.
          </span>
          <span className="truncate font-mono text-[11.5px] text-ink3" title={connect.url}>
            {connect.url}
          </span>
        </div>
      </div>
      <ConnectorSignIn want={connect} />
      <Link href={ROUTES.settings("connectors")} className="self-start text-[12.5px] text-ink3 underline-offset-2 hover:text-ink hover:underline">
        All connectors, and what each may do
      </Link>
    </section>
  );
}
