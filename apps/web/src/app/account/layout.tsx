import type { ReactNode } from "react";
import ProductFooter from "@/components/product/ProductFooter";
import ProductNav from "@/components/product/ProductNav";
import SkipLink from "@/components/product/SkipLink";
import { getServerSession } from "@/lib/auth/server";
import AccountTabs from "./AccountTabs";

export const metadata = { title: "My account — InvestingBuddy" };

// src/proxy.ts guarantees a signed-in admin or member has reached /account.
export const dynamic = "force-dynamic";

const READING = [
  { href: "/research", label: "Research" },
  { href: "/research/reports", label: "Reports" },
];
const FULL = [
  { href: "/research", label: "Research" },
  { href: "/research/company", label: "Analyze" },
  { href: "/research/discover", label: "Discovery" },
  { href: "/research/reports", label: "Reports" },
];

export default async function AccountLayout({ children }: { children: ReactNode }) {
  const session = await getServerSession();
  const member = session?.role === "member";
  return (
    <div data-ib-surface="product" data-ib-viewer={session?.role ?? undefined} className="flex min-h-screen flex-col">
      <SkipLink />
      <ProductNav
        items={member ? READING : FULL}
        admin={Boolean(session?.allowed)}
        member={member}
        signedIn={Boolean(session)}
      />
      <main id="main" className="mx-auto w-full max-w-6xl flex-1 px-5 py-10 sm:px-8">
        <AccountTabs />
        {children}
      </main>
      <ProductFooter admin={Boolean(session?.allowed)} member={member} />
    </div>
  );
}
