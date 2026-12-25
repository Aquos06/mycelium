"use client";

// Between your message and the first piece of the reply: Main is recalling and planning.

import { Shine } from "@/components/ui/Shine";
import { StatusOrb } from "@/components/ui/StatusOrb";

export function Planning() {
  return (
    <div className="flex items-center gap-2.5 text-[13px] text-ink3 md:ml-[38px]" role="status">
      <StatusOrb state="searching" /> <Shine>Planning…</Shine>
    </div>
  );
}
