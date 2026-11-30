import Link from "next/link";
import Surface from "@/components/product/Surface";
import { getServerSession } from "@/lib/auth/server";

export const dynamic = "force-dynamic";

const ROLES = {
  admin: { label: "Admin", text: "You run and review research, and have your own simulated portfolio." },
  member: { label: "Member", text: "You read approved research and have your own simulated portfolio." },
} as const;

export default async function AccountPage() {
  const session = await getServerSession();
  const role = session?.role ? ROLES[session.role] : null;
  return (
    <div className="ib-fade-up max-w-2xl space-y-5">
      <h1 className="text-3xl font-semibold tracking-tight text-[color:var(--ib-ink)]">My account</h1>
      <Surface className="p-6" testId="account-profile">
        <dl className="grid gap-4 text-sm sm:grid-cols-[8rem_1fr]">
          <dt className="text-[color:var(--ib-ink-3)]">Name</dt>
          <dd className="ib-breakable text-[color:var(--ib-ink)]">{session?.name ?? "—"}</dd>
          <dt className="text-[color:var(--ib-ink-3)]">E-mail</dt>
          <dd className="ib-breakable text-[color:var(--ib-ink)]">{session?.email ?? "—"}</dd>
          <dt className="text-[color:var(--ib-ink-3)]">Role</dt>
          <dd className="text-[color:var(--ib-ink)]" data-testid="account-role">
            {role?.label ?? "—"}
            {role && <p className="mt-1 text-[color:var(--ib-ink-3)]">{role.text}</p>}
          </dd>
        </dl>
      </Surface>
      <Surface className="p-6">
        <h2 className="text-lg font-semibold text-[color:var(--ib-ink)]">Portfolio</h2>
        <p className="mt-1 text-sm text-[color:var(--ib-ink-2)]">
          Simulated purchases and sales, and how they have done since. Only you can see it.
        </p>
        <Link
          href="/account/portfolio"
          className="mt-4 inline-block rounded-md border border-[color:var(--ib-line-strong)] px-3.5 py-2 text-sm text-[color:var(--ib-ink)] hover:bg-[color:var(--ib-surface-raised)]"
        >
          Open my portfolio
        </Link>
      </Surface>
      <p className="text-xs leading-relaxed text-[color:var(--ib-ink-3)]">
        Your name and e-mail come from your sign-in and are not stored with the portfolio.
      </p>
    </div>
  );
}
