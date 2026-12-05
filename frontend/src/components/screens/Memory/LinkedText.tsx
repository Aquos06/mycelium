"use client";

// Memory's text with its [[links]]: a link to the note where one exists (`refs` says which do), the link's words
// alone where it does not, and always the words alone inside something that is a link itself (`plain`).

import Link from "next/link";
import { pieces } from "@/lib/memory";
import { ROUTES } from "@/lib/nav";
import type { NoteRef } from "@/lib/schemas";

export function LinkedText({ text, refs = [], plain = false }: { text: string; refs?: NoteRef[]; plain?: boolean }) {
  const known = new Set(refs.filter((r) => r.path).map((r) => r.name));
  return (
    <>
      {pieces(text).map((p, i) =>
        "text" in p ? (
          <span key={i}>{p.text}</span>
        ) : !plain && known.has(p.name) ? (
          <Link key={i} href={ROUTES.note(p.name)} className="text-ink underline decoration-line-strong underline-offset-2 hover:decoration-ink">
            {p.label}
          </Link>
        ) : (
          <span key={i} className={plain ? undefined : "text-ink2"} title={plain ? undefined : `no note named ${p.name} yet`}>
            {p.label}
          </span>
        ),
      )}
    </>
  );
}
