"use client";

// ⌘K: go anywhere by typing a few letters of it. The places, each settings tab, every module and core service,
// the recent chats, and the few things you do from anywhere (a new chat, voice, the theme). One list, filtered as
// you type; ↑ ↓ move, ↵ goes, Esc closes. The Shell opens it (the keyboard, or “Go to…” in the rail).

import { Dialog } from "@base-ui/react/dialog";
import { Boxes, CornerDownLeft, MessageCircle, Mic, Monitor, Moon, Plus, Search, Server, SlidersHorizontal, Sun, type LucideIcon } from "lucide-react";
import { useRouter } from "next/navigation";
import { useMemo, useRef, useState, type KeyboardEvent } from "react";
import { threads as threadStore } from "@/lib/chat";
import { CORE } from "@/lib/core";
import { ROUTES, SETTINGS_TABS, TABS } from "@/lib/nav";
import { useModules } from "@/lib/queries";
import { statusOf } from "@/lib/status";
import type { ThemeChoice } from "@/lib/theme";
import { useTheme } from "@/lib/use-theme";
import { cn } from "@/lib/utils";
import { StatusDot } from "./Primitives";
import { useThreads } from "./Sidebar";

interface Command {
  id: string;
  group: "Go to" | "Do" | "Modules" | "Core" | "Chats" | "Settings";
  label: string;
  hint?: string; // said after it, fainter: a version, a shortcut
  words?: string; // more to match on than the label
  icon: React.ReactNode;
  mono?: boolean;
  run: () => void;
}

const SETTINGS_LABEL: Record<(typeof SETTINGS_TABS)[number], string> = {
  models: "Models",
  keys: "API keys",
  connectors: "Connectors",
  builder: "Builder",
  memory: "Memory",
  assistant: "Assistant",
  system: "System",
  web: "This app",
};

const THEMES: { id: ThemeChoice; label: string; icon: LucideIcon }[] = [
  { id: "dark", label: "Dark theme", icon: Moon },
  { id: "light", label: "Light theme", icon: Sun },
  { id: "system", label: "Match the system's theme", icon: Monitor },
];

const icon = (Icon: LucideIcon) => <Icon className="size-[15px]" strokeWidth={1.9} />;

/** Every word typed is somewhere in the command. One whose label starts with it comes first, then one whose label
 *  has it, then one that only says it in its description. */
function matches(commands: Command[], query: string): Command[] {
  const words = query.toLowerCase().split(/\s+/).filter(Boolean);
  if (words.length === 0) return commands;
  const hay = (c: Command) => `${c.label} ${c.words ?? ""} ${c.group}`.toLowerCase();
  const first = words[0];
  return commands
    .filter((c) => words.every((w) => hay(c).includes(w)))
    .map((c, i) => {
      const label = c.label.toLowerCase();
      return { c, i, lead: label.startsWith(first) ? 0 : label.includes(first) ? 1 : 2 };
    })
    .sort((a, b) => a.lead - b.lead || a.i - b.i)
    .map((x) => x.c);
}

export function CommandPalette({ open, onOpenChange }: { open: boolean; onOpenChange: (open: boolean) => void }) {
  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Dialog.Portal>
        <Dialog.Backdrop className="fixed inset-0 z-40 animate-fade bg-night/30 backdrop-blur-[2px]" />
        <Dialog.Popup
          aria-label="Command palette"
          className="fixed top-[14vh] left-1/2 z-50 flex max-h-[min(460px,72vh)] w-[min(600px,calc(100vw-24px))] -translate-x-1/2 animate-pop flex-col overflow-hidden rounded-[16px] bg-raised shadow-raised"
        >
          {/* mounted only while open: the query and the place in the list start over each time */}
          <Palette close={() => onOpenChange(false)} />
        </Dialog.Popup>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

function Palette({ close }: { close: () => void }) {
  const router = useRouter();
  const { modules } = useModules();
  const recent = useThreads();
  const { choice, setChoice } = useTheme();
  const [query, setQuery] = useState("");
  const [at, setAt] = useState(0);
  const list = useRef<HTMLDivElement>(null);

  const commands = useMemo<Command[]>(() => {
    const go = (href: string) => () => router.push(href);
    return [
      ...TABS.filter((t) => t.id !== "settings").map<Command>((t) => ({ id: `go-${t.id}`, group: "Go to", label: t.label, icon: icon(t.icon), run: go(t.href) })),
      { id: "go-settings", group: "Go to", label: "Settings", icon: icon(SlidersHorizontal), run: go(ROUTES.settings()) },
      { id: "do-new", group: "Do", label: "New chat", words: "start conversation thread", icon: icon(Plus), run: () => router.push(ROUTES.chat(threadStore.fresh())) },
      { id: "do-voice", group: "Do", label: "Talk", hint: "⌘J", words: "voice speak mic", icon: icon(Mic), run: go(ROUTES.voice) },
      ...THEMES.filter((t) => t.id !== choice).map<Command>((t) => ({
        id: `do-theme-${t.id}`,
        group: "Do",
        label: t.label,
        words: "appearance mode night day colour color",
        icon: icon(t.icon),
        run: () => setChoice(t.id),
      })),
      ...modules.map<Command>((m) => ({
        id: `mod-${m.name}`,
        group: "Modules",
        label: m.name,
        hint: `v${m.version}`,
        words: m.manifest.purpose,
        mono: true,
        icon: (
          <span className="flex size-[15px] items-center justify-center">
            <StatusDot kind={statusOf(m)} />
          </span>
        ),
        run: go(ROUTES.module(m.name)),
      })),
      ...CORE.map<Command>((c) => ({ id: `core-${c.name}`, group: "Core", label: c.name, hint: "core service", words: c.purpose, mono: true, icon: icon(Server), run: go(ROUTES.module(c.name)) })),
      ...recent.slice(0, 8).map<Command>((t) => ({ id: `chat-${t.id}`, group: "Chats", label: t.title || t.id, icon: icon(MessageCircle), run: go(ROUTES.chat(t.id)) })),
      ...SETTINGS_TABS.map<Command>((s) => ({ id: `set-${s}`, group: "Settings", label: SETTINGS_LABEL[s], words: `settings ${s}`, icon: icon(Boxes), run: go(ROUTES.settings(s)) })),
    ];
  }, [router, modules, recent, choice, setChoice]);

  const shown = useMemo(() => matches(commands, query), [commands, query]);
  const active = Math.min(at, Math.max(0, shown.length - 1));
  const typed = query.trim() !== "";

  const move = (to: number) => {
    if (shown.length === 0) return;
    const next = (to + shown.length) % shown.length;
    setAt(next);
    list.current?.querySelector(`[data-index="${next}"]`)?.scrollIntoView?.({ block: "nearest" });
  };
  const run = (c: Command | undefined) => {
    if (!c) return;
    close();
    c.run();
  };
  const onKey = (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key === "ArrowDown") move(active + 1);
    else if (e.key === "ArrowUp") move(active - 1);
    else if (e.key === "Home") move(0);
    else if (e.key === "End") move(shown.length - 1);
    else if (e.key === "Enter") run(shown[active]);
    else return;
    e.preventDefault();
  };

  return (
    <>
      <div className="flex h-12 shrink-0 items-center gap-2.5 border-b border-line px-4">
        <Search className="size-4 shrink-0 text-ink3" strokeWidth={1.9} aria-hidden="true" />
        <input
          autoFocus
          role="combobox"
          aria-expanded="true"
          aria-controls="command-list"
          aria-activedescendant={shown[active] ? `command-${shown[active].id}` : undefined}
          aria-label="Search for a place, a module, a chat or a command"
          placeholder="Go to, or do…"
          autoComplete="off"
          spellCheck={false}
          value={query}
          onChange={(e) => {
            setQuery(e.target.value);
            setAt(0);
          }}
          onKeyDown={onKey}
          className="h-full min-w-0 flex-1 border-0 bg-transparent text-[15px] text-ink outline-none placeholder:text-ink3"
        />
        <kbd className="rounded-[5px] bg-sunken px-1.5 py-px font-sans text-[11px] text-ink3">esc</kbd>
      </div>
      <div ref={list} id="command-list" role="listbox" aria-label="Commands" className="min-h-0 flex-1 overflow-y-auto p-1.5">
        {shown.length === 0 && <div className="px-3 py-6 text-center text-[13px] text-ink3">Nothing called “{query.trim()}”.</div>}
        {shown.map((c, i) => (
          <div key={c.id}>
            {/* grouped while browsing; a search is one ranked list, each row saying its kind */}
            {!typed && (i === 0 || shown[i - 1].group !== c.group) && (
              <div className="px-2.5 pt-2.5 pb-1 text-[11px] font-medium tracking-[0.04em] text-ink3 uppercase" role="presentation">
                {c.group}
              </div>
            )}
            <div
              id={`command-${c.id}`}
              role="option"
              aria-selected={i === active}
              data-index={i}
              onPointerMove={() => i !== active && setAt(i)}
              onClick={() => run(c)}
              className={cn("flex h-9 cursor-pointer items-center gap-2.5 rounded-row px-2.5 text-[13.5px] text-ink1", i === active && "bg-hover text-ink")}
            >
              <span className={cn("flex shrink-0 text-ink3", i === active && "text-ink2")}>{c.icon}</span>
              <span className={cn("min-w-0 truncate", c.mono && "font-mono text-[13px]")}>{c.label}</span>
              {c.hint && <span className="shrink-0 text-[12px] text-ink3">{c.hint}</span>}
              {typed && <span className="ml-auto shrink-0 text-[11.5px] text-ink3">{c.group}</span>}
              {i === active && <CornerDownLeft className={cn("size-3.5 shrink-0 text-ink3", !typed && "ml-auto")} aria-hidden="true" />}
            </div>
          </div>
        ))}
      </div>
    </>
  );
}
