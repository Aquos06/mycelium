"use client";

// One fact on a note's page: its day, what it says, where it came from. Edit turns the row into a day and a text to
// change (a fixed fact becomes "told by you"); Remove asks twice. Memory finds the fact by what it says now, so a
// fact that changed meanwhile is refused, and the refusal shows under the row.

import { Pencil, Trash2 } from "lucide-react";
import { useState, type FormEvent } from "react";
import { useConfirm } from "@/lib/hooks";
import { periodTitle, sourceWord } from "@/lib/memory";
import { useFixFact, useForgetFact } from "@/lib/queries";
import type { Fact, NoteRef } from "@/lib/schemas";
import { Button } from "@/components/ui/Button";
import { ErrorLine } from "@/components/ui/Primitives";
import { LinkedText } from "@/components/screens/Memory/LinkedText";

const FIELD = "rounded-btn border border-line-strong bg-surface px-2.5 text-[13px] outline-none focus:border-ink3";
const ICON = "grid size-7 place-items-center rounded-[7px] text-ink3 hover:bg-sunken hover:text-ink";

export function FactRow({ note, fact, refs }: { note: string; fact: Fact; refs: NoteRef[] }) {
  const [editing, setEditing] = useState(false);
  const [text, setText] = useState(fact.text);
  const [day, setDay] = useState(fact.day);
  const fix = useFixFact();
  const forget = useForgetFact();
  const { armed, confirm } = useConfirm<"remove">();
  const at = { name: note, day: fact.day, text: fact.text };
  const same = text.trim() === fact.text && day === fact.day;

  const open = () => {
    setText(fact.text);
    setDay(fact.day);
    fix.reset();
    setEditing(true);
  };
  const save = (e: FormEvent) => {
    e.preventDefault();
    if (same || !text.trim() || !day) return;
    fix.mutate(
      { at, to: { text: text.trim() === fact.text ? undefined : text.trim(), day: day === fact.day ? undefined : day } },
      { onSuccess: () => setEditing(false) },
    );
  };

  if (editing) {
    return (
      <li className="border-b border-sidebar py-2.5">
        <form onSubmit={save} className="flex flex-col gap-2" aria-label="Edit fact">
          <input type="date" value={day} onChange={(e) => setDay(e.target.value)} aria-label="Day" required className={`${FIELD} h-[30px] w-[150px]`} />
          <textarea
            value={text}
            onChange={(e) => setText(e.target.value)}
            aria-label="What it says"
            rows={2}
            autoFocus
            className={`${FIELD} resize-y py-1.5 leading-normal`}
          />
          {fix.error && <ErrorLine>{fix.error.message}</ErrorLine>}
          <div className="flex items-center gap-2">
            <Button type="submit" size="sm" variant="primary" disabled={same || !text.trim() || !day || fix.isPending}>
              {fix.isPending ? "Saving…" : "Save"}
            </Button>
            <Button type="button" size="sm" variant="ghost" onClick={() => setEditing(false)} disabled={fix.isPending}>
              Cancel
            </Button>
          </div>
          <span className="text-[12px] text-pretty text-ink3">Write [[name]] to link a note. The summary of that day keeps its own words.</span>
        </form>
      </li>
    );
  }

  return (
    <li className="group grid grid-cols-[104px_minmax(0,1fr)_auto] gap-3 border-b border-sidebar py-2 text-[13.5px] max-sm:grid-cols-[minmax(0,1fr)_auto] max-sm:gap-x-2 max-sm:gap-y-0.5">
      <span className="text-[12.5px] whitespace-nowrap text-ink3 max-sm:col-span-2">{periodTitle("day", fact.day)}</span>
      <span className="flex min-w-0 flex-col gap-0.5">
        <span className="text-pretty text-ink1">
          <LinkedText text={fact.text} refs={refs} />
        </span>
        {sourceWord(fact.source) && <span className="text-[12px] text-ink3">{sourceWord(fact.source)}</span>}
        {forget.error && <ErrorLine>{forget.error.message}</ErrorLine>}
      </span>
      <span className="flex items-start gap-0.5 opacity-0 transition-opacity group-focus-within:opacity-100 group-hover:opacity-100 pointer-coarse:opacity-100">
        {armed === "remove" ? (
          <Button size="sm" variant="danger" onClick={() => confirm("remove", () => forget.mutate(at))}>
            Remove?
          </Button>
        ) : (
          <>
            <button type="button" className={ICON} onClick={open} aria-label="Edit fact" title="Edit">
              <Pencil className="size-[13px]" />
            </button>
            <button type="button" className={ICON} onClick={() => confirm("remove", () => {})} disabled={forget.isPending} aria-label="Remove fact" title="Remove">
              <Trash2 className="size-[13px]" />
            </button>
          </>
        )}
      </span>
    </li>
  );
}
