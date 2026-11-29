/**
 * ADR-123 — reading the "Newest reported period" block.
 *
 *   valuation.trailing.latest_period_block → section(financial_capacity).latest_period
 *     {period_end, currency, source_url, note,
 *      quarter / year_to_date [] of {key, label, unit, value, prior, change_pct | null,
 *                                    period_end, prior_period_end, months},
 *      trailing [] of {key, label, unit, value, period, formula}}
 */

import { httpsUrl } from "./webEvidence";

const isRecord = (v: unknown): v is Record<string, unknown> =>
  typeof v === "object" && v !== null && !Array.isArray(v);
const str = (v: unknown): string | null => (typeof v === "string" && v.trim() ? v.trim() : null);
const num = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) ? v : null);

export type PeriodRow = {
  key: string;
  label: string;
  perShare: boolean;
  value: number;
  prior: number;
  changePct: number | null;
  periodEnd: string;
  months: number | null;
};
export type TrailingRow = { key: string; label: string; value: number; period: string };
export type LatestPeriodBlock = {
  periodEnd: string;
  currency: string;
  quarter: PeriodRow[];
  yearToDate: PeriodRow[];
  trailing: TrailingRow[];
  url: string | null;
  note: string | null;
};

function periodRows(raw: unknown): PeriodRow[] {
  if (!Array.isArray(raw)) return [];
  return raw.filter(isRecord).flatMap((r) => {
    const value = num(r.value);
    const prior = num(r.prior);
    const key = str(r.key);
    const periodEnd = str(r.period_end);
    if (value === null || prior === null || !key || !periodEnd) return [];
    return [{ key, label: str(r.label) ?? key, perShare: r.unit === "USD/shares", value, prior,
              changePct: num(r.change_pct), periodEnd, months: num(r.months) }];
  });
}

export function readLatestPeriodBlock(raw: unknown): LatestPeriodBlock | null {
  if (!isRecord(raw)) return null;
  const periodEnd = str(raw.period_end);
  const quarter = periodRows(raw.quarter);
  const yearToDate = periodRows(raw.year_to_date);
  if (!periodEnd || (quarter.length === 0 && yearToDate.length === 0)) return null;
  return {
    periodEnd,
    currency: str(raw.currency) ?? "USD",
    quarter,
    yearToDate,
    trailing: (Array.isArray(raw.trailing) ? raw.trailing : []).filter(isRecord).flatMap((r) => {
      const value = num(r.value);
      const key = str(r.key);
      return value === null || !key ? [] : [{ key, label: str(r.label) ?? key, value, period: str(r.period) ?? "" }];
    }),
    url: httpsUrl(raw.source_url),
    note: str(raw.note),
  };
}

export const periodAmount = (v: number, perShare: boolean): string =>
  perShare
    ? v.toFixed(2)
    : `${v < 0 ? "-" : ""}${(Math.abs(v) / 1e6).toLocaleString("en-US", { minimumFractionDigits: 1, maximumFractionDigits: 1 })}m`;

/** "Revenue 91.9m (+7.1%), operating profit 9.6m (-12.5%) vs a year earlier; …" — figures only. */
export function latestPeriodSentence(block: LatestPeriodBlock): string | null {
  const part = (r: PeriodRow) =>
    `${r.label.toLowerCase()} ${periodAmount(r.value, r.perShare)} (${
      r.changePct !== null ? `${r.changePct > 0 ? "+" : ""}${r.changePct.toFixed(1)}%` : `${periodAmount(r.prior, r.perShare)} a year earlier`
    })`;
  const pick = (rows: PeriodRow[], keys: string[]) => keys.map((k) => rows.find((r) => r.key === k)).filter((r): r is PeriodRow => !!r);
  const q = pick(block.quarter, ["revenue", "operating_profit", "net_income"]);
  const y = pick(block.yearToDate, ["revenue", "operating_cash_flow"]);
  const months = block.yearToDate[0]?.months;
  const sentences = [
    q.length ? `To ${block.periodEnd}: ${q.map(part).join(", ")} against the same quarter a year earlier.` : null,
    y.length && months ? `${months} months: ${y.map(part).join(", ")}.` : null,
  ].filter(Boolean);
  return sentences.length ? sentences.join(" ") : null;
}
