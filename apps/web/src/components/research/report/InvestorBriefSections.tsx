/**
 * V3.23 (ADR-133) — the investor-brief sections of the report page: "Company at a
 * glance", "Competitive position" and "Relative valuation". The same data the PDF
 * prints, but WITH the finding labels: every sentence links to the findings it rests
 * on (the PDF drops them, spec O1). Renders nothing for a report without the block.
 */

import type { ReactNode } from "react";
import Surface from "@/components/product/Surface";
import {
  type BriefFact,
  type BriefNarrative,
  type InvestorBriefBlock,
  type MultipleKey,
  type RelativeValuation,
  type ValuationRow,
  MULTIPLE_KEYS,
  MULTIPLE_LABELS,
  ORIGIN_WORDS,
  flagWords,
  isFactLabel,
  multipleText,
  scatterPoints,
  valuationComputed,
} from "@/components/research/investorBriefBlock";

const DASH = "—";
const kicker = "text-xs font-medium uppercase tracking-[0.14em] text-[color:var(--ib-ink-3)]";
const th = "px-3 py-2 text-xs font-medium whitespace-nowrap text-[color:var(--ib-ink-3)]";
const td = "px-3 py-2 whitespace-nowrap font-mono text-[color:var(--ib-ink)]";

function compact(v: number | null): string {
  if (v === null) return DASH;
  const a = Math.abs(v);
  const sign = v < 0 ? "-" : "";
  if (a >= 1e9) return `${sign}${(a / 1e9).toFixed(2)}bn`;
  if (a >= 1e6) return `${sign}${(a / 1e6).toFixed(1)}m`;
  return `${sign}${a.toFixed(0)}`;
}
function pct(v: number | null, signed = true): string {
  if (v === null) return DASH;
  return `${signed && v > 0 ? "+" : ""}${v.toFixed(1)}%`;
}

const AUTHOR_WORDS: Record<string, string> = {
  brief_writer_model_checked:
    "Written by a model from the cited findings and computed tables; each sentence was checked for citations, for figures (each must appear in a cited finding or the table) and for prohibited language — not for meaning.",
  deterministic: "Assembled deterministically from the findings and the SEC record.",
};

function Narrative({
  narrative,
  renderLabels,
  testId,
}: {
  narrative: BriefNarrative;
  renderLabels: (labels: string[]) => ReactNode;
  testId: string;
}) {
  const body = narrative.sentences.length
    ? narrative.sentences.map((s, i) => (
        <span key={i}>
          <span className="ib-breakable">{s.text}</span> {renderLabels(s.labels)}{" "}
        </span>
      ))
    : narrative.text;
  return (
    <div data-testid={testId}>
      <p className="mt-3 max-w-3xl text-[15px] leading-relaxed text-[color:var(--ib-ink)]">{body}</p>
      {narrative.author && AUTHOR_WORDS[narrative.author] && (
        <p className="mt-2 max-w-3xl text-xs leading-relaxed text-[color:var(--ib-ink-3)]">
          {AUTHOR_WORDS[narrative.author]}
        </p>
      )}
    </div>
  );
}

function Scatter({ rv }: { rv: RelativeValuation }) {
  const pts = scatterPoints(rv);
  if (pts.length < 4) return null;
  const W = 420, H = 220, padL = 40, padR = 16, padT = 12, padB = 30;
  const w = W - padL - padR, h = H - padT - padB;
  const xMin = Math.min(0, ...pts.map((p) => p.x)), xMax = Math.max(...pts.map((p) => p.x));
  const yMax = Math.max(...pts.map((p) => p.y));
  const x = (v: number) => padL + ((v - xMin) / (xMax - xMin || 1)) * w;
  const y = (v: number) => padT + h - (v / (yMax * 1.1 || 1)) * h;
  const mx = rv.medians.revenue_growth_pct, my = rv.medians.ev_sales;
  return (
    <figure className="mt-4" data-testid="relative-valuation-scatter">
      <svg viewBox={`0 0 ${W} ${H}`} className="w-full max-w-xl" role="img" aria-label="EV/Sales against revenue growth for the company and its peers">
        <line x1={padL} x2={padL + w} y1={padT + h} y2={padT + h} stroke="var(--ib-line-strong)" strokeWidth={0.8} />
        <line x1={padL} x2={padL} y1={padT} y2={padT + h} stroke="var(--ib-line-strong)" strokeWidth={0.8} />
        {mx !== null && <line x1={x(mx)} x2={x(mx)} y1={padT} y2={padT + h} stroke="var(--ib-line-strong)" strokeDasharray="3 3" />}
        {my !== null && <line x1={padL} x2={padL + w} y1={y(my)} y2={y(my)} stroke="var(--ib-line-strong)" strokeDasharray="3 3" />}
        {pts.map((p, i) => (
          <g key={i}>
            <circle cx={x(p.x)} cy={y(p.y)} r={p.subject ? 5 : 3.5} fill={p.subject ? "var(--ib-accent)" : "var(--ib-ink-3)"} />
            <text x={x(p.x) + 6} y={y(p.y) - 4} fontSize={10} fill={p.subject ? "var(--ib-accent)" : "var(--ib-ink-2)"}>
              {p.name}
            </text>
          </g>
        ))}
        <text x={padL + w} y={H - 6} fontSize={10} textAnchor="end" fill="var(--ib-ink-3)">revenue growth, last twelve months (%)</text>
        <text x={8} y={padT + 8} fontSize={10} fill="var(--ib-ink-3)">EV/Sales</text>
      </svg>
      <figcaption className="text-xs text-[color:var(--ib-ink-3)]">Dashed lines: peer medians.</figcaption>
    </figure>
  );
}

function ValuationTable({ rv }: { rv: RelativeValuation }) {
  const row = (r: ValuationRow, i: number) => (
    <tr
      key={`${r.ticker ?? r.name}-${i}`}
      className={r.role === "subject" ? "bg-[color:var(--ib-accent-quiet)]" : undefined}
      data-testid={r.role === "subject" ? "relative-valuation-subject" : "relative-valuation-peer"}
    >
      <th scope="row" className="px-3 py-2 text-left font-medium whitespace-nowrap text-[color:var(--ib-ink)]">
        {r.name}
        {r.ticker && <span className="ml-1 font-mono text-xs text-[color:var(--ib-ink-3)]">{r.ticker}</span>}
        {r.netDebtBasis === "no_debt_tagged" && <span title="No debt tagged in filings; EV = market cap − cash"> †</span>}
        {r.flags.length > 0 && (
          <span className="ml-2 text-[11px] font-normal text-[color:var(--ib-warning,#f2c46d)]">{r.flags.map(flagWords).join(", ")}</span>
        )}
      </th>
      <td className={`${td} text-right`}>{compact(r.marketCap)}</td>
      <td className={`${td} text-right`}>{compact(r.ev)}</td>
      {MULTIPLE_KEYS.map((k) => (
        <td key={k} className={`${td} text-right`}>{multipleText(r, k)}</td>
      ))}
      <td className={`${td} text-right`}>{pct(r.revenueGrowthPct)}</td>
      <td className={`${td} text-right`}>{pct(r.ebitMarginPct, false)}</td>
    </tr>
  );
  const med = (k: MultipleKey) => (rv.medians[k] === null ? DASH : `${rv.medians[k]!.toFixed(1)}x`);
  return (
    <div className="mt-4 max-w-full overflow-x-auto rounded-lg border border-[color:var(--ib-line)]" role="region" aria-label="Relative valuation" tabIndex={0} data-testid="relative-valuation-table">
      <table className="w-full min-w-[44rem] text-left text-sm">
        <thead>
          <tr className="border-b border-[color:var(--ib-line)]">
            <th scope="col" className={th}>Company</th>
            <th scope="col" className={`${th} text-right`}>Mkt cap</th>
            <th scope="col" className={`${th} text-right`}>EV</th>
            {MULTIPLE_KEYS.map((k) => (
              <th key={k} scope="col" className={`${th} text-right`}>{MULTIPLE_LABELS[k]}</th>
            ))}
            <th scope="col" className={`${th} text-right`}>Rev. growth</th>
            <th scope="col" className={`${th} text-right`}>EBIT margin</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-[color:var(--ib-line)]">
          {row(rv.subject, 0)}
          {rv.peers.map((p, i) => row(p, i + 1))}
          <tr className="border-t-2 border-[color:var(--ib-line-strong)]" data-testid="relative-valuation-median">
            <th scope="row" className="px-3 py-2 text-left font-semibold text-[color:var(--ib-ink)]">Peer median</th>
            <td className={`${td} text-right`}>{DASH}</td>
            <td className={`${td} text-right`}>{DASH}</td>
            {MULTIPLE_KEYS.map((k) => (
              <td key={k} className={`${td} text-right`} title={`${rv.mediansN[k]} peers`}>{med(k)}</td>
            ))}
            <td className={`${td} text-right`}>{pct(rv.medians.revenue_growth_pct)}</td>
            <td className={`${td} text-right`}>{pct(rv.medians.ebit_margin_pct, false)}</td>
          </tr>
          <tr data-testid="relative-valuation-vs">
            <th scope="row" className="px-3 py-2 text-left font-semibold text-[color:var(--ib-ink)]">Company vs median</th>
            <td className={`${td} text-right`}>{DASH}</td>
            <td className={`${td} text-right`}>{DASH}</td>
            {MULTIPLE_KEYS.map((k) => (
              <td key={k} className={`${td} text-right`}>{pct(rv.vsMedianPct[k])}</td>
            ))}
            <td className={`${td} text-right`}>{DASH}</td>
            <td className={`${td} text-right`}>{DASH}</td>
          </tr>
        </tbody>
      </table>
      <p className="px-3 py-2 text-xs leading-relaxed text-[color:var(--ib-ink-3)]">
        {rv.currency ?? "USD"}; last twelve months from SEC filings
        {rv.valuationDate ? `; prices at the close of ${rv.valuationDate}` : ""}. n/m: not meaningful (the
        denominator is zero or negative). A median needs at least {rv.minPeers} comparable peers.
        {rv.subject.netDebtBasis === "no_debt_tagged" || rv.peers.some((p) => p.netDebtBasis === "no_debt_tagged")
          ? " † No debt tagged in filings; EV = market cap − cash."
          : ""}
        {rv.note ? ` ${rv.note}` : ""}
      </p>
    </div>
  );
}

/** A platform-fact label (F901+): a link to its source, or its text as a tooltip. Never a finding link. */
function FactRef({ label, fact }: { label: string; fact: BriefFact | undefined }) {
  const cls =
    "inline-flex items-center rounded border border-dashed border-[color:var(--ib-line-strong)] px-1 font-mono text-[10px] text-[color:var(--ib-ink-3)]";
  if (fact?.sourceUrl) {
    return (
      <a href={fact.sourceUrl} target="_blank" rel="noreferrer" title={fact.text} className={`${cls} hover:text-[color:var(--ib-ink)]`} data-testid="fact-ref">
        {label}
      </a>
    );
  }
  return (
    <span title={fact?.text ?? "Platform fact"} className={cls} data-testid="fact-ref">
      {label}
    </span>
  );
}

export function InvestorBriefSections({
  block,
  renderLabels,
}: {
  block: InvestorBriefBlock | null | undefined;
  renderLabels: (labels: string[]) => ReactNode;
}) {
  if (!block) return null;
  const facts = block.facts ?? [];
  const findingLabels = renderLabels;
  // Platform facts (F901+) link to their source; every other label is a finding.
  renderLabels = (labels: string[]) => {
    const factLabels = labels.filter((l) => isFactLabel(l, facts));
    const findings = labels.filter((l) => !isFactLabel(l, facts));
    return (
      <>
        {findings.length > 0 && findingLabels(findings)}
        {factLabels.map((l) => (
          <FactRef key={l} label={l} fact={facts.find((f) => f.label === l)} />
        ))}
      </>
    );
  };
  if (block.state === "building") {
    return (
      <Surface className="p-5 sm:p-6" testId="investor-brief-building">
        <p className={kicker}>Investor brief</p>
        <p className="mt-2 text-sm text-[color:var(--ib-ink-2)]">Brief is being rebuilt… refresh in a few minutes.</p>
      </Surface>
    );
  }
  const n = block.narratives;
  const p = block.profile;
  const where = p ? [p.city, p.stateOrCountry, p.country].filter(Boolean).join(", ") : "";
  return (
    <>
      {block.state === "failed" && (
        <Surface className="p-5 sm:p-6" testId="investor-brief-failed">
          <p className={kicker}>Investor brief</p>
          <p className="mt-2 text-sm text-[color:var(--ib-ink-2)]">
            The last rebuild failed{block.error ? `: ${block.error}` : "."} The sections below are from the previous build.
          </p>
        </Surface>
      )}
      {(n.company || p) && (
        <Surface as="section" className="p-6 sm:p-7" testId="investor-brief-company">
          <h2 className="text-lg font-semibold tracking-tight text-[color:var(--ib-ink)]">Company at a glance</h2>
          {p && (
            <p className="mt-1 text-xs text-[color:var(--ib-ink-3)]">
              {[where, p.exchange && `${p.exchange}${p.ticker ? `: ${p.ticker}` : ""}`, p.sicTitle && `SIC ${p.sicCode} ${p.sicTitle}`]
                .filter(Boolean)
                .join(" · ")}
              {p.sourceUrl && (
                <>
                  {" · "}
                  <a href={p.sourceUrl} className="underline decoration-[color:var(--ib-line-strong)] underline-offset-4" rel="noreferrer" target="_blank">
                    SEC record
                  </a>
                </>
              )}
            </p>
          )}
          {n.company && <Narrative narrative={n.company} renderLabels={renderLabels} testId="investor-brief-company-text" />}
        </Surface>
      )}
      {(n.competition || block.competitors.rows.length > 0) && (
        <Surface as="section" className="p-6 sm:p-7" testId="investor-brief-competition">
          <h2 className="text-lg font-semibold tracking-tight text-[color:var(--ib-ink)]">Competitive position</h2>
          {n.competition && <Narrative narrative={n.competition} renderLabels={renderLabels} testId="investor-brief-competition-text" />}
          {block.competitors.rows.length > 0 && (
            <ul className="mt-4 space-y-1.5 text-sm" data-testid="competitor-list">
              {block.competitors.rows.map((r, i) => (
                <li key={`${r.name}-${i}`} className="flex flex-wrap items-baseline gap-2">
                  <span className="font-medium text-[color:var(--ib-ink)]" title={r.secName && r.secName !== r.name ? `SEC name: ${r.secName}` : undefined}>
                    {r.name}
                  </span>
                  {r.ticker && <span className="font-mono text-xs text-[color:var(--ib-ink-3)]">{r.ticker}</span>}
                  {r.origin && (
                    <span className="rounded-full border border-[color:var(--ib-line-strong)] px-2 py-0.5 text-[11px] text-[color:var(--ib-ink-2)]" data-testid="competitor-origin">
                      {ORIGIN_WORDS[r.origin] ?? r.origin.replace(/_/g, " ")}
                    </span>
                  )}
                  {r.evidence && <span className="ib-breakable text-xs text-[color:var(--ib-ink-3)]">“{r.evidence}”</span>}
                  {r.valuationNote && (
                    <span className="text-xs text-[color:var(--ib-ink-3)]" data-testid="competitor-valuation-note">
                      ({r.valuationNote})
                    </span>
                  )}
                </li>
              ))}
            </ul>
          )}
          {block.competitors.excluded.length > 0 && (
            <details className="mt-3 text-xs text-[color:var(--ib-ink-3)]" data-testid="competitor-excluded">
              <summary className="cursor-pointer">{block.competitors.excluded.length} name(s) not used</summary>
              <ul className="mt-2 space-y-1">
                {block.competitors.excluded.map((e, i) => (
                  <li key={i}>
                    {e.name}
                    {e.reason ? ` — ${e.reason}` : ""}
                  </li>
                ))}
              </ul>
            </details>
          )}
        </Surface>
      )}
      {block.relativeValuation && (
        <Surface as="section" className="p-6 sm:p-7" testId="investor-brief-valuation">
          <h2 className="text-lg font-semibold tracking-tight text-[color:var(--ib-ink)]">Relative valuation</h2>
          <p className="mt-1 max-w-3xl text-xs leading-relaxed text-[color:var(--ib-ink-3)]">
            How the market prices the company against its verified peers today. A description, not a judgement of value.
          </p>
          {valuationComputed(block.relativeValuation) ? (
            <>
              <ValuationTable rv={block.relativeValuation} />
              <Scatter rv={block.relativeValuation} />
            </>
          ) : (
            <p className="mt-4 text-sm text-[color:var(--ib-ink-2)]" data-testid="relative-valuation-note">
              {block.relativeValuation.note ?? "The relative valuation could not be computed for this report."}
            </p>
          )}
          {n.valuation && <Narrative narrative={n.valuation} renderLabels={renderLabels} testId="investor-brief-valuation-text" />}
        </Surface>
      )}
      {(n.catalysts || n.risks) && (
        <Surface as="section" className="p-6 sm:p-7" testId="investor-brief-catalysts-risks">
          <h2 className="text-lg font-semibold tracking-tight text-[color:var(--ib-ink)]">Catalysts and risks</h2>
          {n.catalysts && (
            <>
              <p className={`${kicker} mt-4`}>Catalysts</p>
              <Narrative narrative={n.catalysts} renderLabels={renderLabels} testId="investor-brief-catalysts-text" />
            </>
          )}
          {n.risks && (
            <>
              <p className={`${kicker} mt-4`}>Risks and case against</p>
              <Narrative narrative={n.risks} renderLabels={renderLabels} testId="investor-brief-risks-text" />
            </>
          )}
        </Surface>
      )}
    </>
  );
}

export default InvestorBriefSections;
