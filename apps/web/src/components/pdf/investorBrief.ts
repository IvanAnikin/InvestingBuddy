/**
 * The investor brief's view model: what the PDF shows, read from the stored report and
 * the report's market data. Pure, so it is testable without rendering.
 *
 * V3.23 (ADR-133, docs/v3.23-investor-brief-spec.md §4): the PDF is written for an
 * analyst who reads it, not for one who audits it. Finding labels, finding metadata,
 * raw source URLs and internal notes stay on the web report, where every statement links
 * to its finding; the PDF says once where they are. When the report carries the
 * `investor_brief` block, the brief shows the company profile, the competitive position,
 * the relative valuation and the catalysts and risks as paragraphs; without it, it falls
 * back to the report's own findings, cleaned (spec §4.7).
 */

import type { Report, ReportMarketData } from "@/types/api";
import type {
  DomainSection,
  ProfessionalFinding,
  ProfessionalResearch,
} from "@/components/research/v3Research";
import { latestPeriodSentence } from "@/components/research/latestPeriod";
import {
  type InvestorBriefBlock,
  type MultipleKey,
  type RelativeValuation,
  MULTIPLE_LABELS,
  flagWords,
  multipleText,
  scatterPoints,
  stripLabels,
  valuationComputed,
} from "@/components/research/investorBriefBlock";
import { clip, compact, DASH, day, growthPct, money, pct, price } from "./format";
import type { FinancialBar, PricePoint } from "./charts";
import { changePct, closeWords, periodAvailable, periodPoints, thin } from "@/components/research/pricePeriods";
import { buildRiskTable, riskAvailable, riskUnavailableWords, type RiskTable } from "@/components/research/priceRisk";

export { stripLabels };

export type Kpi = { label: string; value: string; sub: string | null; tone?: "positive" | "negative" | null };

export type ValuationTableRow = {
  kind: "subject" | "peer" | "median" | "vs";
  name: string;
  cells: string[];
  /** Footnote markers and flags in words ("†", "older close"). */
  marks: string[];
};
export type ValuationTable = {
  columns: string[];
  rows: ValuationTableRow[];
  footnotes: string[];
  caption: string;
};
export type ScatterPoint = { name: string; x: number; y: number; subject: boolean };

export type InvestorBrief = {
  name: string;
  ticker: string | null;
  exchange: string | null;
  reportId: string;
  reportUrl: string;
  reportDate: string | null;
  reviewStatus: string | null;
  /** "Minneapolis, MN, United States" from the SEC record; null when not held. */
  location: string | null;
  /** "Electromedical & Electrotherapeutic Apparatus (SIC 3845)". */
  sector: string | null;
  /** The discovery brief this report came from, shown as one muted line. */
  fromDiscovery: string | null;
  kpis: Kpi[];
  price: {
    /** Full loaded history, then the last 12 months when the history is longer (ADR-131). */
    charts: PriceChartPart[];
    caption: string;
    unavailable: string | null;
  };
  financials: { rows: FinancialBar[]; caption: string; unavailable: string | null };
  /** Historical share-price risk (ADR-134); table null with a reason when not measured. */
  priceRisk: { table: RiskTable | null; unavailable: string | null };
  company: string | null;
  summary: string | null;
  /** The newest quarter against a year earlier, as filed; null when not read. */
  latestPeriod: string | null;
  competition: { text: string | null; names: string[] };
  valuation: { table: ValuationTable | null; text: string | null; scatter: ScatterPoint[] };
  catalysts: { text: string | null; items: string[] };
  risks: { text: string | null; items: string[] };
  openQuestions: string[];
  researchState: { verdict: string | null; detail: string | null };
  footnote: string;
  disclaimer: string;
};

export type PriceChartPart = { title: string; points: PricePoint[]; change: number | null; range: string };

const rec = (v: unknown): Record<string, unknown> | null =>
  v && typeof v === "object" && !Array.isArray(v) ? (v as Record<string, unknown>) : null;
const str = (v: unknown): string | null => (typeof v === "string" && v.trim() ? v : null);

const REASON_WORDS: Record<string, string> = {
  no_api_key: "the price provider is not configured",
  unknown_symbol: "the price provider does not know this listing",
  no_prices: "the price provider returned no closes",
  rate_limited: "the price provider's request quota is used up for now",
  auth_failed: "the price provider refused the API key",
  fetch_failed: "the source could not be read",
  no_ticker: "the report names no listing",
  no_cik: "no SEC registrant was found for the ticker",
  not_a_us_filer: "the company does not file 10-Ks with the SEC",
  no_annual_facts: "no annual figures are tagged in the filings",
};

const reasonWords = (r: string | null | undefined): string =>
  (r && REASON_WORDS[r]) ?? (r ? r.replace(/_/g, " ") : "not available");

function domain(research: ProfessionalResearch, key: string): DomainSection | null {
  const s = research.sections.find((x) => x.key === key);
  return s && s.kind === "domain" ? s : null;
}

function findingsByLabel(research: ProfessionalResearch): Map<string, ProfessionalFinding> {
  const out = new Map<string, ProfessionalFinding>();
  for (const s of research.sections) {
    if (s.kind !== "domain") continue;
    for (const f of s.findings) if (f.label) out.set(f.label, f);
  }
  return out;
}

/* ── Text cleaning (P1, D1, D2) ─────────────────────────────────────────────────── */

/** Bracketed internal notes the producer prefixes ("[figures for FY2025; … is held]",
    "[estimate by deloitte.com]"); label groups are removed by `stripLabels` first. */
const BRACKET_NOTE_RE = /\s*\[[^\]]{2,200}\]\s*/g;
/** A sentence that points the reader at something the PDF does not have. */
const POINTS_ELSEWHERE_RE =
  /\b(?:newest-period table|the (?:figures|numbers) are in the|see the (?:table|section)|in the table below|in the technical record)\b/i;
/** Internal state words a reader should not meet. */
const INTERNAL_RE = /^\s*(?:thesis tested:|within the size band|size moved)/i;

/** Reader text: no labels, no bracketed internal notes; null when nothing is left. */
export function readerText(text: string | null | undefined): string | null {
  if (!text) return null;
  const t = stripLabels(text).replace(BRACKET_NOTE_RE, " ").replace(/\s{2,}/g, " ").trim();
  return t.length ? t : null;
}

/** A summary sentence the PDF may print, cleaned; null when it must be dropped. */
export function cleanSummarySentence(text: string): string | null {
  const t = readerText(text);
  if (!t || INTERNAL_RE.test(t)) return null;
  if (POINTS_ELSEWHERE_RE.test(t)) {
    // "…; the figures are in the newest-period table." → keep the part before.
    const head = t.split(/[;,]\s*(?=the (?:figures|numbers) are in|see the)/i)[0]?.trim();
    if (head && head !== t && !POINTS_ELSEWHERE_RE.test(head)) return head.replace(/[;,]?$/, ".");
    return null;
  }
  return t;
}

/* ── Catalyst and risk selection (spec §4.5, fallback) ──────────────────────────── */

const YEAR_RE = /^(?:19|20)\d{2}$/;

/** The non-year numbers a statement states ("$360-366 million" → 360, 366). */
export function statementNumbers(text: string): string[] {
  const out: string[] = [];
  // A digit glued to a word is a name or a form, not a figure: "Rapid7", "Q3", "10-K".
  for (const m of text.matchAll(/(?<![A-Za-z\d.,])\d+(?:[.,]\d+)*(?!-[KQ]\b)(?![A-Za-z\d]*-?[KQ]\b)/g)) {
    const n = m[0].replace(/,(?=\d{3}\b)/g, "").replace(/,/g, ".");
    if (YEAR_RE.test(n)) continue;
    const v = Number(n);
    if (Number.isFinite(v)) out.push(String(v));
  }
  return out;
}

/** Drops a finding whose figures (at least two, years aside) all appear in a finding
    kept before it: the same guidance stated twice (TCMD F33 / F36). */
export function dedupeByFigures<T extends { statement: string }>(items: T[]): T[] {
  const kept: { item: T; nums: Set<string> }[] = [];
  for (const item of items) {
    const nums = statementNumbers(item.statement);
    const dup =
      nums.length >= 2 && kept.some((k) => nums.every((n) => k.nums.has(n)));
    if (!dup) kept.push({ item, nums: new Set(nums) });
  }
  return kept.map((k) => k.item);
}

const REPORTED_RE =
  /\b(?:reported|results? release|same release|in the quarter ended|for the quarter ended|(?:Q[1-4]|first|second|third|fourth)[- ](?:quarter )?\d{0,4}\s*(?:results|revenue))\b/i;
const FORWARD_RE =
  /\b(?:guid\w*|expect\w*|outlook|plan\w*|will|intend\w*|target\w*|forecast\w*|anticipat\w*|pending|scheduled|launch\w*|approv\w*|clearance|expir\w*|through|forward-looking|remain\w* available|upcoming)\b/i;

/** A reported result is not a catalyst: it already happened and moves nothing ahead. */
export function isReportedResult(statement: string): boolean {
  return REPORTED_RE.test(statement) && !FORWARD_RE.test(statement);
}

/** Catalysts the fallback list keeps: forward-looking, without repeats. */
export function selectCatalysts<T extends { statement: string }>(items: T[]): T[] {
  return dedupeByFigures(items.filter((f) => !isReportedResult(f.statement)));
}

/** A risk that only lists headings, or a boilerplate line with no figure, goes last. */
const BOILERPLATE_RISK_RE = /\b(?:groups? its risks|risk factors? (?:are|is) grouped|under (?:the )?headings?)\b/i;
export function rankRisks<T extends { statement: string }>(items: T[]): T[] {
  const score = (f: T) =>
    (BOILERPLATE_RISK_RE.test(f.statement) ? 2 : 0) + (statementNumbers(f.statement).length === 0 ? 1 : 0);
  return dedupeByFigures(items)
    .map((f, i) => ({ f, i, s: score(f) }))
    .sort((a, b) => a.s - b.s || a.i - b.i)
    .map((x) => x.f);
}

/* ── Open questions (P5) ─────────────────────────────────────────────────────────── */

const NAME_STOP = new Set([
  "inc", "corp", "corporation", "company", "co", "ltd", "plc", "holdings", "group", "the",
  "technology", "technologies", "systems", "international", "global", "limited", "sa", "ag", "nv",
]);

/** Only questions about this company: they name it, its ticker or a word of its name. */
export function companyQuestions(questions: string[], name: string, ticker: string | null): string[] {
  const words = name
    .toLowerCase()
    .split(/[^a-z0-9]+/)
    .filter((w) => w.length >= 4 && !NAME_STOP.has(w));
  return questions.filter((q) => {
    const lower = q.toLowerCase();
    if (ticker && new RegExp(`\\b${ticker.replace(/[^A-Za-z0-9]/g, "")}\\b`, "i").test(q)) return true;
    return words.some((w) => new RegExp(`\\b${w}`, "i").test(lower));
  });
}

/* ── KPIs (P3) ──────────────────────────────────────────────────────────────────── */

function multipleKpi(rv: RelativeValuation | null, key: MultipleKey, label: string): Kpi {
  if (!rv) return { label, value: DASH, sub: "not computed" };
  const s = rv.subject;
  const value = multipleText(s, key);
  const med = rv.medians[key];
  const sub =
    value === "n/m"
      ? "not meaningful (denominator ≤ 0)"
      : value === DASH
        ? "not computed"
        : med !== null
          ? `peer median ${med.toFixed(1)}x`
          : "last twelve months";
  return { label, value, sub };
}

/** The fixed KPI set: Market cap, EV, EV/Sales, EV/EBITDA, Revenue, Last close. */
export function buildKpis(
  research: ProfessionalResearch,
  block: InvestorBriefBlock | null,
  market: ReportMarketData | null,
): Kpi[] {
  const rv = valuationComputed(block?.relativeValuation) ? block!.relativeValuation! : null;
  const ev = domain(research, "valuation_context")?.enterpriseValue ?? null;
  const fit = domain(research, "thesis_fit");
  const kpis: Kpi[] = [];

  // Market cap
  if (rv?.subject.marketCap != null) {
    kpis.push({
      label: "Market cap",
      value: money(rv.subject.marketCap, rv.currency ?? "USD"),
      sub: rv.subject.priceDate ? `at the close of ${day(rv.subject.priceDate)}` : null,
    });
  } else if (ev?.marketCap.value != null) {
    kpis.push({
      label: "Market cap",
      value: money(ev.marketCap.value, ev.marketCap.currency ?? "USD"),
      sub: ev.marketCap.asOf ? `as of ${day(ev.marketCap.asOf)}` : null,
    });
  } else if (fit?.sizeFit?.marketCapUsd != null) {
    kpis.push({ label: "Market cap", value: money(fit.sizeFit.marketCapUsd, "USD"), sub: null });
  } else {
    kpis.push({ label: "Market cap", value: DASH, sub: "not computed" });
  }

  // Enterprise value
  if (rv?.subject.ev != null) {
    const nd = rv.subject.netDebt;
    const sub =
      rv.subject.netDebtBasis === "no_debt_tagged"
        ? "no debt tagged; market cap − cash"
        : nd === null
          ? null
          : nd < 0
            ? `net cash ${compact(-nd)}`
            : `net debt ${compact(nd)}`;
    kpis.push({ label: "Enterprise value", value: money(rv.subject.ev, rv.currency ?? "USD"), sub });
  } else if (ev?.enterpriseValue.value != null) {
    const nd = ev.netDebt.value;
    kpis.push({
      label: "Enterprise value",
      value: money(ev.enterpriseValue.value, ev.enterpriseValue.currency ?? "USD"),
      sub: nd === null ? null : nd < 0 ? `net cash ${compact(-nd)}` : `net debt ${compact(nd)}`,
    });
  } else {
    kpis.push({ label: "Enterprise value", value: DASH, sub: "not computed" });
  }

  // Multiples: from the relative valuation; else the stored EV/EBIT (ADR-118/123).
  kpis.push(multipleKpi(rv, "ev_sales", "EV/Sales (TTM)"));
  if (rv) {
    kpis.push(multipleKpi(rv, "ev_ebitda", "EV/EBITDA (TTM)"));
  } else {
    const ttm = ev?.multiples.find((m) => m.key === "ev_to_ebit_ttm" && m.value !== null);
    const fy = ev?.multiples.find((m) => m.key === "ev_to_ebit" && m.value !== null);
    const m = ttm ?? fy;
    kpis.push(
      m
        ? { label: ttm ? "EV/EBIT (TTM)" : "EV/EBIT (FY)", value: `${m.value!.toFixed(1)}x`, sub: m.period ?? null }
        : { label: "EV/EBITDA (TTM)", value: DASH, sub: "not computed" },
    );
  }

  // Revenue: TTM from the relative valuation or the newest-period block; else the FY.
  const lp = domain(research, "financial_capacity")?.latestPeriod ?? null;
  const ttmRow = lp?.trailing.find((r) => r.key === "revenue");
  const fin = market?.financials;
  const rows = fin && fin.state === "ok" ? fin.rows : [];
  const latest = rows[rows.length - 1];
  const prior = rows[rows.length - 2];
  if (rv?.subject.revenueTtm != null) {
    const g = rv.subject.revenueGrowthPct;
    kpis.push({
      label: "Revenue (TTM)",
      value: money(rv.subject.revenueTtm, rv.currency ?? "USD", 1),
      sub: [rv.subject.periodEnd && `to ${day(rv.subject.periodEnd)}`, g !== null && `${pct(g)} YoY`].filter(Boolean).join(" · ") || null,
      tone: g === null ? null : g >= 0 ? "positive" : "negative",
    });
  } else if (ttmRow) {
    const q = lp?.yearToDate.find((r) => r.key === "revenue");
    kpis.push({
      label: "Revenue (TTM)",
      value: money(ttmRow.value, lp?.currency ?? "USD", 1),
      sub: [`to ${day(lp?.periodEnd)}`, q?.changePct != null && `YTD ${pct(q.changePct)} YoY`].filter(Boolean).join(" · "),
      tone: q?.changePct == null ? null : q.changePct >= 0 ? "positive" : "negative",
    });
  } else if (latest?.revenue != null) {
    const g = growthPct(latest.revenue, prior?.revenue);
    kpis.push({
      label: "Revenue (FY)",
      value: money(latest.revenue, fin?.currency ?? "USD", 1),
      sub: [`FY ending ${day(latest.fiscal_year_end)}`, g !== null && `${pct(g)} YoY`].filter(Boolean).join(" · "),
      tone: g === null ? null : g >= 0 ? "positive" : "negative",
    });
  } else {
    kpis.push({ label: "Revenue", value: DASH, sub: "not read" });
  }

  // Last close and the change over the loaded window.
  const p = market?.price;
  if (p && p.state === "ok" && p.last_close != null) {
    const change = p.change_pct != null && p.first_date ? `${pct(p.change_pct)} since ${day(p.first_date)}` : null;
    kpis.push({
      label: "Last close",
      value: price(p.last_close, p.currency),
      sub: [p.last_date && day(p.last_date), change].filter(Boolean).join(" · ") || null,
      tone: p.change_pct == null ? null : p.change_pct >= 0 ? "positive" : "negative",
    });
  } else {
    kpis.push({ label: "Last close", value: DASH, sub: p ? reasonWords(p.reason) : "market data not loaded" });
  }
  return kpis;
}

/* ── Relative valuation table (spec §4.4) ───────────────────────────────────────── */

const TABLE_MULTIPLES: MultipleKey[] = ["ev_sales", "ev_ebitda", "ev_ebit", "ev_fcf", "pe"];

export function buildValuationTable(rv: RelativeValuation): ValuationTable {
  const columns = [
    "Company",
    "Mkt cap",
    "EV",
    ...TABLE_MULTIPLES.map((k) => MULTIPLE_LABELS[k]),
    "Rev. growth",
    "EBIT margin",
  ];
  const footnotes: string[] = [];
  let dagger = false;
  const rowOf = (r: RelativeValuation["subject"]): ValuationTableRow => {
    const marks: string[] = [];
    if (r.netDebtBasis === "no_debt_tagged") {
      marks.push("†");
      dagger = true;
    }
    for (const f of r.flags) marks.push(flagWords(f));
    return {
      kind: r.role,
      name: r.ticker ? `${r.name} (${r.ticker})` : r.name,
      cells: [
        compact(r.marketCap),
        compact(r.ev),
        ...TABLE_MULTIPLES.map((k) => multipleText(r, k)),
        pct(r.revenueGrowthPct),
        pct(r.ebitMarginPct, 1, false),
      ],
      marks,
    };
  };
  const med = (k: (typeof TABLE_MULTIPLES)[number]) => {
    const v = rv.medians[k];
    return v === null ? DASH : `${v >= 100 ? v.toFixed(0) : v.toFixed(1)}x`;
  };
  const peersIn = Math.max(0, ...TABLE_MULTIPLES.map((k) => rv.mediansN[k] ?? 0));
  const rows: ValuationTableRow[] = [rowOf(rv.subject), ...rv.peers.map(rowOf)];
  rows.push({
    kind: "median",
    name: `Peer median${peersIn ? ` (n=${peersIn})` : ""}`,
    cells: [DASH, DASH, ...TABLE_MULTIPLES.map(med), pct(rv.medians.revenue_growth_pct), pct(rv.medians.ebit_margin_pct, 1, false)],
    marks: [],
  });
  rows.push({
    kind: "vs",
    name: `${rv.subject.ticker ?? "Company"} vs median`,
    cells: [
      DASH,
      DASH,
      ...TABLE_MULTIPLES.map((k) => pct(rv.vsMedianPct[k], 0)),
      rv.subject.revenueGrowthPct !== null && rv.medians.revenue_growth_pct !== null
        ? `${(rv.subject.revenueGrowthPct - rv.medians.revenue_growth_pct > 0 ? "+" : "")}${(rv.subject.revenueGrowthPct - rv.medians.revenue_growth_pct).toFixed(1)} pp`
        : DASH,
      rv.subject.ebitMarginPct !== null && rv.medians.ebit_margin_pct !== null
        ? `${(rv.subject.ebitMarginPct - rv.medians.ebit_margin_pct > 0 ? "+" : "")}${(rv.subject.ebitMarginPct - rv.medians.ebit_margin_pct).toFixed(1)} pp`
        : DASH,
    ],
    marks: [],
  });
  if (dagger) footnotes.push("† No debt tagged in filings; EV = market cap − cash.");
  if (peersIn < rv.minPeers) footnotes.push(`Median shown only over at least ${rv.minPeers} comparable peers.`);
  footnotes.push("n/m: not meaningful (the denominator is zero or negative).");
  const caption = [
    `${rv.currency ?? "USD"}, last twelve months from SEC filings`,
    rv.valuationDate && `prices at the close of ${day(rv.valuationDate)}`,
    "multiples computed by InvestingBuddy",
  ]
    .filter(Boolean)
    .join(" · ");
  return { columns, rows, footnotes, caption };
}

/* ── Research state (P6) ─────────────────────────────────────────────────────────── */

/** The chair's reading (shown on the report page as "Chair verdict"), when one was reached. */
function chairVerdict(report: Report): string | null {
  const chair = rec(rec(rec(report.source_summary_json)?.v3_research)?.chair);
  const label = str(chair?.label);
  if (!chair || !label) return null;
  const words = (t: string) => t.replace(/_/g, " ");
  const setup = str(chair.fundamental_setup);
  return `Research council: ${words(label)}${setup ? ` · ${words(setup)}` : ""}. A research state, not a recommendation.`;
}

/* ── The brief ───────────────────────────────────────────────────────────────────── */

export function buildInvestorBrief(
  report: Report,
  research: ProfessionalResearch,
  market: ReportMarketData | null,
  origin?: string | null,
): InvestorBrief {
  const block = research.investorBrief ?? null;
  const profile = block?.profile ?? null;
  const name = research.subject?.name ?? market?.subject.name ?? profile?.name ?? report.title;
  const ticker = research.subject?.ticker ?? market?.subject.ticker ?? profile?.ticker ?? null;
  const exchange = profile?.exchange ?? market?.subject.exchange ?? null;
  const labels = findingsByLabel(research);
  const p = market?.price;

  // --- Charts ---------------------------------------------------------------------
  const allPoints = p && p.state === "ok" ? p.points : [];
  const part = (title: string, pts: PricePoint[]): PriceChartPart => ({
    title,
    points: thin(pts),
    change: changePct(pts),
    range: pts.length ? `${day(pts[0].d)} – ${day(pts[pts.length - 1].d)}` : "",
  });
  const charts: PriceChartPart[] = allPoints.length < 2
    ? [part("Share price", [])]
    : periodAvailable(allPoints, "1y")
      ? [part("Share price — all loaded history", allPoints), part("Share price — last 12 months", periodPoints(allPoints, "1y"))]
      : [part("Share price — last 12 months or less", allPoints)];
  const pricePart = {
    charts,
    caption:
      p && p.state === "ok" && p.first_date && p.last_date
        ? `${p.currency ?? ""} ${closeWords(p)} · ${p.source ?? "end-of-day prices"}`.trim()
        : "Share price",
    unavailable: !p ? "Market data could not be loaded" : p.state === "ok" ? null : `No price series: ${reasonWords(p.reason)}`,
  };
  const fin = market?.financials;
  const rows = fin && fin.state === "ok" ? fin.rows : [];
  const finPart = {
    rows: rows.map((r) => ({
      label: `FY${r.fiscal_year_end.slice(2, 4)}`,
      revenue: r.revenue,
      netIncome: r.net_income,
    })),
    caption: `Revenue and net income, ${fin?.currency ?? "USD"} · SEC filings (10-K)`,
    unavailable: !fin ? "Market data could not be loaded" : fin.state === "ok" ? null : `No annual figures: ${reasonWords(fin.reason)}`,
  };

  // --- Narrative ------------------------------------------------------------------
  const synthesis = research.sections.find((s) => s.kind === "synthesis");
  const summarySentences =
    synthesis && synthesis.kind === "synthesis"
      ? synthesis.sentences
          .map((x) => cleanSummarySentence(x.text))
          .filter((t): t is string => t !== null)
          .slice(0, 5)
      : [];
  const summary = summarySentences.length ? clip(summarySentences.join(" "), 1100) : null;

  const fit = domain(research, "thesis_fit");
  const change = research.sections.find((s) => s.kind === "change");

  // Catalysts — the paragraph when written; else the selected findings, cleaned.
  const catalystLabels = change && change.kind === "change" ? change.catalystLabels : [];
  const CATALYST_ORDER = ["upcoming_catalysts", "growth_pipeline", "recent_external_developments"];
  const rank = (f: ProfessionalFinding) => {
    const i = CATALYST_ORDER.indexOf(f.questionKey ?? "");
    return i < 0 ? CATALYST_ORDER.length : i;
  };
  let catalystFindings = catalystLabels
    .map((l) => labels.get(l))
    .filter((f): f is ProfessionalFinding => !!f)
    .sort((a, b) => rank(a) - rank(b));
  if (catalystFindings.length === 0) {
    const growth = domain(research, "growth_and_catalysts")?.findings ?? [];
    const positive = growth.filter((f) => f.direction === "supportive" || f.direction === "positive");
    catalystFindings = positive.length ? positive : growth;
  }
  const catalystItems = selectCatalysts(catalystFindings)
    .slice(0, 4)
    .map((f) => readerText(clip(f.statement, 260)))
    .filter((t): t is string => t !== null);

  const bear = research.selfCritique?.bearCase ?? [];
  let riskFindings = bear
    .map((b) => (b.label ? labels.get(b.label) : undefined))
    .filter((f): f is ProfessionalFinding => !!f);
  if (riskFindings.length === 0) riskFindings = domain(research, "risks_and_counter_thesis")?.findings ?? [];
  const riskItems = rankRisks(riskFindings)
    .slice(0, 4)
    .map((f) => readerText(clip(f.statement, 260)))
    .filter((t): t is string => t !== null);

  const allQuestions = research.sections
    .flatMap((s) => (s.kind === "domain" ? s.openQuestions : []))
    .map((q) => q.text)
    .filter((t): t is string => !!t)
    .map((t) => readerText(t))
    .filter((t): t is string => t !== null);
  const openQuestions = companyQuestions(allQuestions, name, ticker).slice(0, 3).map((t) => clip(t, 280));

  // --- Research state -----------------------------------------------------------
  const v = research.verdict;
  const verdict = v ? `${v.recommendation}${v.meaning ? ` — ${v.meaning}` : ""}` : chairVerdict(report);
  const peersIn = valuationComputed(block?.relativeValuation) ? block!.relativeValuation!.peers.length : 0;
  const verified = block?.competitors.rows.length ?? 0;
  const detailParts = [
    labels.size ? `${labels.size} cited findings from the company's filings and other sources` : null,
    verified ? `${verified} competitor${verified === 1 ? "" : "s"} verified` : null,
    peersIn ? `${peersIn} peer${peersIn === 1 ? "" : "s"} valued` : null,
  ].filter(Boolean);
  const detail = detailParts.length ? `${detailParts.join("; ")}.` : null;

  // --- Location and sector ------------------------------------------------------
  const location = profile
    ? [profile.city, profile.stateOrCountry, profile.country].filter(Boolean).join(", ") || null
    : null;
  const sector = profile?.sicTitle
    ? `${profile.sicTitle}${profile.sicCode ? ` (SIC ${profile.sicCode})` : ""}`
    : null;

  const rvAll = block?.relativeValuation ?? null;
  const rv = valuationComputed(rvAll) ? rvAll : null;
  const reportUrl = `${(origin ?? "").replace(/\/$/, "")}/research/reports/${report.id}`;

  return {
    name,
    ticker,
    exchange,
    reportId: report.id,
    reportUrl,
    reportDate: report.created_at ?? null,
    reviewStatus: report.review_status ?? report.status ?? null,
    location,
    sector,
    fromDiscovery: fit?.thesis?.text ? readerText(fit.thesis.text) : null,
    kpis: buildKpis(research, block, market),
    price: pricePart,
    financials: finPart,
    priceRisk: riskAvailable(market?.risk)
      ? { table: buildRiskTable(market!.risk!, p?.currency ?? null), unavailable: null }
      : { table: null, unavailable: market ? riskUnavailableWords(market.risk) : "market data could not be loaded" },
    company: block?.narratives.company?.text ?? null,
    summary,
    latestPeriod: (() => {
      const lp = domain(research, "financial_capacity")?.latestPeriod ?? null;
      return lp ? latestPeriodSentence(lp) : null;
    })(),
    competition: {
      text: block?.narratives.competition?.text ?? null,
      names: (block?.competitors.rows ?? []).map((r) => (r.ticker ? `${r.name} (${r.ticker})` : r.name)),
    },
    valuation: {
      table: rv ? buildValuationTable(rv) : null,
      text: block?.narratives.valuation?.text ?? (rvAll && !rv ? rvAll.note : null),
      scatter: rv ? scatterPoints(rv) : [],
    },
    catalysts: { text: block?.narratives.catalysts?.text ?? null, items: catalystItems },
    risks: { text: block?.narratives.risks?.text ?? null, items: riskItems },
    openQuestions,
    researchState: { verdict, detail },
    footnote:
      `Every statement in this brief is cited, finding by finding, in the online report. Prices: ${p?.source ?? "end-of-day prices"}; filings: SEC EDGAR. Generated from the report of ${day(report.created_at ?? null)}.`,
    disclaimer:
      research.disclaimer ??
      "Internal research draft. Not investment advice and not a recommendation. Human review required.",
  };
}

