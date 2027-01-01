"use client";

// The kept views you put on Home, in the order you put them. Each is drawn as the Views page draws it: from what
// its module answers now. Arrange: drag a card to move it, drag one in from the tray of the others, drag one back
// to the tray to take it off. Every drag has a button that does the same, for keys and touch. Home says when (its
// Arrange Home, and the button here, are one switch).
// Which ones and in what order is part of how Home is arranged, which Main keeps: Home hands it in (`on`, `onChange`).

import { ArrowLeft, ArrowRight, GripVertical, Plus, X } from "lucide-react";
import { useState, type DragEvent } from "react";
import { Blocks } from "@/components/ui/blocks";
import { Button } from "@/components/ui/Button";
import { Empty, ErrorLine, Label } from "@/components/ui/Primitives";
import { keptError, useKeptViews } from "@/lib/queries";
import type { KeptView } from "@/lib/schemas";
import { cn } from "@/lib/utils";

const keyOf = (v: KeptView) => `${v.module}.${v.id}`;
export const ICON_BUTTON = "flex size-6 items-center justify-center rounded-md text-ink3 hover:bg-hover hover:text-ink disabled:opacity-30";

/** `key` put before `before` (at the end when null), wherever it was. */
export function place(order: string[], key: string, before: string | null): string[] {
  if (key === before) return order;
  const rest = order.filter((k) => k !== key);
  const at = before === null ? -1 : rest.indexOf(before);
  return at < 0 ? [...rest, key] : [...rest.slice(0, at), key, ...rest.slice(at)];
}

/** `key` dropped on `on`: it takes that place, and the ones between shift toward where it came from. */
export function dropOn(order: string[], key: string, on: string): string[] {
  const from = order.indexOf(key);
  const to = order.indexOf(on);
  return place(order, key, from >= 0 && from < to ? (order[to + 1] ?? null) : on);
}

/** What a drag of ours carries: not text/plain, which a text field (the composer) would take as words dropped in it. */
export const DRAG_TYPE = "application/x-mycelium-home";

export function Pinned({ arranging, onArrange, on: stored, onChange: setStored }: { arranging: boolean; onArrange: () => void; on: string[]; onChange: (views: string[]) => void }) {
  const q = useKeptViews();
  const [dragging, setDragging] = useState<string | null>(null);

  const views = q.data?.views ?? [];
  // nothing kept (or Main did not answer): Home is as it was, and Arrange says where they come from
  if (views.length === 0 && q.isError && stored.length > 0)
    return (
      // views were put here and cannot be read: say so, as the Views page does, and leave what is stored alone
      <section className="flex flex-col gap-3" aria-label="Your views">
        <Label lg>Your views</Label>
        <ErrorLine>{keptError(q.error)}</ErrorLine>
      </section>
    );
  if (views.length === 0) return arranging ? <Empty>No kept views yet. Ask for one in chat and choose Save it.</Empty> : null;
  const by = new Map(views.map((v) => [keyOf(v), v]));
  // a view deleted since it was put here is skipped, and dropped from what is kept at the next change
  const order = stored.filter((k) => by.has(k));
  const rest = views.filter((v) => !order.includes(keyOf(v)));

  const start = (k: string) => (e: DragEvent) => {
    // text selected inside a card and dragged out is not the card being moved
    if (!arranging || e.target !== e.currentTarget) return;
    e.dataTransfer?.setData(DRAG_TYPE, k); // Firefox starts no drag without data
    setDragging(k);
  };
  const over = (e: DragEvent) => {
    if (arranging && dragging) e.preventDefault(); // only our own drags may drop
  };
  const drop = (to: (k: string) => string[]) => (e: DragEvent) => {
    if (!arranging || !dragging) return;
    e.preventDefault();
    e.stopPropagation(); // a drop on a card is not also a drop on the grid behind it
    setStored(to(dragging));
    setDragging(null);
  };

  return (
    <section className="flex flex-col gap-3" aria-label="Your views">
      <div className="flex items-center gap-2">
        <Label lg>Your views</Label>
        <Button size="sm" className="ml-auto" aria-pressed={arranging} onClick={onArrange}>
          {arranging ? "Done" : "Arrange"}
        </Button>
      </div>
      {order.length === 0 && !arranging && <Empty>None on Home yet. Choose Arrange to put a kept view here.</Empty>}
      <ul
        aria-label="Views on Home"
        className={cn("m-0 grid list-none grid-cols-1 items-start gap-3 p-0 md:grid-cols-2", arranging && "min-h-16 rounded-card border border-dashed border-line-strong p-3")}
        onDragOver={over}
        onDrop={drop((k) => place(order, k, null))}
      >
        {order.map((k, i) => {
          const v = by.get(k)!;
          return (
            <li
              key={k}
              draggable={arranging}
              onDragStart={start(k)}
              onDragEnd={() => setDragging(null)}
              onDragOver={over}
              onDrop={drop((d) => dropOn(order, d, k))}
              className={cn("flex min-w-0 flex-col gap-1.5", arranging && "cursor-grab", dragging === k && "opacity-50")}
            >
              {arranging && (
                <div className="flex items-center gap-1 text-[12.5px] text-ink2">
                  <GripVertical className="size-3.5 text-ink4" aria-hidden="true" />
                  <span className="min-w-0 flex-1 truncate">{v.name}</span>
                  <button type="button" className={ICON_BUTTON} aria-label={`Move ${v.name} earlier`} disabled={i === 0} onClick={() => setStored(place(order, k, order[i - 1]))}>
                    <ArrowLeft className="size-3.5" />
                  </button>
                  <button type="button" className={ICON_BUTTON} aria-label={`Move ${v.name} later`} disabled={i === order.length - 1} onClick={() => setStored(place(order, k, order[i + 2] ?? null))}>
                    <ArrowRight className="size-3.5" />
                  </button>
                  <button type="button" className={ICON_BUTTON} aria-label={`Take ${v.name} off Home`} onClick={() => setStored(order.filter((o) => o !== k))}>
                    <X className="size-3.5" />
                  </button>
                </div>
              )}
              {/* while arranging the card is only moved: a written page is a frame, and a frame swallows the drag over it */}
              <div className={cn("min-w-0", arranging && "pointer-events-none")}>
                {v.block ? <Blocks blocks={[v.block]} /> : <ErrorLine>{v.error ?? `${v.name} cannot be shown right now.`}</ErrorLine>}
              </div>
            </li>
          );
        })}
      </ul>
      {arranging && (
        <div
          role="group"
          aria-label="Kept views not on Home"
          className="flex min-h-11 flex-wrap items-center gap-1.5 rounded-card bg-sunken px-3 py-2"
          onDragOver={over}
          onDrop={drop((k) => order.filter((o) => o !== k))}
        >
          {rest.length === 0 && <Empty className="py-0">Every kept view is on Home. Drop one here to take it off.</Empty>}
          {rest.map((v) => (
            // not a <button>: Firefox starts no drag from one
            <div
              key={keyOf(v)}
              role="button"
              tabIndex={0}
              draggable
              onKeyDown={(e) => {
                if (e.key !== "Enter" && e.key !== " ") return;
                e.preventDefault();
                setStored(place(order, keyOf(v), null));
              }}
              onDragStart={start(keyOf(v))}
              onDragEnd={() => setDragging(null)}
              onClick={() => setStored(place(order, keyOf(v), null))}
              title="Drag it onto Home, or click"
              className={cn(
                "flex h-[30px] cursor-grab items-center gap-1 rounded-full border border-line-strong bg-surface pr-3 pl-2 text-[13px] text-ink2 hover:text-ink",
                dragging === keyOf(v) && "opacity-50",
              )}
            >
              <Plus className="size-3.5" aria-hidden="true" />
              {v.name}
            </div>
          ))}
        </div>
      )}
    </section>
  );
}
