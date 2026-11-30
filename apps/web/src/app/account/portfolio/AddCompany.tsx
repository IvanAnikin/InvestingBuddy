"use client";

import { useEffect, useState } from "react";
import TradeAction from "@/components/portfolio/TradeAction";
import { searchCompanies, type CompanyHit } from "@/lib/simulatedApi";

/** Find a company on record and simulate its purchase. */
export default function AddCompany({ onDone }: { onDone: () => Promise<void> }) {
  const [q, setQ] = useState("");
  const [hits, setHits] = useState<CompanyHit[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const term = q.trim();
    let cancelled = false;
    const timer = setTimeout(async () => {
      if (!term) {
        setHits(null);
        setError(null);
        return;
      }
      try {
        const found = await searchCompanies(term);
        if (!cancelled) {
          setHits(found);
          setError(null);
        }
      } catch (e: unknown) {
        if (!cancelled) setError(e instanceof Error ? e.message : "Search failed.");
      }
    }, 250);
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [q]);

  return (
    <div className="relative w-full sm:w-96">
      <label className="block text-xs text-[color:var(--ib-ink-3)]" htmlFor="add-company">
        Simulate a purchase
      </label>
      <input
        id="add-company"
        value={q}
        onChange={(e) => setQ(e.target.value)}
        placeholder="Company or ticker"
        autoComplete="off"
        className="mt-1 w-full rounded-md border border-[color:var(--ib-line-strong)] bg-transparent px-3 py-2 text-sm text-[color:var(--ib-ink)] placeholder:text-[color:var(--ib-ink-3)]"
        data-testid="add-company"
      />
      {error && <p className="mt-1 text-xs text-amber-300" role="alert">{error}</p>}
      {hits && q.trim() && (
        <ul className="absolute right-0 left-0 z-20 mt-1 max-h-80 overflow-y-auto rounded-md border border-[color:var(--ib-line-strong)] bg-[#0b1020] shadow-xl" data-testid="add-company-hits">
          {hits.length === 0 && (
            <li className="px-3 py-2.5 text-sm text-[color:var(--ib-ink-3)]">
              No company on record matches. A company is added when it is researched.
            </li>
          )}
          {hits.map((h) => (
            <li key={h.company_id} className="flex flex-wrap items-center justify-between gap-2 border-b border-[color:var(--ib-line)] px-3 py-2.5 last:border-0">
              <span className="text-sm text-[color:var(--ib-ink)]">
                {h.name}
                <span className="block text-xs text-[color:var(--ib-ink-3)]">{h.ticker} · {h.exchange}</span>
              </span>
              <TradeAction
                kind="purchase"
                target={{ company_id: h.company_id }}
                origin="search"
                onDone={async () => {
                  setQ("");
                  setHits(null);
                  await onDone();
                }}
                className="whitespace-nowrap rounded border border-[color:var(--ib-line-strong)] px-2 py-1 text-xs text-[color:var(--ib-ink)] hover:bg-[color:var(--ib-surface-raised)] disabled:opacity-50"
                testId="add-company-buy"
              />
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
