/**
 * V3.23 — reading the report's investor-brief block (ADR-133).
 *
 * WHERE THE KEYS COME FROM (producer → this reader, key for key)
 * ==============================================================
 *   app/services/pipeline/investor_brief → professional_research.investor_brief
 *     {version, built_at, state?, error?, flags {competitors, relative_valuation, narrative},
 *      profile null | {name, ticker, cik, exchange, city, state_or_country, country,
 *                      incorporation, sic_code, sic_title, fiscal_year_end, source_url},
 *      narratives {company, competition, valuation, catalysts, risks} of
 *                 null | {text, sentences[] of {text, labels[]}, author, refused[]},
 *      facts[] of {label "F901"…, text, source_url, kind} — platform facts (profile, peers,
 *                 multiples) that narrative sentences may cite; not findings,
 *      competitors {rows[] of {name (display-cased), sec_name, ticker, cik, origin, evidence,
 *                              sic_code, in_valuation, valuation_note?},
 *                   excluded[] of {name, reason}, passage_source_url},
 *      relative_valuation null | {state?, valuation_date, currency, subject Row, peers Row[],
 *                                 medians {...}, medians_n {...}, vs_median_pct {...},
 *                                 min_peers, note},
 *      selection {catalysts[], risks[], dropped[] of {label, reason}}}
 *
 * The spec is docs/v3.23-investor-brief-spec.md §5. Unknown JSON in, typed or null out;
 * a field of the wrong type is dropped, never trusted. Never throws.
 */

const isRecord = (v: unknown): v is Record<string, unknown> =>
  typeof v === "object" && v !== null && !Array.isArray(v);
const str = (v: unknown): string | null => (typeof v === "string" && v.trim() ? v.trim() : null);
const num = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) ? v : null);
const strings = (v: unknown): string[] =>
  Array.isArray(v) ? v.map(str).filter((s): s is string => s !== null) : [];
const records = (v: unknown): Record<string, unknown>[] => (Array.isArray(v) ? v.filter(isRecord) : []);

export const MULTIPLE_KEYS = ["ev_sales", "ev_ebitda", "ev_ebit", "ev_fcf", "pe"] as const;
export type MultipleKey = (typeof MULTIPLE_KEYS)[number];
export const MEDIAN_KEYS = [
  ...MULTIPLE_KEYS,
  "revenue_growth_pct",
  "ebitda_margin_pct",
  "ebit_margin_pct",
] as const;
export type MedianKey = (typeof MEDIAN_KEYS)[number];

export const MULTIPLE_LABELS: Record<MultipleKey, string> = {
  ev_sales: "EV/Sales",
  ev_ebitda: "EV/EBITDA",
  ev_ebit: "EV/EBIT",
  ev_fcf: "EV/FCF",
  pe: "P/E",
};

export type BriefSentence = { text: string; labels: string[] };
export type BriefNarrative = {
  /** The plain paragraph, no labels (what the PDF prints). */
  text: string;
  /** The same paragraph sentence by sentence, with the findings each rests on. */
  sentences: BriefSentence[];
  author: string | null;
  refused: string[];
};
export type NarrativeKey = "company" | "competition" | "valuation" | "catalysts" | "risks";

export type BriefProfile = {
  name: string | null;
  ticker: string | null;
  cik: string | null;
  exchange: string | null;
  city: string | null;
  stateOrCountry: string | null;
  country: string | null;
  incorporation: string | null;
  sicCode: string | null;
  sicTitle: string | null;
  sourceUrl: string | null;
};

export type CompetitorRow = {
  name: string;
  /** The SEC's raw registrant name; `name` is the display-cased form. */
  secName: string | null;
  /** Why the SEC figures for this peer could not be read, when they could not. */
  valuationNote: string | null;
  ticker: string | null;
  cik: string | null;
  origin: string | null;
  evidence: string | null;
  sicCode: string | null;
  inValuation: boolean;
};

export type ValuationRow = {
  name: string;
  ticker: string | null;
  role: "subject" | "peer";
  price: number | null;
  priceDate: string | null;
  marketCap: number | null;
  netDebt: number | null;
  netDebtBasis: string | null;
  ev: number | null;
  revenueTtm: number | null;
  ebitdaTtm: number | null;
  ebitTtm: number | null;
  fcfTtm: number | null;
  netIncomeTtm: number | null;
  periodEnd: string | null;
  revenueGrowthPct: number | null;
  ebitdaMarginPct: number | null;
  ebitMarginPct: number | null;
  multiples: Record<MultipleKey, number | null>;
  notMeaningful: string[];
  flags: string[];
  sources: string[];
};

export type RelativeValuation = {
  /** null or "ok" when computed; e.g. "no_subject_market_cap" when no table can be built. */
  state: string | null;
  valuationDate: string | null;
  currency: string | null;
  subject: ValuationRow;
  peers: ValuationRow[];
  medians: Record<MedianKey, number | null>;
  mediansN: Record<MedianKey, number>;
  vsMedianPct: Record<MedianKey, number | null>;
  minPeers: number;
  note: string | null;
};

/** A platform fact a narrative sentence may cite (labels F901 and up). Not a finding. */
export type BriefFact = {
  label: string;
  text: string;
  sourceUrl: string | null;
  kind: string | null;
};

export type InvestorBriefBlock = {
  version: string | null;
  builtAt: string | null;
  state: "building" | "ready" | "failed" | null;
  error: string | null;
  profile: BriefProfile | null;
  narratives: Record<NarrativeKey, BriefNarrative | null>;
  competitors: { rows: CompetitorRow[]; excluded: { name: string; reason: string | null }[]; passageUrl: string | null };
  relativeValuation: RelativeValuation | null;
  facts: BriefFact[];
  selection: { catalysts: string[]; risks: string[]; dropped: { label: string; reason: string | null }[] };
};

/** Finding-label groups as the producer writes them: [F1], [F1, F2], (F3), [F4; F5]. */
const LABEL_GROUP_RE = /\s*[[(]\s*F\d{1,4}(?:\s*[,;/&]\s*F\d{1,4})*\s*[\])]/g;

/** The text without any finding-label group. Used on everything the PDF prints (P1). */
export function stripLabels(text: string): string {
  return text
    .replace(LABEL_GROUP_RE, "")
    .replace(/\s+([.,;:!?])/g, "$1")
    .replace(/\s{2,}/g, " ")
    .trim();
}

function readNarrative(v: unknown): BriefNarrative | null {
  if (!isRecord(v)) return null;
  const sentences = records(v.sentences)
    .map((s) => {
      const text = str(s.text);
      return text ? { text: stripLabels(text), labels: strings(s.labels) } : null;
    })
    .filter((s): s is BriefSentence => s !== null);
  const text = str(v.text) ?? (sentences.length ? sentences.map((s) => s.text).join(" ") : null);
  if (!text) return null;
  return {
    text: stripLabels(text),
    sentences,
    author: str(v.author),
    refused: records(v.refused)
      .map((r) => str(r.reason))
      .filter((r): r is string => r !== null),
  };
}

function readProfile(v: unknown): BriefProfile | null {
  if (!isRecord(v)) return null;
  const p: BriefProfile = {
    name: str(v.name),
    ticker: str(v.ticker),
    cik: str(v.cik),
    exchange: str(v.exchange),
    city: str(v.city),
    stateOrCountry: str(v.state_or_country),
    country: str(v.country),
    incorporation: str(v.incorporation),
    sicCode: str(v.sic_code),
    sicTitle: str(v.sic_title),
    sourceUrl: str(v.source_url),
  };
  return Object.values(p).some((x) => x !== null) ? p : null;
}

function readRow(v: unknown, fallbackRole: "subject" | "peer"): ValuationRow | null {
  if (!isRecord(v)) return null;
  const name = str(v.name) ?? str(v.ticker);
  if (!name) return null;
  const multiples = Object.fromEntries(MULTIPLE_KEYS.map((k) => [k, num(v[k])])) as Record<MultipleKey, number | null>;
  const role = v.role === "subject" || v.role === "peer" ? v.role : fallbackRole;
  return {
    name,
    ticker: str(v.ticker),
    role,
    price: num(v.price),
    priceDate: str(v.price_date),
    marketCap: num(v.market_cap),
    netDebt: num(v.net_debt),
    netDebtBasis: str(v.net_debt_basis),
    ev: num(v.ev),
    revenueTtm: num(v.revenue_ttm),
    ebitdaTtm: num(v.ebitda_ttm),
    ebitTtm: num(v.ebit_ttm),
    fcfTtm: num(v.fcf_ttm),
    netIncomeTtm: num(v.net_income_ttm),
    periodEnd: str(v.period_end),
    revenueGrowthPct: num(v.revenue_growth_pct),
    ebitdaMarginPct: num(v.ebitda_margin_pct),
    ebitMarginPct: num(v.ebit_margin_pct),
    multiples,
    notMeaningful: strings(v.not_meaningful),
    flags: strings(v.flags),
    sources: strings(v.sources).filter((u) => /^https:\/\//.test(u)),
  };
}

function keyed<T>(v: unknown, read: (x: unknown) => T, empty: T): Record<MedianKey, T> {
  const r = isRecord(v) ? v : {};
  return Object.fromEntries(MEDIAN_KEYS.map((k) => [k, k in r ? read(r[k]) : empty])) as Record<MedianKey, T>;
}

function readRelativeValuation(v: unknown): RelativeValuation | null {
  if (!isRecord(v)) return null;
  const subject = readRow(v.subject, "subject");
  if (!subject) return null;
  return {
    state: str(v.state),
    valuationDate: str(v.valuation_date),
    currency: str(v.currency),
    subject: { ...subject, role: "subject" },
    peers: records(v.peers)
      .map((r) => readRow(r, "peer"))
      .filter((r): r is ValuationRow => r !== null)
      .map((r) => ({ ...r, role: "peer" as const })),
    medians: keyed(v.medians, num, null),
    mediansN: keyed(v.medians_n, (x) => num(x) ?? 0, 0),
    vsMedianPct: keyed(v.vs_median_pct, num, null),
    minPeers: num(v.min_peers) ?? 3,
    note: str(v.note),
  };
}

/** The block, or null when the report carries none. Never throws. */
export function readInvestorBriefBlock(raw: unknown): InvestorBriefBlock | null {
  try {
    if (!isRecord(raw)) return null;
    const n = isRecord(raw.narratives) ? raw.narratives : {};
    const c = isRecord(raw.competitors) ? raw.competitors : {};
    const sel = isRecord(raw.selection) ? raw.selection : {};
    const state = raw.state === "building" || raw.state === "ready" || raw.state === "failed" ? raw.state : null;
    return {
      version: str(raw.version),
      builtAt: str(raw.built_at),
      state,
      error: str(raw.error),
      profile: readProfile(raw.profile),
      narratives: {
        company: readNarrative(n.company),
        competition: readNarrative(n.competition),
        valuation: readNarrative(n.valuation),
        catalysts: readNarrative(n.catalysts),
        risks: readNarrative(n.risks),
      },
      competitors: {
        rows: records(c.rows)
          .map((r): CompetitorRow | null => {
            const name = str(r.name);
            return name
              ? {
                  name,
                  secName: str(r.sec_name),
                  valuationNote: str(r.valuation_note),
                  ticker: str(r.ticker),
                  cik: str(r.cik),
                  origin: str(r.origin),
                  evidence: str(r.evidence),
                  sicCode: str(r.sic_code),
                  inValuation: r.in_valuation === true,
                }
              : null;
          })
          .filter((r): r is CompetitorRow => r !== null),
        excluded: records(c.excluded)
          .map((r) => ({ name: str(r.name) ?? "", reason: str(r.reason) }))
          .filter((r) => r.name !== ""),
        passageUrl: str(c.passage_source_url),
      },
      relativeValuation: readRelativeValuation(raw.relative_valuation),
      facts: records(raw.facts)
        .map((f): BriefFact | null => {
          const label = str(f.label);
          const text = str(f.text);
          if (!label || !text) return null;
          const url = str(f.source_url);
          return { label, text, sourceUrl: url && /^https:\/\//.test(url) ? url : null, kind: str(f.kind) };
        })
        .filter((f): f is BriefFact => f !== null),
      selection: {
        catalysts: strings(sel.catalysts),
        risks: strings(sel.risks),
        dropped: records(sel.dropped)
          .map((r) => ({ label: str(r.label) ?? "", reason: str(r.reason) }))
          .filter((r) => r.label !== ""),
      },
    };
  } catch {
    return null;
  }
}

/**
 * True when the relative valuation carries a table to show (not e.g. "no_subject_market_cap").
 * The API writes "computed" for a built table (investor_brief.py); null, "ok" and "ready"
 * are accepted for blocks written before that.
 */
export function valuationComputed(rv: RelativeValuation | null | undefined): boolean {
  return !!rv && (rv.state === null || rv.state === "computed" || rv.state === "ok" || rv.state === "ready");
}

/** Platform-fact labels (F901 and up): cited by the brief's paragraphs, not findings. */
export function isFactLabel(label: string, facts: BriefFact[]): boolean {
  if (facts.some((f) => f.label === label)) return true;
  const m = /^F(\d+)$/.exec(label);
  return !!m && Number(m[1]) >= 901;
}

/** The block off a report's `source_summary_json` (v3_research.professional_research). */
export function investorBriefFromSourceSummary(sourceSummary: unknown): InvestorBriefBlock | null {
  if (!isRecord(sourceSummary)) return null;
  const v3 = sourceSummary.v3_research;
  if (!isRecord(v3)) return null;
  const pr = v3.professional_research;
  return isRecord(pr) ? readInvestorBriefBlock(pr.investor_brief) : null;
}

export const ORIGIN_WORDS: Record<string, string> = {
  issuer_named: "named by the company in its 10-K",
  model_recall_verified: "model-suggested, verified by SEC listing and industry code",
  same_sic: "same SEC industry code",
};

export const FLAG_WORDS: Record<string, string> = {
  stale_price: "older close",
  size_outlier: "size outside the comparable band",
  conglomerate: "much larger group",
};

/** "outlier:ev_ebitda" → "EV/EBITDA outlier"; known flags in words; others as given. */
export function flagWords(flag: string): string {
  if (flag.startsWith("outlier:")) {
    const k = flag.slice(8) as MultipleKey;
    return `${MULTIPLE_LABELS[k] ?? k} outlier`;
  }
  return FLAG_WORDS[flag] ?? flag.replace(/_/g, " ");
}

/** The multiple as "12.3x", "n/m" when not meaningful, "—" when absent. */
export function multipleText(row: ValuationRow, key: MultipleKey): string {
  if (row.notMeaningful.includes(key)) return "n/m";
  const v = row.multiples[key];
  if (v === null) return "—";
  return `${v >= 100 ? v.toFixed(0) : v.toFixed(1)}x`;
}

/** Scatter points: EV/Sales against revenue growth, for every row that has both. */
export function scatterPoints(rv: RelativeValuation): { name: string; x: number; y: number; subject: boolean }[] {
  return [rv.subject, ...rv.peers]
    .filter((r) => r.multiples.ev_sales !== null && r.revenueGrowthPct !== null && !r.notMeaningful.includes("ev_sales"))
    .map((r) => ({
      name: r.ticker ?? r.name,
      x: r.revenueGrowthPct as number,
      y: r.multiples.ev_sales as number,
      subject: r.role === "subject",
    }));
}
