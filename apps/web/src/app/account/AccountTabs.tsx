"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

const TABS = [
  { href: "/account", label: "Profile" },
  { href: "/account/portfolio", label: "Portfolio" },
];

export default function AccountTabs() {
  const pathname = usePathname();
  return (
    <nav aria-label="My account" className="mb-8 flex gap-1 border-b border-[color:var(--ib-line)]">
      {TABS.map((t) => {
        const active = t.href === "/account" ? pathname === t.href : pathname.startsWith(t.href);
        return (
          <Link
            key={t.href}
            href={t.href}
            aria-current={active ? "page" : undefined}
            className={`-mb-px border-b-2 px-3 py-2 text-sm ${
              active
                ? "border-[color:var(--ib-accent)] text-[color:var(--ib-ink)]"
                : "border-transparent text-[color:var(--ib-ink-3)] hover:text-[color:var(--ib-ink-2)]"
            }`}
          >
            {t.label}
          </Link>
        );
      })}
    </nav>
  );
}
