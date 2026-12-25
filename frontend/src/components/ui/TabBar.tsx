"use client";

// Below md: the six places, as a bar at the bottom of the phone.

import Link from "next/link";
import { usePathname } from "next/navigation";
import { ROUTES, TABS, tabForPath, threadOf } from "@/lib/nav";
import { cn } from "@/lib/utils";

export function TabBar() {
  const pathname = usePathname();
  const tab = tabForPath(pathname);
  return (
    <nav
      aria-label="Main"
      className="flex shrink-0 items-center justify-around glass border-t border-line px-2 pt-1.5 pb-[calc(6px+env(safe-area-inset-bottom))] md:hidden"
    >
      {TABS.map((t) => {
        const Icon = t.icon;
        const on = tab === t.id;
        const href = t.id === "chat" ? ROUTES.chat(threadOf(pathname)) : t.href;
        return (
          <Link
            key={t.id}
            href={href}
            aria-current={on ? "page" : undefined}
            className={cn("flex h-11 flex-col items-center justify-center gap-0.5 rounded-row px-1.5 text-[11px] text-ink3 no-underline active:scale-95", on && "font-medium text-ink")}
          >
            <Icon className="size-[18px]" strokeWidth={on ? 2 : 1.7} />
            {t.label}
          </Link>
        );
      })}
    </nav>
  );
}
