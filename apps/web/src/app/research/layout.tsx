import type { ReactNode } from "react";
import ProductFooter from "@/components/product/ProductFooter";
import ProductNav from "@/components/product/ProductNav";
import PreviewDataNotice from "@/components/research/PreviewDataNotice";
import SkipLink from "@/components/product/SkipLink";
import { getServerSession } from "@/lib/auth/server";

export const metadata = {
  title: "Research — InvestingBuddy",
};

// The Proxy (src/proxy.ts) guarantees an authenticated, allowlisted admin
// (or, on the reading pages only, a member) has reached any /research route. The session
// is read here only to render identity-dependent navigation.
export const dynamic = "force-dynamic";

const NAV = [
  { href: "/research", label: "Research" },
  { href: "/research/company", label: "Analyze" },
  { href: "/research/discover", label: "Discovery" },
  { href: "/research/reports", label: "Reports" },
];

/** A member reads approved research; starting and steering it stays with the admins. */
const MEMBER_NAV = [
  { href: "/research", label: "Research" },
  { href: "/research/reports", label: "Reports" },
];

/**
 * The research workspace shell.
 *
 * Deliberately lighter than the admin chrome: no fixed compliance strip, no
 * repeated banner. The equivalent meaning is carried by the compact research
 * status treatment on each surface and stated in full in the footer, once.
 * The admin chrome is unchanged and still says everything it said before.
 */
export default async function ResearchLayout({
  children,
}: {
  children: ReactNode;
}) {
  const session = await getServerSession();
  const member = session?.role === "member";

  return (
    <div data-ib-surface="product" data-ib-viewer={session?.role ?? undefined} className="flex min-h-screen flex-col">
      <SkipLink />
      <PreviewDataNotice />
      <ProductNav
        items={member ? MEMBER_NAV : NAV}
        admin={Boolean(session?.allowed)}
        signedIn={Boolean(session)}
        member={member}
      />
      <main id="main" className="mx-auto w-full max-w-6xl flex-1 px-5 py-10 sm:px-8">
        {children}
      </main>
      <ProductFooter admin={Boolean(session?.allowed)} member={member} />
    </div>
  );
}
