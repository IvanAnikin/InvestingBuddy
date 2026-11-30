"use client";

/**
 * V3.22 — "Simulate purchase" beside the list buttons on a report, a discovery candidate
 * or a watchlist entry. Adds the company to the viewer's own simulated portfolio; it
 * never places an order and nothing under research reads it.
 */

import Link from "next/link";
import { useEffect, useState } from "react";
import { getHeld, signedPct, type TradeOrigin } from "@/lib/simulatedApi";
import TradeAction from "./TradeAction";

export default function SimulatePurchaseButton({
  companyId,
  ticker,
  exchange,
  origin,
  originReportId,
  compact = false,
  testId = "simulate-purchase",
}: {
  companyId?: string | null;
  ticker?: string | null;
  exchange?: string | null;
  origin: TradeOrigin;
  originReportId?: string | null;
  compact?: boolean;
  testId?: string;
}) {
  const [available, setAvailable] = useState(false);
  const [held, setHeld] = useState<{ id: string; ret: number | null } | null>(null);

  useEffect(() => {
    let cancelled = false;
    getHeld().then((list) => {
      if (cancelled) return;
      setAvailable(list !== null);
      const mine = list?.find(
        (h) =>
          (companyId && h.company_id === companyId) ||
          (ticker &&
            exchange &&
            h.ticker === ticker.toUpperCase() &&
            h.exchange === exchange.toUpperCase()),
      );
      setHeld(mine ? { id: mine.trade_id, ret: mine.ret } : null);
    });
    return () => {
      cancelled = true;
    };
  }, [companyId, ticker, exchange]);

  if (!available || (!companyId && !(ticker && exchange))) return null;

  if (held) {
    return (
      <Link
        href={`/account/portfolio/${held.id}`}
        onClick={(e) => e.stopPropagation()}
        className={`${compact ? "text-[11px]" : "text-xs"} text-emerald-300 underline underline-offset-4`}
        data-testid={`${testId}-held`}
      >
        In your portfolio{held.ret === null ? "" : ` · ${signedPct(held.ret)}`}
      </Link>
    );
  }

  return (
    <TradeAction
      kind="purchase"
      target={companyId ? { company_id: companyId } : { ticker, exchange }}
      origin={origin}
      originReportId={originReportId}
      onDone={(t) => setHeld({ id: t.id, ret: t.ret })}
      onHeld={(id) => setHeld({ id, ret: null })}
      compact={compact}
      testId={testId}
      className={
        compact
          ? "whitespace-nowrap rounded border border-emerald-400/30 px-1.5 py-0.5 text-[10px] text-emerald-200 hover:bg-emerald-500/10 disabled:opacity-50"
          : "whitespace-nowrap rounded-md border border-emerald-400/30 bg-emerald-500/10 px-2.5 py-1 text-xs font-medium text-emerald-200 hover:bg-emerald-500/20 disabled:opacity-50"
      }
    />
  );
}
