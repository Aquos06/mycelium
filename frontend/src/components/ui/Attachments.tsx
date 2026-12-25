"use client";

// A file attached to a message, as it is shown: a picture as itself, anything else as a chip with its name and
// size. In the composer a file is shown from the browser's own copy while it uploads; in the thread, from the
// gateway by its id (the token goes with the fetch, which an <img src> could not send).

import { FileText, X } from "lucide-react";
import { useUploadUrl } from "@/lib/queries";
import type { Attachment } from "@/lib/schemas";
import { cn } from "@/lib/utils";

export function fileSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

/** An office file's kind in a word, from its media type (…spreadsheetml.sheet, …wordprocessingml.document). */
export function officeName(mediaType: string): string {
  return mediaType.includes("spreadsheet") ? "Excel" : mediaType.includes("presentation") ? "PowerPoint" : "Word";
}

/** One file, not yet or already kept. `src` is a picture's address when there is one to show. */
export function FileChip({
  name,
  note,
  src,
  failed = false,
  busy = false,
  href,
  onRemove,
}: {
  name: string;
  note: string;
  src?: string | null;
  failed?: boolean;
  busy?: boolean;
  href?: string | null;
  onRemove?: () => void;
}) {
  const body = (
    <>
      {src ? (
        // eslint-disable-next-line @next/next/no-img-element -- an object URL: nothing for next/image to optimise
        <img src={src} alt={name} className="size-9 shrink-0 rounded-[6px] object-cover" />
      ) : (
        <span className="flex size-9 shrink-0 items-center justify-center rounded-[6px] bg-surface text-ink3">
          <FileText className="size-4" />
        </span>
      )}
      <span className="flex min-w-0 flex-col">
        <span className="truncate text-[13px] text-ink">{name}</span>
        <span className={cn("truncate text-[11.5px] text-ink3", failed && "text-red-text")} role={failed ? "alert" : undefined}>
          {note}
        </span>
      </span>
    </>
  );
  const box = cn(
    "flex h-[52px] max-w-[240px] min-w-0 items-center gap-2.5 rounded-[10px] border border-line bg-sunken py-2 pr-3 pl-2 text-left",
    busy && "opacity-60",
    failed && "border-red-text",
  );
  return (
    <span className="relative inline-flex min-w-0" data-file={name}>
      {href ? (
        <a href={href} target="_blank" rel="noreferrer" download={src ? undefined : name} className={cn(box, "hover:bg-hover")}>
          {body}
        </a>
      ) : (
        <span className={box}>{body}</span>
      )}
      {onRemove && (
        <button
          type="button"
          onClick={onRemove}
          aria-label={`Remove ${name}`}
          title="Remove"
          className="absolute -top-1.5 -right-1.5 flex size-[18px] items-center justify-center rounded-full bg-ink text-on-ink hover:bg-ink1"
        >
          <X className="size-3" strokeWidth={2.5} />
        </button>
      )}
    </span>
  );
}

/** A file of a message in the thread: a picture large enough to read, anything else as a chip that opens it. */
export function SentFile({ file }: { file: Attachment }) {
  const { url, failed } = useUploadUrl(file.id);
  if (file.kind === "image" && url)
    return (
      <a href={url} target="_blank" rel="noreferrer" data-file={file.name} className="block">
        {/* eslint-disable-next-line @next/next/no-img-element -- an object URL: nothing for next/image to optimise */}
        <img src={url} alt={file.name} className="max-h-[260px] max-w-full rounded-[14px] border border-line object-contain" />
      </a>
    );
  const what = file.kind === "pdf" ? "PDF" : file.kind === "office" ? officeName(file.media_type) : null;
  const note = failed ? "not kept any more" : what ? `${what} · ${fileSize(file.size)}` : fileSize(file.size);
  return <FileChip name={file.name} note={note} href={url} failed={failed} />;
}
