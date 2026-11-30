"use client";

/** V3.22 — one company in the portfolio: its price, when it was purchased and sold. */

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import LineChart from "@/components/portfolio/LineChart";
import TradeAction from "@/components/portfolio/TradeAction";
import Surface from "@/components/product/Surface";
import {
  dayLabel,
  getHolding,
  price,
  signedPct,
  toneClass,
  undoPurchase,
  undoSale,
  type Holding,
} from "@/lib/simulatedApi";

const button =
  "whitespace-nowrap rounded-md border border-[color:var(--ib-line-strong)] px-3 py-1.5 text-sm text-[color:var(--ib-ink)] hover:bg-[color:var(--ib-surface-raised)] disabled:opacity-50";

const ORIGINS = {
  report: "a research report",
  discovery_candidate: "discovery",
  watchlist: "a watchlist",
  search: "search",
} as const;

export default function HoldingDetail({ tradeId }: { tradeId: string }) {
  const router = useRouter();
  const [holding, setHolding] = useState<Holding | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setHolding(await getHolding(tradeId));
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Could not load this position.");
    }
  }, [tradeId]);

  useEffect(() => {
    let cancelled = false;
    getHolding(tradeId).then(
      (h) => !cancelled && setHolding(h),
      (e: unknown) =>
        !cancelled && setError(e instanceof Error ? e.message : "Could not load this position."),
    );
    return () => {
      cancelled = true;
    };
  }, [tradeId]);

  const back = (
    <Link href="/account/portfolio" className="text-sm text-[color:var(--ib-ink-3)] hover:text-[color:var(--ib-ink-2)]">
      ← My portfolio
    </Link>
  );

  if (!holding) {
    return (
      <div className="space-y-4">
        {back}
        <p className="text-sm text-[color:var(--ib-ink-3)]" role="status" data-testid="holding-status">
          {error ?? "Loading…"}
        </p>
      </div>
    );
  }

  const current = holding.trades.find((t) => t.open) ?? holding.trades.find((t) => t.id === tradeId);
  const marks = holding.trades.flatMap((t) => [
    { d: t.entry_date, kind: "purchase" as const, label: `Purchased at ${price(t.entry_close, t.currency)}` },
    ...(t.exit_date
      ? [{ d: t.exit_date, kind: "sale" as const, label: `Sold at ${price(t.exit_close, t.currency)}, ${signedPct(t.ret)}` }]
      : []),
  ]);

  async function undo(action: () => Promise<void>, removed: string | null) {
    setError(null);
    try {
      await action();
      // Undoing this very purchase leaves nothing to show here.
      if (removed === tradeId) router.push("/account/portfolio");
      else await load();
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "That did not work.");
    }
  }

  return (
    <div className="ib-fade-up space-y-6">
      {back}
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-3xl font-semibold tracking-tight text-[color:var(--ib-ink)]" data-testid="holding-name">
            {holding.name}
          </h1>
          <p className="mt-1 text-sm text-[color:var(--ib-ink-3)]">
            {[`${holding.ticker} · ${holding.exchange}`, holding.sector].filter(Boolean).join(" · ")}
          </p>
        </div>
        {current && (
          <div className="text-right">
            <p className={`text-3xl font-semibold ${toneClass(current.ret)}`} data-testid="holding-return">
              {signedPct(current.ret)}
            </p>
            <p className="text-xs text-[color:var(--ib-ink-3)]">
              {current.open ? `since ${dayLabel(current.entry_date)}` : `sold ${dayLabel(current.exit_date)}`}
              {current.stale && <span className="text-amber-300"> · price from {dayLabel(current.as_of)}</span>}
            </p>
          </div>
        )}
      </header>

      {error && <p className="text-sm text-amber-300" role="alert">{error}</p>}

      <Surface as="section" className="p-5">
        <h2 className="mb-3 text-sm font-semibold text-[color:var(--ib-ink)]">
          Price{holding.currency ? ` (${holding.currency})` : ""}, adjusted for splits and dividends
        </h2>
        <LineChart
          points={holding.points.map((p) => ({ d: p.d, v: p.c }))}
          marks={marks}
          format={(v) => price(v, null)}
          label={`Adjusted end-of-day price of ${holding.name} with simulated purchases and sales`}
          testId="holding-line"
        />
        <p className="mt-3 text-xs text-[color:var(--ib-ink-3)]">
          {holding.last_date
            ? `Last close ${price(holding.last_close, holding.currency)} on ${dayLabel(holding.last_date)}. Source: ${holding.source}, retrieved ${dayLabel(holding.retrieved_at)}.`
            : "No price on record."}
        </p>
      </Surface>

      <Surface as="section" className="p-5">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
          <h2 className="text-sm font-semibold text-[color:var(--ib-ink)]">Simulated trades</h2>
          {current?.open ? (
            <TradeAction
              kind="sale"
              target={{ ticker: current.ticker, exchange: current.exchange }}
              tradeId={current.id}
              onDone={() => void load()}
              className={button}
              testId="holding-sell"
            />
          ) : (
            <TradeAction
              kind="purchase"
              target={current?.company_id ? { company_id: current.company_id } : { ticker: holding.ticker, exchange: holding.exchange }}
              onDone={() => void load()}
              className={button}
              testId="holding-buy"
            />
          )}
        </div>
        <ul className="divide-y divide-[color:var(--ib-line)]">
          {holding.trades.map((t) => (
            <li key={t.id} className="flex flex-wrap items-center gap-x-6 gap-y-2 py-3 text-sm" data-testid="holding-trade">
              <span className="text-[color:var(--ib-ink-2)]">
                Purchased {dayLabel(t.entry_date)} at {price(t.entry_close, t.currency)}
                <span className="block text-xs text-[color:var(--ib-ink-3)]">from {ORIGINS[t.origin]}</span>
              </span>
              <span className="text-[color:var(--ib-ink-2)]">
                {t.exit_date ? `Sold ${dayLabel(t.exit_date)} at ${price(t.exit_close, t.currency)}` : "Open"}
              </span>
              <span className={`ml-auto font-medium tabular-nums ${toneClass(t.ret)}`}>{signedPct(t.ret)}</span>
              {t.can_undo_purchase && (
                <button type="button" className={button} onClick={() => undo(() => undoPurchase(t.id), t.id)}>
                  Undo purchase
                </button>
              )}
              {t.can_undo_sale && (
                <button type="button" className={button} onClick={() => undo(() => undoSale(t.id), null)}>
                  Undo sale
                </button>
              )}
            </li>
          ))}
        </ul>
      </Surface>

      {holding.report && (
        <p className="text-sm text-[color:var(--ib-ink-2)]">
          Research:{" "}
          <Link href={`/research/reports/${holding.report.id}`} className="text-[color:var(--ib-accent)] underline underline-offset-4" data-testid="holding-report">
            {holding.report.title}
          </Link>
        </p>
      )}
      <p className="text-xs leading-relaxed text-[color:var(--ib-ink-3)]">{holding.disclaimer}</p>
    </div>
  );
}
