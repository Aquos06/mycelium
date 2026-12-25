"use client";

// What changes a whole note: merging it into another (two notes that are one thing) and deleting it. Each opens a
// dialog that says what happens before anything does; Cancel has the focus. Neither destroys the file: memory moves
// it to .trash/ in the vault. Hansen's own note and a module's note have neither (memory would refuse).

import { AlertDialog } from "@base-ui/react/alert-dialog";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { ROUTES } from "@/lib/nav";
import { useDeleteNote, useMergeNote, useNotes } from "@/lib/queries";
import type { NoteReply } from "@/lib/schemas";
import { Button } from "@/components/ui/Button";
import { HoldConfirm } from "@/components/ui/HoldConfirm";
import { ErrorLine, Label, Spinner } from "@/components/ui/Primitives";

type Doing = "merge" | "delete" | null;

export function Change({ n }: { n: NoteReply }) {
  const [doing, setDoing] = useState<Doing>(null);
  const [into, setInto] = useState("");
  const router = useRouter();
  const notes = useNotes();
  const merge = useMergeNote();
  const remove = useDeleteNote();
  const busy = merge.isPending || remove.isPending;
  const error = (doing === "merge" ? merge.error : remove.error)?.message;
  if (n.type === "self" || n.type === "module") return null;

  const others = (notes.data?.notes ?? []).filter((x) => x.name !== n.name && x.type !== "module").sort((a, b) => a.name.localeCompare(b.name));
  const close = () => {
    if (busy) return;
    merge.reset();
    remove.reset();
    setDoing(null);
  };
  const run = () => {
    if (doing === "merge" && into) merge.mutate({ name: n.name, into }, { onSuccess: () => router.replace(ROUTES.note(into)) });
    if (doing === "delete") remove.mutate(n.name, { onSuccess: () => router.replace(ROUTES.memory) });
  };

  return (
    <section className="flex flex-col items-start gap-1.5" aria-label="Change">
      <Label className="pb-1">Change</Label>
      <Button size="sm" onClick={() => setDoing("merge")}>
        Merge into another note…
      </Button>
      <Button size="sm" onClick={() => setDoing("delete")}>
        Delete note…
      </Button>
      <AlertDialog.Root open={doing !== null} onOpenChange={(open) => !open && close()}>
        <AlertDialog.Portal>
          <AlertDialog.Backdrop className="fixed inset-0 z-40 animate-fade bg-night/25 backdrop-blur-[2px]" />
          <AlertDialog.Popup className="fixed top-1/2 left-1/2 z-50 flex w-[min(420px,calc(100vw-32px))] -translate-x-1/2 -translate-y-1/2 animate-pop flex-col gap-3 rounded-[18px] bg-raised p-5 shadow-raised">
            <AlertDialog.Title className="m-0 text-[15px] font-medium">
              {doing === "merge" ? "Merge" : "Delete"} <span className="font-mono">{n.name}</span>
              {doing === "merge" ? " into another note" : "?"}
            </AlertDialog.Title>
            <AlertDialog.Description render={<div />} className="flex flex-col gap-2 text-[13px] leading-normal text-ink2">
              {doing === "merge" ? (
                <>
                  <p className="m-0">For two notes that are the same person, place or thing. The other note stays:</p>
                  <ul className="m-0 flex list-disc flex-col gap-1 pl-5">
                    <li>
                      it gets this note&apos;s facts, and <span className="font-mono text-[12.5px]">{n.name}</span> becomes one of its names
                    </li>
                    <li>every link to this note goes to it instead</li>
                  </ul>
                  <select value={into} onChange={(e) => setInto(e.target.value)} aria-label="Merge into" className="mt-1 h-[30px] rounded-btn border border-line-strong bg-surface px-2 text-[13px] text-ink">
                    <option value="">Choose the note that stays</option>
                    {others.map((x) => (
                      <option key={x.name} value={x.name}>
                        {x.name}
                        {x.aliases.filter((a) => a !== x.name).length > 0 ? ` (${x.aliases.filter((a) => a !== x.name).join(", ")})` : ""}
                      </option>
                    ))}
                  </select>
                </>
              ) : (
                <>
                  <p className="m-0">Main stops remembering it: the note, its {n.facts.length === 1 ? "one fact" : `${n.facts.length} facts`} and its names.</p>
                  <p className="m-0">Links to it in other notes stay as words.</p>
                </>
              )}
              <p className="m-0">
                The file is kept in the vault under <span className="font-mono text-[12.5px]">.trash/</span>, where memory does not read.
              </p>
            </AlertDialog.Description>
            {error && <ErrorLine>{error}</ErrorLine>}
            <div className="mt-1 flex justify-end gap-2">
              <Button size="sm" onClick={close} disabled={busy}>
                Cancel
              </Button>
              {doing === "delete" && !busy ? (
                <HoldConfirm tone="danger" label={`Delete ${n.name}`} onConfirm={run}>
                  Hold to delete
                </HoldConfirm>
              ) : (
                <Button size="sm" variant={doing === "delete" ? "danger" : "primary"} onClick={run} disabled={busy || (doing === "merge" && !into)}>
                  {busy && <Spinner className="border-white/40 border-t-white" />}
                  {doing === "merge" ? (busy ? "Merging…" : into ? `Merge into ${into}` : "Merge") : "Deleting…"}
                </Button>
              )}
            </div>
          </AlertDialog.Popup>
        </AlertDialog.Portal>
      </AlertDialog.Root>
    </section>
  );
}
