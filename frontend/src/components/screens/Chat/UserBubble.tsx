"use client";

// What you said, on the right, under the files you sent with it. Grey while the bus has not echoed it back yet.

import type { Attachment } from "@/lib/schemas";
import { cn } from "@/lib/utils";
import { SentFile } from "@/components/ui/Attachments";

export function UserBubble({ text, pending = false, attachments = [] }: { text: string; pending?: boolean; attachments?: Attachment[] }) {
  return (
    <div className="flex animate-rise flex-col items-end gap-1.5" data-kind="user">
      {attachments.length > 0 && (
        <div className={cn("flex max-w-[75%] flex-wrap justify-end gap-1.5", pending && "opacity-70")}>
          {attachments.map((a) => (
            <SentFile key={a.id} file={a} />
          ))}
        </div>
      )}
      {text && (
        <div
          className={cn(
            "max-w-[75%] rounded-[18px] bg-sunken px-[15px] py-[9px] text-[15px] wrap-break-word whitespace-pre-wrap text-pretty",
            pending && "text-ink2",
          )}
        >
          {text}
        </div>
      )}
    </div>
  );
}
