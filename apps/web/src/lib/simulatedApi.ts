/**
 * V3.22 — the signed-in user's simulated portfolio (ADR-124).
 *
 * Browser-only, through /api/me/proxy, which scopes every call to the session's user.
 * Percentages arrive as FRACTIONS computed by the backend; this layer formats them and
 * computes none, so the two can never disagree. `null` is "not known", never zero.
 *
 * Keys pinned to apps/api/app/schemas/simulated.py.
 */

const ME = "/api/me/proxy/api/v1/me";
const SIM = `${ME}/simulated`;

export type TradeOrigin = "report" | "discovery_candidate" | "watchlist" | "search";

export type Target = {
  /** One's own position, for a sale. */
  trade_id?: string | null;
  company_id?: string | null;
  ticker?: string | null;
  exchange?: string | null;
};

export type Quote = {
  state: "ok" | "price_stale" | "price_unavailable";
  ticker: string;
  exchange: string;
  name: string;
  company_id: string | null;
  close: number | null;
  currency: string | null;
  price_date: string | null;
  source: string | null;
  retrieved_at: string | null;
  open_trade_id: string | null;
};

export type SimTrade = {
  id: string;
  company_id: string | null;
  ticker: string;
  exchange: string;
  name: string;
  currency: string | null;
  entry_date: string;
  entry_close: number;
  exit_date: string | null;
  exit_close: number | null;
  origin: TradeOrigin;
  created_at: string;
  open: boolean;
  ret: number | null;
  value: number | null;
  as_of: string | null;
  last_close: number | null;
  stale: boolean;
  can_undo_purchase: boolean;
  can_undo_sale: boolean;
};

export type Portfolio = { trades: SimTrade[]; stake: number; disclaimer: string };

export type LinePoint = { d: string; r: number; n: number; invested: number; value: number };

export type Performance = {
  selected: number;
  counted: number;
  open_count: number;
  sold_count: number;
  ret: number | null;
  invested: number;
  value: number | null;
  best: { trade_id: string; ret: number } | null;
  worst: { trade_id: string; ret: number } | null;
  shares: { trade_id: string; equal: number; by_value: number }[];
  points: LinePoint[];
};

export type Holding = {
  ticker: string;
  exchange: string;
  name: string;
  sector: string | null;
  currency: string | null;
  points: { d: string; c: number }[];
  last_close: number | null;
  last_date: string | null;
  source: string | null;
  source_url: string | null;
  retrieved_at: string | null;
  trades: SimTrade[];
  report: { id: string; title: string; created_at: string } | null;
  disclaimer: string;
};

export type Held = {
  trade_id: string;
  company_id: string | null;
  ticker: string;
  exchange: string;
  ret: number | null;
};

export type CompanyHit = { company_id: string; ticker: string; exchange: string; name: string };

export class SimulatedApiError extends Error {
  readonly status: number;
  readonly code: string;

  constructor(status: number, code: string) {
    super(MESSAGES[code] ?? (status === 401
      ? "Your session has ended. Sign in again."
      : "That did not work. Please try again."));
    this.name = "SimulatedApiError";
    this.status = status;
    this.code = code;
  }
}

const MESSAGES: Record<string, string> = {
  already_open: "This company is already in your portfolio.",
  already_sold: "This position was already sold.",
  company_not_found: "This company is not on record yet, so there is no price for it.",
  limit_reached: "Too many requests. Please try again later.",
  price_changed: "A newer close has arrived. Check the new price and confirm again.",
  price_stale: "The last known price is more than a week old, so it cannot be used.",
  price_unavailable: "No end-of-day price is available for this company right now.",
  too_late: "A newer close is on record, so this can no longer be undone.",
  trade_not_found: "This position no longer exists.",
};

async function send<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, {
    ...init,
    headers: { "Content-Type": "application/json", ...init?.headers },
  });
  if (!res.ok) {
    let code = "";
    try {
      const body = (await res.json()) as { detail?: unknown };
      if (typeof body.detail === "string") code = body.detail;
    } catch {
      // the status alone decides the message
    }
    throw new SimulatedApiError(res.status, code);
  }
  return res.status === 204 ? (undefined as T) : ((await res.json()) as T);
}

const post = <T,>(url: string, body: unknown) =>
  send<T>(url, { method: "POST", body: JSON.stringify(body) });

export const getPortfolio = () => send<Portfolio>(`${SIM}/portfolio`);

/** Every trade when `ids` is undefined; otherwise exactly the named ones. */
export function getPerformance(ids?: string[]): Promise<Performance> {
  const q = new URLSearchParams();
  for (const id of ids ?? []) q.append("trade_ids", id);
  return send<Performance>(`${SIM}/performance${ids ? `?${q.toString()}` : ""}`);
}

export const getHolding = (tradeId: string) =>
  send<Holding>(`${SIM}/trades/${encodeURIComponent(tradeId)}`);

export const searchCompanies = (q: string) =>
  send<CompanyHit[]>(`${ME}/companies?${new URLSearchParams({ q }).toString()}`);

export const getQuote = (target: Target) => post<Quote>(`${SIM}/quote`, target);

// ── the open trades, shared by every button on a page ─────────────────────── //

let heldPromise: Promise<Held[] | null> | null = null;

/** null when the simulation is not available to this viewer: the button hides itself. */
export function getHeld(): Promise<Held[] | null> {
  if (!heldPromise) {
    const mine = send<Held[]>(`${SIM}/held`).catch(() => {
      // A failure is not remembered: the next page view asks again.
      if (heldPromise === mine) heldPromise = null;
      return null;
    });
    heldPromise = mine;
  }
  return heldPromise;
}

function changed<T>(result: Promise<T>): Promise<T> {
  heldPromise = null;
  // Again when it is done: a read in between saw the portfolio before the change.
  return result.finally(() => {
    heldPromise = null;
  });
}

export const buy = (
  target: Target,
  expectedPriceDate: string,
  origin: TradeOrigin,
  originReportId?: string | null,
) =>
  changed(
    post<SimTrade>(`${SIM}/trades`, {
      ...target,
      expected_price_date: expectedPriceDate,
      origin,
      origin_report_id: originReportId ?? null,
    }),
  );

export const sell = (tradeId: string, expectedPriceDate: string) =>
  changed(
    post<SimTrade>(`${SIM}/trades/${encodeURIComponent(tradeId)}/sell`, {
      expected_price_date: expectedPriceDate,
    }),
  );

export const undoPurchase = (tradeId: string) =>
  changed(send<void>(`${SIM}/trades/${encodeURIComponent(tradeId)}`, { method: "DELETE" }));

export const undoSale = (tradeId: string) =>
  changed(
    send<void>(`${SIM}/trades/${encodeURIComponent(tradeId)}/sale`, { method: "DELETE" }),
  );

// ── formatting ────────────────────────────────────────────────────────────── //

/** A fraction as a signed percentage: 0.12 → "+12.0 %". Never a fabricated zero. */
export function signedPct(value: number | null | undefined): string {
  if (value === null || value === undefined) return "Not available";
  const n = Number((value * 100).toFixed(1));
  const sign = n > 0 ? "+" : n < 0 ? "−" : "";
  return `${sign}${Math.abs(n).toFixed(1)} %`;
}

export function sharePct(value: number): string {
  return `${(value * 100).toFixed(1)} %`;
}

export function price(value: number | null, currency: string | null): string {
  if (value === null) return "—";
  const digits = Math.abs(value) < 1 ? 4 : 2;
  const n = new Intl.NumberFormat("en-US", {
    minimumFractionDigits: 2,
    maximumFractionDigits: digits,
  }).format(value);
  return currency ? `${n} ${currency}` : n;
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** "2026-11-24" → "24 Nov 2026"; a calendar day, so no time zone is involved. */
export function dayLabel(iso: string | null | undefined): string {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso ?? "");
  return m ? `${Number(m[3])} ${MONTHS[Number(m[2]) - 1]} ${m[1]}` : "—";
}

export function toneClass(value: number | null): string {
  if (value === null || Math.abs(value) < 0.0005) return "text-[color:var(--ib-ink-2)]";
  return value > 0 ? "text-emerald-300" : "text-rose-300";
}
