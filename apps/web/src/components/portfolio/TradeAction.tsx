"use client";

import { useState } from "react";
import {
  SimulatedApiError,
  buy,
  dayLabel,
  getQuote,
  price,
  sell,
  type Quote,
  type SimTrade,
  type Target,
  type TradeOrigin,
} from "@/lib/simulatedApi";

/**
 * Simulate a purchase or a sale in two steps: ask for the last close, show it with its
 * date, and act only on the confirmation of THAT close. The backend refuses the trade
 * when a newer close has arrived in between.
 */
export default function TradeAction({
  kind,
  target,
  tradeId,
  origin = "search",
  originReportId,
  onDone,
  onHeld,
  onCancel,
  className,
  compact = false,
  startOpen = false,
  testId,
}: {
  kind: "purchase" | "sale";
  target: Target;
  tradeId?: string;
  origin?: TradeOrigin;
  originReportId?: string | null;
  onDone: (trade: SimTrade) => void;
  /** The quote says this listing is already held (purchase only). */
  onHeld?: (tradeId: string) => void;
  onCancel?: () => void;
  className: string;
  compact?: boolean;
  startOpen?: boolean;
  testId: string;
}) {
  const [quote, setQuote] = useState<Quote | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function ask(keepError = false) {
    setBusy(true);
    if (!keepError) setError(null);
    try {
      const q = await getQuote(target);
      if (kind === "purchase" && q.open_trade_id) {
        onHeld?.(q.open_trade_id);
        setQuote(null);
        setError("Already in your portfolio.");
      } else if (q.state === "ok" && q.price_date) {
        setQuote(q);
      } else {
        setQuote(null);
        setError(new SimulatedApiError(409, q.state).message);
      }
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Could not load the price.");
    } finally {
      setBusy(false);
    }
  }

  async function confirm() {
    if (!quote?.price_date) return;
    setBusy(true);
    setError(null);
    try {
      const done =
        kind === "purchase"
          ? await buy(target, quote.price_date, origin, originReportId)
          : await sell(tradeId ?? "", quote.price_date);
      setQuote(null);
      onDone(done);
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "That did not work.");
      if (e instanceof SimulatedApiError && e.code === "price_changed") await ask(true);
    } finally {
      setBusy(false);
    }
  }

  const word = kind === "purchase" ? "Simulate purchase" : "Simulate sale";
  const text = compact ? "text-[11px]" : "text-xs";
  return (
    <span className="inline-flex flex-wrap items-center gap-1.5" onClick={(e) => e.stopPropagation()}>
      {quote ? (
        <span className={`inline-flex flex-wrap items-center gap-1.5 ${text} text-slate-300`} role="status">
          <span data-testid={`${testId}-quote`}>
            {price(quote.close, quote.currency)}, close of {dayLabel(quote.price_date)}
          </span>
          <button type="button" className={className} disabled={busy} onClick={confirm} data-testid={`${testId}-confirm`}>
            Confirm
          </button>
          <button
            type="button"
            className={`${text} px-1 text-slate-400 underline underline-offset-2 hover:text-slate-200`}
            disabled={busy}
            onClick={() => {
              setQuote(null);
              setError(null);
              onCancel?.();
            }}
          >
            Cancel
          </button>
        </span>
      ) : (
        <button
          type="button"
          className={className}
          disabled={busy}
          onClick={() => ask()}
          autoFocus={startOpen}
          data-testid={testId}
        >
          {busy ? "Loading price…" : word}
        </button>
      )}
      {error && (
        <span className={`${text} text-amber-300`} role="status" data-testid={`${testId}-error`}>
          {error}
        </span>
      )}
    </span>
  );
}
