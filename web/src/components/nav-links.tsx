"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

export type NavItem = { href: string; label: string; external?: boolean };

export function NavLinks({ items }: { items: NavItem[] }) {
  const path = usePathname();
  const active = (href: string) => (href === "/" ? path === "/" || (path.startsWith("/research/") && path !== "/research/new") : path === href || path.startsWith(`${href}/`));
  return (
    <nav aria-label="Main" className="flex flex-wrap items-center gap-1 text-sm">
      {items.map((item) =>
        item.external ? (
          <a
            key={item.href}
            href={item.href}
            target="_blank"
            rel="noopener noreferrer"
            className="rounded-md px-2.5 py-1.5 text-zinc-600 hover:bg-zinc-100 dark:text-zinc-400 dark:hover:bg-zinc-800"
          >
            {item.label} <span aria-hidden>↗</span>
          </a>
        ) : (
          <Link
            key={item.href}
            href={item.href}
            aria-current={active(item.href) ? "page" : undefined}
            className={`rounded-md px-2.5 py-1.5 hover:bg-zinc-100 dark:hover:bg-zinc-800 ${
              active(item.href) ? "bg-zinc-100 font-medium dark:bg-zinc-800" : "text-zinc-600 dark:text-zinc-400"
            }`}
          >
            {item.label}
          </Link>
        ),
      )}
    </nav>
  );
}
