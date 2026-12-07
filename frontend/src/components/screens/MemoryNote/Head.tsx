"use client";

// The top of a note's page: its name and kind, its other names, and what it is now. Edit turns the other names and
// the state into fields; the name itself is the file's and does not change here (merge the note into another).

import { useState, type FormEvent } from "react";
import { kindWord } from "@/lib/memory";
import { useEditNote } from "@/lib/queries";
import type { NoteReply } from "@/lib/schemas";
import { Button } from "@/components/ui/Button";
import { Empty, ErrorLine, Label, Tag } from "@/components/ui/Primitives";
import { LinkedText } from "@/components/screens/Memory/LinkedText";

const FIELD = "rounded-btn border border-line-strong bg-surface px-2.5 text-[13px] outline-none focus:border-ink3";

export function Head({ n }: { n: NoteReply }) {
  const others = n.aliases.filter((a) => a !== n.name);
  const [editing, setEditing] = useState(false);
  const [summary, setSummary] = useState(n.summary);
  const [names, setNames] = useState(others.join(", "));
  const edit = useEditNote();

  const open = () => {
    setSummary(n.summary);
    setNames(others.join(", "));
    edit.reset();
    setEditing(true);
  };
  const save = (e: FormEvent) => {
    e.preventDefault();
    const typed = names.split(/[,，、\n]/).map((a) => a.trim().toLowerCase()).filter(Boolean);
    // the note's own name stays among its names when it was there (memory's files list it)
    const aliases = [...new Set([...(n.aliases.includes(n.name) ? [n.name] : []), ...typed])];
    const to = {
      summary: summary.trim() === n.summary ? undefined : summary.trim(),
      aliases: aliases.join("\n") === n.aliases.join("\n") ? undefined : aliases,
    };
    if (to.summary === undefined && to.aliases === undefined) return setEditing(false);
    edit.mutate({ name: n.name, to }, { onSuccess: () => setEditing(false) });
  };

  return (
    <div className="flex flex-col gap-2">
      <div className="flex flex-wrap items-center gap-3">
        <h1 className="m-0 font-mono text-[26px] font-medium tracking-[-0.02em]">{n.name}</h1>
        <Tag>{kindWord(n.type)}</Tag>
        {!editing && (
          <Button size="sm" onClick={open} className="ml-auto">
            Edit
          </Button>
        )}
      </div>
      {editing ? (
        <form onSubmit={save} className="flex max-w-[640px] flex-col gap-3 pt-1" aria-label="Edit note">
          <label className="flex flex-col gap-1">
            <Label>Other names, with commas between</Label>
            <input value={names} onChange={(e) => setNames(e.target.value)} placeholder="none" className={`${FIELD} h-[30px]`} />
          </label>
          <label className="flex flex-col gap-1">
            <Label>What it is now</Label>
            <textarea value={summary} onChange={(e) => setSummary(e.target.value)} rows={4} className={`${FIELD} resize-y py-1.5 text-[14px] leading-normal`} />
          </label>
          {edit.error && <ErrorLine>{edit.error.message}</ErrorLine>}
          <div className="flex items-center gap-2">
            <Button type="submit" size="sm" variant="primary" disabled={edit.isPending}>
              {edit.isPending ? "Saving…" : "Save"}
            </Button>
            <Button type="button" size="sm" variant="ghost" onClick={() => setEditing(false)} disabled={edit.isPending}>
              Cancel
            </Button>
          </div>
        </form>
      ) : (
        <>
          {others.length > 0 && <span className="text-[13px] text-ink3">also {others.join(", ")}</span>}
          {n.summary ? (
            <p className="m-0 max-w-[640px] text-[15px] text-pretty text-ink1">
              <LinkedText text={n.summary} refs={n.links} />
            </p>
          ) : (
            <Empty>No summary yet: only what happened, below.</Empty>
          )}
        </>
      )}
    </div>
  );
}
