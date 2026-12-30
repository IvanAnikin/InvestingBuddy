/**
 * Share-price risk on the report page (V3.24, ADR-134): maximum drawdown, Value at Risk,
 * expected shortfall, volatility — one column per window the loaded history covers.
 * Every figure is the API's; past prices only, not a forecast.
 */

import type { ReportMarketDataRisk } from "@/types/api";
import { buildRiskTable, riskAvailable, riskUnavailableWords } from "@/components/research/priceRisk";

export default function PriceRiskTable({ risk, currency }: { risk: ReportMarketDataRisk | null | undefined; currency: string | null }) {
  if (!riskAvailable(risk)) {
    return (
      <p className="text-sm text-[color:var(--ib-ink-3)]" data-testid="price-risk-unavailable">
        No risk measures: {riskUnavailableWords(risk)}.
      </p>
    );
  }
  const table = buildRiskTable(risk, currency);
  return (
    <div data-testid="price-risk">
      {table.reading ? (
        <p className="mb-3 text-sm leading-relaxed text-[color:var(--ib-ink-2)]" data-testid="price-risk-reading">
          {table.reading}
        </p>
      ) : null}
      <div className="overflow-x-auto">
        <table className="w-full min-w-[520px] text-sm">
          <thead>
            <tr className="border-b border-[color:var(--ib-line-strong)] text-left text-xs text-[color:var(--ib-ink-3)]">
              <th className="py-2 pr-3 font-medium">Measure</th>
              {table.columns.map((c) => (
                <th key={c} className="py-2 pl-3 text-right font-medium">
                  {c}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {table.rows.map((r) => (
              <tr key={r.label} className="border-b border-[color:var(--ib-line)] last:border-0" data-testid="price-risk-row">
                <td className="py-1.5 pr-3">
                  <span className="text-[color:var(--ib-ink)]">{r.label}</span>
                  <span className="block text-xs text-[color:var(--ib-ink-3)]">{r.hint}</span>
                </td>
                {r.cells.map((c, i) => (
                  <td key={i} className="py-1.5 pl-3 text-right font-mono text-[color:var(--ib-ink)]">
                    {c}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="mt-2 text-xs leading-relaxed text-[color:var(--ib-ink-3)]">{table.caption}</p>
    </div>
  );
}
