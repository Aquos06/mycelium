"use client";

// The one place you type: Enter sends, Shift+Enter breaks the line, the box grows with the text.
//
// With `attach`, files go with the message: picked with the paperclip, pasted (a screenshot), or dropped on the
// box. Each is uploaded as soon as it is chosen and shown above the text while it is; the message then names the
// files the gateway kept; a picture too large for a model is made smaller first (lib/images), and a file taken off
// the row is forgotten by the gateway. What can be attached is the gateway's to say (a picture, a PDF, an Excel, Word or
// PowerPoint file, a text file): a file
// it refuses stays in the row with its reason until you remove it.

import { ArrowUp, Mic, Paperclip } from "lucide-react";
import { useEffect, useRef, useState, type ClipboardEvent, type DragEvent, type KeyboardEvent } from "react";
import { FileChip, fileSize } from "./Attachments";
import { Button, ButtonLink } from "./Button";
import { Kbd } from "./Primitives";
import { fitPicture } from "@/lib/images";
import { ROUTES } from "@/lib/nav";
import { useForgetUpload, useUpload } from "@/lib/queries";
import type { Attachment } from "@/lib/schemas";
import { cn } from "@/lib/utils";

export const MAX_FILES = 4; // per message, as the gateway allows (mycelium_sdk/uploads.py: PER_MESSAGE)

interface Props {
  placeholder: string;
  onSend: (text: string, attachments: Attachment[]) => Promise<void> | void;
  initial?: string;
  autoFocus?: boolean;
  talkLabel?: boolean; // the home variant: a labelled Talk button
  attach?: boolean; // files can go with the message
  className?: string;
}

interface Picked {
  key: number;
  file: File;
  preview: string | null; // a picture's object URL, from the browser's own copy
  kept: Attachment | null; // what the gateway answered, once uploaded
  error: string | null;
}

export function Composer({ placeholder, onSend, initial = "", autoFocus = false, talkLabel = false, attach = false, className }: Props) {
  const [text, setText] = useState(initial);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [files, setFiles] = useState<Picked[]>([]);
  const [over, setOver] = useState(false);
  const ref = useRef<HTMLTextAreaElement>(null);
  const picker = useRef<HTMLInputElement>(null);
  const keys = useRef(0);
  const upload = useUpload();
  const forget = useForgetUpload();

  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(200, el.scrollHeight)}px`;
  }, [text]);

  // the previews are the browser's to free: when a file leaves the row, and when the composer does
  const shown = useRef<Picked[]>([]);
  useEffect(() => {
    shown.current = files;
  }, [files]);
  useEffect(() => () => shown.current.forEach((f) => f.preview && URL.revokeObjectURL(f.preview)), []);

  const add = (chosen: File[]) => {
    if (!attach || !chosen.length) return;
    const room = MAX_FILES - files.length;
    if (chosen.length > room) setError(`${MAX_FILES} files a message at most`);
    else setError(null);
    const picked = chosen.slice(0, Math.max(0, room)).map((file) => ({
      key: ++keys.current,
      file,
      preview: file.type.startsWith("image/") ? URL.createObjectURL(file) : null,
      kept: null,
      error: null,
    }));
    if (!picked.length) return;
    setFiles((f) => [...f, ...picked]);
    for (const p of picked) {
      fitPicture(p.file)
        .then((file) => upload.mutateAsync(file))
        .then((kept) => {
          if (shown.current.some((x) => x.key === p.key)) setFiles((f) => f.map((x) => (x.key === p.key ? { ...x, kept } : x)));
          else forget.mutate(kept.id); // taken off the row while it was uploading
        })
        .catch((e: unknown) =>
          setFiles((f) => f.map((x) => (x.key === p.key ? { ...x, error: e instanceof Error ? e.message : String(e) } : x))),
        );
    }
  };

  const remove = (key: number) => {
    const gone = files.find((x) => x.key === key);
    if (gone?.preview) URL.revokeObjectURL(gone.preview);
    if (gone?.kept) forget.mutate(gone.kept.id); // never sent: the gateway need not keep it
    shown.current = shown.current.filter((x) => x.key !== key); // at once: an upload that ends now sees it gone
    setFiles((f) => f.filter((x) => x.key !== key));
    setError(null);
  };

  const uploading = files.some((f) => !f.kept && !f.error);
  const refused = files.some((f) => f.error);
  const ready = (text.trim().length > 0 || files.length > 0) && !busy && !uploading && !refused;

  const send = async () => {
    const t = text.trim();
    if (!ready) return;
    setBusy(true);
    setError(null);
    const going = files; // what this message carries: a file added while it is on its way is the next one's
    try {
      await onSend(
        t,
        going.flatMap((f) => (f.kept ? [f.kept] : [])),
      );
      setText((now) => (now.trim() === t ? "" : now));
      going.forEach((f) => f.preview && URL.revokeObjectURL(f.preview));
      const sent = new Set(going.map((f) => f.key));
      setFiles((f) => f.filter((x) => !sent.has(x.key)));
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
      ref.current?.focus();
    }
  };

  const onKey = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      void send();
    }
  };

  // A pasted screenshot or a copied file is attached; pasted text stays text. Cells copied in Excel, or a
  // paragraph in Word, come with a picture of themselves beside the text: that is text, and is pasted as it.
  const onPaste = (e: ClipboardEvent<HTMLTextAreaElement>) => {
    const pasted = Array.from(e.clipboardData.files);
    if (!attach || !pasted.length || e.clipboardData.getData("text/plain")) return;
    e.preventDefault();
    add(pasted);
  };

  const dragging = (e: DragEvent) => attach && Array.from(e.dataTransfer.types).includes("Files");
  const onDrop = (e: DragEvent<HTMLDivElement>) => {
    if (!dragging(e)) return;
    e.preventDefault();
    setOver(false);
    add(Array.from(e.dataTransfer.files));
  };

  const hint = uploading ? "Attaching…" : refused ? "Remove the file that could not be attached" : null;
  return (
    <div
      className={cn(
        "flex flex-col gap-2 rounded-composer bg-raised py-2.5 pr-3 pl-[18px] text-left shadow-raised transition-shadow duration-200 focus-within:shadow-focus",
        over && "border-ink bg-sunken",
        className,
      )}
      onDragOver={(e) => {
        if (!dragging(e)) return;
        e.preventDefault();
        setOver(true);
      }}
      onDragLeave={() => setOver(false)}
      onDrop={onDrop}
    >
      {files.length > 0 && (
        <div className="flex flex-wrap gap-2 pt-1.5 pr-1.5" aria-label="Attached files">
          {files.map((f) => (
            <FileChip
              key={f.key}
              name={f.file.name || "file"}
              note={f.error ?? (f.kept ? fileSize(f.file.size) : "Attaching…")}
              src={f.preview}
              failed={f.error !== null}
              busy={!f.kept && !f.error}
              onRemove={() => remove(f.key)}
            />
          ))}
        </div>
      )}
      <textarea
        ref={ref}
        rows={1}
        value={text}
        placeholder={placeholder}
        autoFocus={autoFocus}
        onChange={(e) => setText(e.target.value)}
        onKeyDown={onKey}
        onPaste={onPaste}
        aria-label="Message"
        className="max-h-[200px] min-h-6 w-full resize-none border-none bg-transparent p-0 text-[15px] leading-normal text-ink outline-none placeholder:text-ink3"
      />
      <div className="flex items-center gap-1">
        {attach && (
          <>
            <input
              ref={picker}
              type="file"
              multiple
              hidden
              aria-label="Choose files"
              accept="image/png,image/jpeg,image/gif,image/webp,application/pdf,.xlsx,.docx,.pptx,text/*,.md,.csv,.json,.log,.yaml,.yml,.xml"
              onChange={(e) => {
                add(Array.from(e.target.files ?? []));
                e.target.value = ""; // the same file can be picked again after it was removed
              }}
            />
            <button
              type="button"
              onClick={() => picker.current?.click()}
              disabled={files.length >= MAX_FILES}
              title="Attach a picture or a file"
              aria-label="Attach a file"
              className="-ml-2 flex size-[30px] items-center justify-center rounded-full text-ink3 hover:bg-sunken hover:text-ink disabled:opacity-40 disabled:hover:bg-transparent"
            >
              <Paperclip className="size-4" />
            </button>
          </>
        )}
        <span className={cn("flex h-[30px] items-center gap-1.5 px-2.5 text-[12.5px] text-ink3", attach && "pl-1")}>
          {error ? (
            <span role="alert" className="text-red-text">
              {error}
            </span>
          ) : hint ? (
            <span>{hint}</span>
          ) : (
            <>
              <Kbd>↵</Kbd> send · <Kbd>⇧↵</Kbd> newline
            </>
          )}
        </span>
        <div className="ml-auto flex items-center gap-1.5">
          {talkLabel ? (
            <ButtonLink variant="moss" href={ROUTES.voice} title="Talk (⌘J)">
              <Mic className="size-[15px]" /> Talk
            </ButtonLink>
          ) : (
            <ButtonLink variant="round-moss" size="none" href={ROUTES.voice} title="Voice (⌘J)" aria-label="Voice">
              <Mic className="size-[15px]" />
            </ButtonLink>
          )}
          <Button variant="round" size="none" data-ready={ready} onClick={() => void send()} disabled={!ready} title="Send" aria-label="Send">
            <ArrowUp className="size-4" strokeWidth={2.25} />
          </Button>
        </div>
      </div>
    </div>
  );
}
