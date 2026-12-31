/**
 * Share-price risk table (V3.24, ADR-134) for the report page and the investor PDF.
 *
 * Pure formatting over the API's `risk` block: maximum drawdown, Value at Risk, expected
 * shortfall, volatility and the rest, one column per window the loaded history covers.
 * No figure is computed here except the reader's example "on 10,000 invested", which is
 * the API's VaR percentage applied to 10,000 and labelled as such. Past prices only.
 */

import type { ReportMarketDataRisk, ReportMarketDataRiskWindow } from "@/types/api";
import { DASH, day, pct } from "@/components/pdf/format";

export type RiskRow = { label: string; hint: string; cells: string[] };
export type RiskTable = {
  columns: string[];
  rows: RiskRow[];
  /** One plain sentence on the newest window's drawdown and VaR, or null. */
  reading: string | null;
  caption: string;
};

const EXAMPLE = 10_000;

// A plain hyphen-minus, as every other figure in the report and the PDF prints it.
const loss = (v: number | null | undefined) => (v === null || v === undefined ? DASH : `-${Math.abs(v).toFixed(2)}%`);
const signed = (v: number | null | undefined) => pct(v, 2);
const plain = (v: number | null | undefined) => pct(v, 2, false);

function drawdownCell(w: ReportMarketDataRiskWindow): string {
  const m = w.max_drawdown;
  if (!m || m.pct === null) return DASH;
  return m.pct === 0 ? "0.00%" : signed(m.pct);
}

function drawdownWhen(w: ReportMarketDataRiskWindow): string {
  const m = w.max_drawdown;
  if (!m || !m.peak_date) return DASH;
  return `${day(m.peak_date)} → ${day(m.trough_date)}`;
}

function recoveryCell(w: ReportMarketDataRiskWindow): string {
  const m = w.max_drawdown;
  if (!m || !m.peak_date) return DASH;
  if (m.recovery_date) return `${day(m.recovery_date)} (${m.days_to_recover} days)`;
  return "not regained";
}

function dayMove(m: { date: string; pct: number | null } | null): string {
  return m && m.pct !== null ? `${signed(m.pct)} (${day(m.date)})` : DASH;
}

export function riskAvailable(risk: ReportMarketDataRisk | null | undefined): risk is ReportMarketDataRisk {
  return !!risk && risk.state === "ok" && risk.windows.length > 0;
}

export function riskUnavailableWords(risk: ReportMarketDataRisk | null | undefined): string {
  if (!risk) return "the risk measures are not available from this API version";
  if (risk.reason === "too_short") return "the loaded price history is too short (fewer than 60 daily returns)";
  return "no price series to measure";
}

export function buildRiskTable(risk: ReportMarketDataRisk, currency?: string | null): RiskTable {
  const ws = risk.windows;
  const row = (label: string, hint: string, f: (w: ReportMarketDataRiskWindow) => string): RiskRow => ({
    label,
    hint,
    cells: ws.map(f),
  });
  const rows: RiskRow[] = [
    row("Maximum drawdown", "Largest fall from a high to a later low", drawdownCell),
    row("Drawdown peak → trough", "When that fall happened", drawdownWhen),
    row("Recovery to the peak", "First close back at the old high", recoveryCell),
    row("Current drawdown", "Last close against the window's high", (w) => signed(w.current_drawdown_pct)),
    row("VaR 95%, 1 day", "Daily loss exceeded on 1 day in 20", (w) => loss(w.var_95_1d_pct)),
    row("VaR 99%, 1 day", "Daily loss exceeded on 1 day in 100", (w) => loss(w.var_99_1d_pct)),
    row("Expected shortfall 95%, 1 day", "Average loss on the worst 5% of days", (w) => loss(w.es_95_1d_pct)),
    row("Expected shortfall 99%, 1 day", "Average loss on the worst 1% of days", (w) => loss(w.es_99_1d_pct)),
    row("VaR 95%, 10 days", "Ten-day loss exceeded 1 time in 20", (w) => loss(w.var_95_10d_pct)),
    row("Volatility (annualised)", "Daily standard deviation, annualised over 252 trading days", (w) => plain(w.volatility_pct)),
    row("Semi-deviation (annualised)", "Volatility of the down days only (target 0)", (w) => plain(w.downside_deviation_pct)),
    row("Worst day", "Largest one-day fall", (w) => dayMove(w.worst_day)),
    row("Best day", "Largest one-day rise", (w) => dayMove(w.best_day)),
    row("Up days", "Share of days that closed higher", (w) => plain(w.up_days_pct)),
    row("Total return", "First to last close of the window", (w) => signed(w.total_return_pct)),
    row("Annual growth (CAGR)", "Only for a window of a year or more", (w) => signed(w.cagr_pct)),
    row("Calmar ratio", "CAGR divided by the maximum drawdown", (w) => (w.calmar === null ? DASH : w.calmar.toFixed(2))),
  ];
  const first = ws[0];
  const mdd = first.max_drawdown;
  const ccy = currency ?? risk.currency ?? "";
  const parts: string[] = [];
  if (mdd && mdd.pct !== null && mdd.pct < 0 && mdd.peak_date) {
    parts.push(
      `${first.label}: the shares fell ${Math.abs(mdd.pct).toFixed(2)}% from their high of ${day(mdd.peak_date)} to ${day(mdd.trough_date)}` +
        (mdd.recovery_date ? ` and were back at that high on ${day(mdd.recovery_date)}.` : ", and had not regained that high by the last close."),
    );
  }
  if (first.var_95_1d_pct !== null) {
    const amount = (EXAMPLE * first.var_95_1d_pct) / 100;
    parts.push(
      `On 1 trading day in 20 the daily fall was ${first.var_95_1d_pct.toFixed(2)}% or more — on ${EXAMPLE.toLocaleString("en-US")} ${ccy} held, a loss of at least ${amount.toLocaleString("en-US", { maximumFractionDigits: 0 })} ${ccy}.`.replace(/\s+/g, " "),
    );
  }
  const basis =
    risk.adjustment === "splits_and_dividends"
      ? "closes adjusted for splits and dividends"
      : risk.adjustment === "splits"
        ? "closes adjusted for splits (dividends not included)"
        : "traded closes";
  return {
    columns: ws.map((w) => `${w.label} (${day(w.start_date)} – ${day(w.end_date)}, ${w.observations} days)`),
    rows,
    reading: parts.length ? parts.join(" ") : null,
    caption: `Historical measures from daily ${basis} · ${risk.source ?? "end-of-day prices"}. VaR and expected shortfall are empirical percentiles of past daily returns; past prices only, not a forecast.`,
  };
}
