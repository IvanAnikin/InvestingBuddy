/**
 * ADR-123 — the newest quarter and year to date beside a year earlier, and the trailing
 * twelve months, as filed. Nothing here produces markup from data.
 */

import { type LatestPeriodBlock, type PeriodRow, periodAmount } from "@/components/research/latestPeriod";

const muted = "text-xs leading-relaxed text-[color:var(--ib-ink-3)]";
const cell = "px-2 py-1 align-top";

function Rows({ title, rows }: { title: string; rows: PeriodRow[] }) {
  if (rows.length === 0) return null;
  return (
    <tbody>
      <tr>
        <th scope="colgroup" colSpan={4} className={`${cell} pt-3 text-left ${muted}`}>{title}</th>
      </tr>
      {rows.map((r) => (
        <tr key={r.key} className="border-t border-[color:var(--ib-line)]">
          <td className={cell}>{r.label}</td>
          <td className={cell}>{periodAmount(r.value, r.perShare)}</td>
          <td className={cell}>{periodAmount(r.prior, r.perShare)}</td>
          <td className={cell}>
            {r.changePct === null ? <span className={muted}>not meaningful</span> : `${r.changePct > 0 ? "+" : ""}${r.changePct.toFixed(1)}%`}
          </td>
        </tr>
      ))}
    </tbody>
  );
}

export function LatestPeriodSection({ block }: { block: LatestPeriodBlock | null }) {
  if (!block) return null;
  const months = block.yearToDate[0]?.months;
  return (
    <section className="mt-6" data-testid="latest-period">
      <h4 className="text-sm font-semibold text-[color:var(--ib-ink)]">
        Newest reported period (to {block.periodEnd}, {block.currency})
      </h4>
      <div className="mt-2 max-w-full overflow-x-auto">
        <table className="w-full min-w-[420px] text-left text-sm">
          <thead>
            <tr className={muted}>
              <th scope="col" className={cell}>Figure</th>
              <th scope="col" className={cell}>Period</th>
              <th scope="col" className={cell}>Year earlier</th>
              <th scope="col" className={cell}>Change</th>
            </tr>
          </thead>
          <Rows title="Quarter" rows={block.quarter} />
          <Rows title={months ? `Year to date (${months} months)` : "Year to date"} rows={block.yearToDate} />
        </table>
      </div>
      {block.trailing.length > 0 && (
        <p className={`mt-2 ${muted}`}>
          Trailing 12 months: {block.trailing.map((t) => `${t.label.toLowerCase()} ${periodAmount(t.value, false)}`).join(" · ")}
        </p>
      )}
      <p className={`mt-1 max-w-2xl ${muted}`}>
        {block.note}
        {block.url && (
          <>
            {" "}
            <a href={block.url} target="_blank" rel="noopener noreferrer" className="underline">source</a>
          </>
        )}
      </p>
    </section>
  );
}
