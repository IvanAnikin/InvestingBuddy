// Zero-dependency mock backend for Playwright e2e.
//
// The Next.js report pages fetch data server-side (SSR) from
// BACKEND_API_BASE_URL, which Playwright's page.route() cannot intercept.
// During e2e the dev server is pointed at this local mock (see
// playwright.config.ts) so pages such as /admin/reports/[id] render with
// deterministic, offline data. It never contacts staging or any live provider.

import { createServer } from "node:http";
import { randomUUID } from "node:crypto";
import { readFileSync } from "node:fs";
import { APPROVED_REPORT_ID, handleMe } from "./simulated-fixtures.mjs";
import {
  V319_INTENT,
  V319_RUN_ID,
  V319_STAGE,
  V319_THESIS,
  v319Candidates,
} from "./v319-fixtures.mjs";
import {
  W6B_INTENT,
  W6B_OUTAGE_INTENT,
  W6B_OUTAGE_RUN_ID,
  W6B_OUTAGE_THESIS,
  W6B_RUN_ID,
  W6B_RUNS,
  W6B_THESIS,
  w6bCandidates,
} from "./w6b-fixtures.mjs";
import {
  BIO_OPEN_DISCOVERY_SOURCES,
  PROVENANCE_RUNS,
  provenanceRun,
} from "./provenance-fixtures.mjs";
import {
  W8B_INTENT,
  W8B_REPORT_ID,
  W8B_RUN_ID,
  W8B_RUNS,
  W8B_THESIS,
  applyW8bWebEvidence,
  w8bCandidates,
  w8bCouncilReview,
} from "./w8b-fixtures.mjs";
import {
  WR_EMPTY_ID,
  WR_JOB_ID,
  WR_RUN_ID,
  WR_SCHEMA_MISSING_ID,
  webResearchEmptyAudit,
  webResearchJobAudit,
  webResearchRunAudit,
} from "./web-research-audit-fixtures.mjs";

const PORT = Number(process.env.PORT ?? 8799);

/** URL prefix under which the offline GitHub OAuth stand-in is served. */
const MOCK_GITHUB_PREFIX = "/__mock_github__";

// Rich markdown used to exercise the rendered markdown preview: heading, list,
// blockquote (disclaimer), bold text, table and inline code.
// Company ids are declared up here because the report fixtures below stamp
// them: which company a report belongs to is what makes "current research"
// answerable at all.
const IBTEST_COMPANY_ID = "00000000-0000-0000-0000-0000000000b1";
const IBTWO_COMPANY_ID = "00000000-0000-0000-0000-0000000000b2";

const REPORT_MARKDOWN = [
  "# InvestingBuddy Test Company — Internal Draft",
  "",
  "> **Disclaimer:** Internal admin draft. Not investment advice. No BUY/SELL/HOLD/WATCH.",
  "",
  "## Executive Summary",
  "",
  "This is an **internal** draft produced by the analysis council.",
  "",
  "- First key research point",
  "- Second key research point",
  "- Third key research point",
  "",
  "## Financial Snapshot",
  "",
  "| Metric | Value |",
  "| --- | --- |",
  "| Revenue | reported |",
  "| Currency | USD |",
  "",
  "Some `inline_code_label` appears here.",
  "",
  "## Risk Analysis",
  "",
  "1. Business risk",
  "2. Market risk",
  "",
  "## News & Catalyst Discovery",
  "",
  "> **INTERNAL RESEARCH ONLY.** Catalyst labels are model-derived (T6_model_estimate), not sourced facts. No valuation conclusion or trading action is produced. Human review is required.",
  "",
  "- **Coverage status:** `adequate`",
  "- **Lookback window:** 90 days",
  "- **Total catalyst events:** 3",
  "- **Direction mix:** positive 1 / negative 1 / mixed 0 / neutral 1 / unknown 0",
  "",
  "## Recent Catalyst Events",
  "",
  "| Date | Tier | Source | Category | Direction | Strength | Headline | Link |",
  "|---|---|---|---|---|---|---|---|",
  "| 2026-06-30 | T2_regulator_or_gov | SEC EDGAR | earnings | neutral | medium | SEC 8-K filing — IBT — 2026-07-01 | [source](https://www.sec.gov/Archives/edgar/data/320193/000032019326000075/aapl-8k-current-report-results-of-operations-and-financial-condition.htm) |",
  "| 2026-06-28 | T1_primary_filing | IBT newsroom | product | neutral | medium | IBT press release — new product line | [source](https://www.example.com/newsroom/2026/06/ibt-announces-new-product-line/) |",
  "| 2026-06-20 | T5_api_aggregator | Aggregator | product | positive | low | Company launches new product line | [source](https://news.example.com/a) |",
  "",
  "## Company News Sources",
  "",
  "- **Company website:** https://www.example.com",
  "- **Investor relations:** https://investor.example.com",
  "- **Newsroom:** https://www.example.com/newsroom/",
  "- **Press-release feed:** https://www.example.com/newsroom/rss-feed.rss",
  "- **Exchange profile (T3 hint, not a regulator):** https://www.nasdaq.com/market-activity/stocks/ibt",
  "- **Discovery confidence:** 0.95",
  "- **Press-release feed status:** `feed_discovered_with_items` (items seen 8, used 1)",
  "",
  "| Source Type | Tier | Verification | Confidence | URL |",
  "|---|---|---|---|---|",
  "| company_homepage | T1_primary_filing | curated_verified_registry | 0.95 | [source](https://www.example.com) |",
  "| press_release_feed | T1_primary_filing | curated_verified_registry | 0.95 | [source](https://www.example.com/newsroom/rss-feed.rss) |",
  "",
  "> Company press-release feed at https://www.example.com/newsroom/rss-feed.rss contributed 1 event(s).",
  "",
  "## SEC Filing Events",
  "",
  "| Form | Filing Date | Report Date | Items | Category | Initial Direction | Filing |",
  "|---|---|---|---|---|---|---|",
  "| 8-K | 2026-07-01 | 2026-06-30 | 2.02, 9.01 | earnings | neutral | [source](https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK=0000320193&type=8-K) |",
  "",
  "## Industry Context News",
  "",
  "> Industry context may be relevant but is NOT company-specific evidence. Sector news is never treated as a direct company catalyst.",
  "",
  "| Date | Tier | Source | Category | Relevance | Headline | Link |",
  "|---|---|---|---|---|---|---|",
  "| 2026-06-25 | T4_quality_media | Reuters | macro_sector | medium | Consumer electronics supply chain faces new tariffs | [source](https://www.reuters.com/technology/consumer-electronics-supply-chain-tariffs-2026-06-25-industry-context-article-long-slug) |",
  "",
  "## Catalyst Evidence Quality",
  "",
  "- **Primary/regulator-confirmed (T1/T2):** 1 event(s)",
  "- **Aggregator-only (T5):** 1 event(s)",
  "- **Model-derived:** every catalyst label is T6_model_estimate and requires human review.",
  "",
  "## Catalyst Gaps / Next Research Tasks",
  "",
  "- Review full 8-K exhibits and item bodies.",
  "- Verify company press-release / IR source.",
  "- Obtain a primary source for aggregator-only news items.",
  "",
].join("\n");

// Phase 28A.2 — a realistic structured report_content, matching the shape the
// backend final-report generator produces. Values are honest (no BUY/SELL/HOLD/
// WATCH, no price target / fair value / upside). withCouncil adds the compact
// llm_council_analysis section.
function sampleReportContent({ withCouncil }) {
  const rc = {
    admin_disclaimer: {
      type: "admin_disclaimer",
      content: "INTERNAL ADMIN DRAFT ONLY. NOT INVESTMENT ADVICE.",
    },
    executive_summary: {
      type: "executive_summary",
      company_name: "InvestingBuddy Test Company",
      ticker: "IBTEST",
      overall_score: null,
      internal_status: "research_incomplete",
      committee_note: {
        value:
          "INTERNAL COMMITTEE DRAFT — InvestingBuddy Test Company (IBTEST). Provisional status: 'research_incomplete'. Source quality: strong. Human review required. This is not an investment recommendation.",
        provenance: "model_interpretation",
      },
      score_note: { value: "Scorecard not available.", provenance: "missing_data" },
    },
    company_identity: {
      type: "company_identity",
      legal_name: { value: "InvestingBuddy Test Company", provenance: "sourced_fact" },
      ticker: { value: "IBTEST", provenance: "sourced_fact" },
      exchange: { value: "Nasdaq", provenance: "sourced_fact" },
      isin: { value: null, provenance: "missing_data" },
      lei: { value: "HWUPKR0MPOU8FGXBT394", provenance: "sourced_fact" },
      sector: { value: "Information Technology", provenance: "sourced_fact" },
    },
    // Phase 29B.1 — sections with `available: false` + an OBJECT `note` envelope.
    // These reproduce the "[object Object]" render bug: the readable renderer
    // must unwrap the note's value, never String(note).
    discovery_rationale: {
      type: "discovery_rationale",
      available: false,
      note: {
        value: "No screening candidate linked to this report.",
        provenance: "missing_data",
      },
      human_review_required: true,
    },
    internal_scorecard: {
      type: "internal_scorecard",
      available: false,
      note: {
        value: "Scorecard not available — run scoring workflow.",
        provenance: "missing_data",
      },
      human_review_required: true,
    },
    data_availability_summary: {
      type: "data_availability_summary",
      source_tier: "T2_regulator_or_gov",
      is_mock: false,
      available_count: 6,
      missing_financial_fields_count: 3,
      warnings_count: 1,
    },
    financial_snapshot: {
      type: "financial_snapshot",
      source_tier: "T2_regulator_or_gov",
      latest_close: { value: 190.5, currency: "USD", provenance: "sourced_fact", as_of: "2026-07-24" },
      fundamentals_note: {
        value: "Fundamentals not available. Run with EODHD provider or add T1 filings.",
        provenance: "missing_data",
      },
    },
    // The committee chair's own section, which the reader-facing report leads
    // with. Its `provisional_internal_status` is a research-queue label and
    // must never render as an investment rating.
    committee_chair_summary: {
      type: "committee_chair_summary",
      available: true,
      committee_summary: {
        value:
          "The annual financial picture is well evidenced and the interim period is kept separate from it. Business quality is partly established: the manufacturing model and channel mix are visible, customer concentration is not. The case cannot be taken further until the growth decomposition and the post-interim leverage position are sourced.",
        provenance: "model_interpretation",
      },
      bull_bear_balance: {
        value: "insufficient_data",
        provenance: "model_interpretation",
      },
      provisional_internal_status: {
        value: "requires_more_evidence",
        provenance: "model_interpretation",
        note: "Research queue label only — not a public investment recommendation.",
      },
      // Assembled deterministically from the bear case's key unknowns and the
      // bull case's missing evidence, which is why it is record-shaped on live
      // reports. It is NOT the source of the reader-facing open questions when
      // a council ran.
      primary_open_questions: {
        value: [
          "Blocking gap: Required field missing: identity.sector_classification",
          "Valuation blocked: 1 inputs missing (financials.ebitda).",
        ],
        provenance: "model_interpretation",
      },
      research_next_steps: {
        value: [
          "Source the volume/price/mix decomposition from the segment note.",
          "Retrieve the interim balance sheet to compute post-period leverage.",
        ],
        provenance: "model_interpretation",
      },
      human_review_required: true,
    },
    bull_case: {
      type: "bull_case",
      available: true,
      positive_thesis_points: {
        value: [
          "Revenue grew in each of the last five reported annual periods, on the issuer's own multi-year table.",
          "The group operating margin held in FY2025 despite input-cost pressure named in the annual report.",
          "In-house manufacturing is linked in the filing to the gross-margin level.",
        ],
        provenance: "model_interpretation",
      },
      potential_tailwinds: {
        value: ["Owned retail is the largest and fastest-growing channel in the segment table."],
        provenance: "model_interpretation",
      },
      assumptions: {
        value: ["That the FY2025 channel mix persists into the current year."],
        provenance: "assumption",
      },
      confidence_level: { value: "medium", provenance: "model_interpretation" },
    },
    bear_case: {
      type: "bear_case",
      available: true,
      negative_thesis_points: {
        value: [
          "Nothing retrieved separates volume, price and mix, so the growth driver is unestablished.",
          "The segment margin series is not comparable across the period.",
        ],
        provenance: "model_interpretation",
      },
      potential_headwinds: {
        value: ["Input-cost pressure is named in the annual report and not quantified."],
        provenance: "model_interpretation",
      },
      key_unknowns: {
        value: [
          "Post-interim leverage, which the retrieved statements do not support.",
          // The deterministic layer writes machine RECORD entries into this
          // slot — on live reports six of seven key_unknowns look exactly like
          // this. A bear case is an argument, so these belong under research
          // confidence, and the fixture carries them to prove they go there.
          "Blocking gap: Required field missing: identity.isin",
          "Legal entity verification not complete: identity.lei absent.",
        ],
        provenance: "missing_data",
      },
      confidence_level: { value: "low", provenance: "model_interpretation" },
    },
    risk_analysis: {
      type: "risk_analysis",
      available: true,
      business_risks: {
        value: [
          "Channel mix is concentrated in owned retail, which carries fixed operating cost.",
        ],
        provenance: "model_interpretation",
      },
      financial_risks: {
        value: ["Leverage after the current-period cash movements is unestablished."],
        provenance: "model_interpretation",
      },
      market_risks: {
        value: ["Discretionary demand is cyclical in the issuer's stated end markets."],
        provenance: "model_interpretation",
      },
      // These two are NOT risks to the business. The reader-facing report has
      // to file them under research confidence, and this fixture is what
      // proves it does.
      data_quality_risks: {
        value: ["EBITDA is not available from the statements retrieved."],
        provenance: "sourced_fact",
      },
      source_quality_risks: {
        value: ["Catalyst coverage rests on the issuer's own channel alone."],
        provenance: "sourced_fact",
      },
      risk_summary_text: {
        value:
          "Business risk is concentrated in channel mix and discretionary demand; the financial risk that matters is unmeasured rather than adverse.",
        provenance: "model_interpretation",
      },
    },
    valuation_readiness: {
      type: "valuation_readiness",
      disclaimer:
        "Valuation readiness check only. No valuation estimates or return projections are produced here.",
      readiness: { value: "partial", provenance: "sourced_fact" },
      available_inputs: { value: ["price_history.latest_close"], provenance: "sourced_fact" },
      missing_inputs: { value: ["financials.ebitda"], provenance: "sourced_fact" },
    },
    missing_information: {
      type: "missing_information",
      total_missing_items: 3,
      missing_items: {
        value: [
          { field: "fundamentals.ebitda_mln", source: "company_snapshot" },
          { field: "identity.isin", source: "company_snapshot" },
          { field: "profile.website", source: "company_snapshot" },
        ],
      },
    },
    news_catalyst_discovery: {
      type: "news_catalyst_discovery",
      available: true,
      coverage_status: "adequate",
      lookback_days: 90,
      // The EVENT is sourced; category / direction / strength / materiality are
      // model-derived labels. The reader-facing report must show that
      // difference, so the fixture carries both on the same row.
      recent_events: {
        value: [
          {
            event_date: "2026-08-12",
            headline: "Issuer publishes interim report for the first half of 2026",
            source_name: "Issuer newsroom",
            source_url: "https://example-issuer.test/disclosures/h1-2026",
            source_tier: "T1_primary_filing",
            catalyst_category: "financial_results",
            catalyst_direction: "neutral",
            catalyst_strength: "moderate",
            materiality: "decision_relevant",
            materiality_reason: "Reports the current-period figures directly",
            model_label_tier: "T6_model_estimate",
          },
          {
            event_date: "2026-06-30",
            headline: "Issuer opens a distribution centre in the Nordic region",
            source_name: "Issuer newsroom",
            source_url: "https://example-issuer.test/news/distribution-centre",
            source_tier: "T1_primary_filing",
            catalyst_category: "operations",
            catalyst_direction: "positive",
            catalyst_strength: "low",
            materiality: "contextual",
            materiality_reason: "Capacity change with no disclosed financial effect",
            model_label_tier: "T6_model_estimate",
          },
        ],
        provenance: "sourced_fact",
      },
      sec_filing_events: { value: [], provenance: "sourced_fact" },
      disclaimer:
        "Catalyst categories/directions/strengths are model-derived (T6_model_estimate), not sourced facts. No valuation conclusion or trading action is produced. Human review is required.",
    },
    human_review_checklist: [
      {
        item: "Safety gate passed: no prohibited investment recommendation language detected",
        required: true,
        completed: true,
        note: null,
      },
      {
        item: "Schema validation passed: report structure conforms to real-asset schema",
        required: false,
        completed: true,
        note: null,
      },
      {
        // Phase 29B.1 — only T5/T6 evidence present → must NOT be marked done.
        item: "Data quality: T1/T2 sources present (not mock/T5/T6 only)",
        required: true,
        completed: false,
        note: "Only T5/T6 or metadata-only evidence present — no T1/T2 primary/regulator source backs a claim yet. Primary source validation required.",
      },
    ],
    source_citation_appendix: {
      type: "source_citation_appendix",
      sources: {
        value: [
          {
            source_type: "sec_filing",
            source_tier: "T2_regulator_or_gov",
            title: "IBTEST 10-K FY2025",
            url: "https://www.sec.gov/cgi-bin/browse-edgar",
            source_quote: "Total net sales were reported.",
          },
        ],
        total: 1,
      },
      citations: { value: [], total: 0 },
    },
    workflow_status: {
      type: "workflow_status",
      schema_valid: true,
      human_review_required: true,
      final_report_version: "16.0.0",
    },
  };
  if (withCouncil) {
    rc.llm_council_analysis = {
      type: "llm_council_analysis",
      council_version: "v1",
      llm_used: true,
      provider: "fake",
      model: "fake-council-model",
      evidence_pack_version: "v1",
      evidence_item_count: 4,
      agents_completed: 8,
      committee_label: "requires_more_evidence",
    };
  }
  return rc;
}

// Phase 31 — an OFF-by-default INTERNAL RESEARCH MEMO block (report_content
// .research_memo). A deterministic synthesis of the already-assembled sections:
// nested sub-blocks of {value, provenance} leaves, a prominent "what is missing"
// block, a couple of cited claims, and a `disallowed_outputs` notice. It never
// produces a recommendation/valuation — the forbidden terms appear ONLY inside
// the negated disallowed_outputs notice. Legacy reports simply omit this key.
function sampleResearchMemo() {
  return {
    type: "research_memo",
    header: {
      value:
        "INTERNAL ADMIN DRAFT ONLY. NOT INVESTMENT ADVICE. NOT A PUBLIC RECOMMENDATION. All sections are AI-generated internal research notes. Human review is required before any action.",
      provenance: "static_system_text",
    },
    company_identity: {
      legal_name: {
        value: "InvestingBuddy Test Company",
        source: "gleif",
        provenance: "sourced_fact",
      },
      ticker: { value: "IBTEST", provenance: "sourced_fact" },
      exchange: { value: "Nasdaq", provenance: "sourced_fact" },
      sector: { value: "Information Technology", provenance: "sourced_fact" },
      reporting_currency: { value: "USD", provenance: "sourced_fact" },
      isin: { value: null, provenance: "missing_data" },
      lei: { value: "HWUPKR0MPOU8FGXBT394", provenance: "sourced_fact" },
      source_tier: "T2_regulator_or_gov",
      is_mock: false,
    },
    why_surfaced: {
      available: false,
      note: {
        value:
          "No screening candidate is linked — discovery rationale is not available for this report.",
        provenance: "missing_data",
      },
    },
    what_is_sourced: {
      source_tier: "T2_regulator_or_gov",
      fundamentals_available: false,
      available_count: 6,
      available_fields: {
        value: [
          "identity.legal_name",
          "identity.ticker",
          "price_history.latest_close",
        ],
        provenance: "sourced_fact",
      },
      overall_source_quality: { value: "strong", provenance: "sourced_fact" },
      strong_sources_count: 1,
      weak_sources_count: 0,
      total_sources: 1,
    },
    what_is_missing: {
      prominent: true,
      total_missing_items: 2,
      missing_items: {
        value: [
          { field: "fundamentals.ebitda_mln", source: "company_snapshot" },
          { field: "identity.isin", source: "company_snapshot" },
        ],
        provenance: "missing_data",
      },
      missing_data_fields: {
        value: ["financials.ebitda", "identity.isin"],
        provenance: "missing_data",
      },
      note:
        "What is NOT yet sourced. Thin or absent items are marked provenance=missing_data and must be resolved or explicitly acknowledged before internal approval — they are never filled with a fabricated value.",
      human_review_required: true,
    },
    primary_evidence_summary: {
      primary_document_count: 1,
      primary_fact_count: 1,
      primary_documents: [
        {
          title: "Annual Report 2024",
          domain: "example.com",
          tier: "T1_primary_filing",
          excerpt_count: 3,
          fact_count: 1,
          requires_translation: false,
          warnings: [
            "Bounded excerpt from the issuer's own annual report; not the full document. Human review required.",
          ],
        },
      ],
      primary_facts: {
        value: [
          {
            field: "revenue",
            value: "20,616 million",
            currency: "USD",
            period: "2024",
            confidence: "medium",
            source_url: "https://www.example.com/reports/ar2024.pdf",
            provenance: "sourced_fact",
          },
        ],
        provenance: "sourced_fact",
        note: "Each fact's source_url is the citation of record. Facts still require human confirmation against the underlying filing.",
      },
      human_review_required: true,
    },
    catalyst_event_evidence: {
      available: true,
      coverage_status: "adequate",
      event_context_present: false,
      note: "Catalyst categories/directions/strengths are model-derived (T6) and weak; industry / event context is NOT company-specific evidence and never a direct company catalyst. Human review required.",
      human_review_required: true,
    },
    financial_facts_summary: {
      source_tier: "T2_regulator_or_gov",
      is_mock: false,
      note: "T5 aggregator values must be validated against T1 filings before use. No derived valuation is produced.",
      human_review_required: true,
    },
    business_risk_summary: {
      bull_available: true,
      bear_available: true,
      risk_available: true,
      key_business_risks: {
        value: ["Fundamentals missing; conclusions are provisional."],
        provenance: "model_interpretation",
      },
      human_review_required: true,
    },
    council_disagreement_red_team: {
      council_ran: true,
      committee_label: "requires_more_evidence",
      red_team_present: true,
      red_team_summary: {
        value: "The evidence pack is thin; several claims rest on aggregator data.",
        provenance: "model_interpretation",
      },
      red_team_key_points: {
        value: [
          {
            claim: "An evidenced datapoint was observed in the pack.",
            citation_ids: ["E1"],
            confidence: "low",
            data_quality: "C",
            is_limitation: false,
            is_model_inference: false,
          },
        ],
        provenance: "model_interpretation",
      },
      unsupported_claims_across_agents: { value: [], provenance: "sourced_fact" },
      note: "Dissent surface — the red-team critique plus any agent claims the citation checker flagged as unsupported. Human review required.",
      human_review_required: true,
    },
    research_next_steps: {
      research_next_steps: {
        value: [
          "Source primary fundamentals from the latest 10-K.",
          "Verify ISIN via a primary registry.",
        ],
        provenance: "model_interpretation",
      },
      primary_open_questions: {
        value: ["Is the aggregator revenue consistent with the filed accounts?"],
        provenance: "model_interpretation",
      },
      human_review_required: true,
    },
    human_review_checklist: {
      reference:
        "See report_content.human_review_checklist — this memo does not recompute a second checklist.",
      total_items: 3,
      not_completed_count: 1,
      not_completed_items: {
        value: [
          {
            item: "Data quality: T1/T2 sources present (not mock/T5/T6 only)",
            required: true,
            note: "Primary source validation required.",
          },
        ],
        provenance: "sourced_fact",
      },
      human_review_required: true,
    },
    source_appendix: {
      reference: "See report_content.source_citation_appendix.",
      total_sources: 1,
      total_citations: 0,
      primary_fact_source_urls: {
        value: ["https://www.example.com/reports/ar2024.pdf"],
        provenance: "sourced_fact",
      },
    },
    // `disallowed_outputs` is the ONLY field allowed to name the forbidden terms
    // (in order to disclaim them). Rendered as a plain NOTICE, never rating UI.
    disallowed_outputs: {
      notice:
        "This internal memo NEVER produces a public recommendation or a valuation conclusion. It does not and will not output any BUY, SELL, HOLD, or WATCH rating label, a price target, a fair value, an intrinsic value, or any upside / downside claim. No trading action is implied and no return is projected.",
      forbidden_terms: [
        "BUY",
        "SELL",
        "HOLD",
        "WATCH",
        "price target",
        "fair value",
        "intrinsic value",
        "upside",
        "downside",
      ],
    },
    note: "Machine-assembled INTERNAL research memo — a deterministic synthesis of the already-assembled report sections, LLM council metadata, and known gaps. No new data was fetched, computed, or inferred; every claim ties back to an existing sourced datapoint, provenance, or citation. What is missing is surfaced prominently and is never filled with a fabricated value.",
    disclaimer:
      "INTERNAL ADMIN DRAFT. NOT INVESTMENT ADVICE. NOT A PUBLIC RECOMMENDATION. No rating, no valuation conclusion, and no return projection is produced. Human review is required.",
    human_review_required: true,
  };
}

// Phase 31 hotfix — the metadata-only PRIMARY-SOURCE REFERENCE case. The
// source-connector layer located verified issuer IR / annual-report index /
// regulator-venue REFERENCES, but did NOT fetch document text and parsed NO
// primary facts. Counts (including 0) render as numbers; the reference rows are
// FLAT scalar objects (title/domain/url/tier/reference_type/requires_translation)
// that the generic ObjectLine renders cleanly (no "[object Object]").
function sampleMetadataOnlyPrimaryEvidence() {
  return {
    primary_source_reference_count: 3,
    primary_document_reference_count: 1,
    extracted_primary_document_count: 0,
    primary_document_count: 0,
    primary_fact_count: 0,
    metadata_only_source_count: 3,
    source_gap_count: 2,
    extracted_document_text_available: false,
    primary_facts_available: false,
    primary_source_references: {
      value: [
        {
          title: "Richemont — Investor Relations",
          domain: "richemont.com",
          url: "https://www.richemont.com/en/home/investors/",
          tier: "T1_primary_company_source",
          reference_type: "ir_profile",
          requires_translation: false,
        },
        {
          title: "Richemont — Annual reports & results",
          domain: "richemont.com",
          url: "https://www.richemont.com/en/home/investors/reports/",
          tier: "T1_primary_company_source",
          reference_type: "filing_index",
          requires_translation: false,
        },
        {
          title: "SIX Swiss Exchange — Richemont issuer page",
          domain: "six-group.com",
          url: "https://www.six-group.com/en/market-data/shares.html",
          tier: "T2_regulator_or_gov",
          // Real backend label for a non-company_ir (regulator venue) reference —
          // `_reference_type_for` falls back to "source_reference".
          reference_type: "source_reference",
          requires_translation: false,
        },
      ],
      provenance: "sourced_fact",
      note: "Verified primary-source REFERENCES located by the source-connector layer (issuer IR / annual-report index / regulator venue). Metadata only — the underlying document text was not fetched. Each requires human review before it counts as a persisted citation.",
    },
    source_gaps: {
      value: [
        "Company IR source found but individual annual-report links are not identified without live extraction (metadata only).",
        "No regulator filing document was fetched; only the venue reference is recorded.",
      ],
      provenance: "missing_data",
    },
    note: "3 primary-source reference(s) are available (issuer IR / annual-report index / regulator venue). However, document TEXT was NOT extracted and NO primary financial facts were parsed. References require human review before they are treated as citations.",
    human_review_required: true,
  };
}

// Wrap a report_content object in the final-report markdown envelope the backend
// produces (a single fenced ```json block). The readable renderer parses this.
function finalReportMarkdown(reportContent) {
  return [
    "# INTERNAL ADMIN DRAFT — FINAL REPORT",
    "",
    "NOT INVESTMENT ADVICE. NOT A PUBLIC TRADING RECOMMENDATION. Human review required.",
    "",
    "---",
    "",
    "## Report Sections (Structured JSON — see safety_validation_json and schema_validation_json for validation status)",
    "",
    "```json",
    JSON.stringify(reportContent, null, 2),
    "```",
  ].join("\n");
}

function mockReport(id) {
  return {
    id,
    // Phase 28A.1 — a final-report-generator draft with the council OFF: honest
    // "Internal Analysis Draft" title, never "Phase 9".
    title: "Internal Analysis Draft — IBTEST — InvestingBuddy Test Company [MOCK DATA]",
    slug: "company-analysis-ibtest-mock",
    report_type: "company_deep_dive",
    period_start: null,
    period_end: null,
    status: "draft",
    summary:
      "Mock report for Playwright markdown preview test. Internal only. Not investment advice.",
    content_markdown: finalReportMarkdown(sampleReportContent({ withCouncil: false })),
    content_html: null,
    created_by_agent_run_id: "aaaaaaaa-0000-0000-0000-000000000001",
    published_at: null,
    created_at: "2026-07-15T10:00:00Z",
    updated_at: "2026-07-15T10:00:00Z",
    review_status: "draft",
    reviewed_at: null,
    reviewer_note: null,
    review_decision_reason: null,
    human_review_required: true,
    approved_by: null,
    rejected_by: null,
    final_report_version: "16.0.0",
    // Phase 26 — a validated draft: schema-complete via not_sourced stand-ins,
    // still research-incomplete, never publication-ready, human review required.
    safety_validation_json: { passed: true },
    schema_validation_json: {
      is_valid: true,
      errors: [],
      research_complete: false,
      publication_ready: false,
      human_review_required: true,
      placeholder_field_count: 18,
    },
    source_summary_json: null,
    scorecard_id: null,
    // Migration 012 — the company this report is about. The API has always
    // returned it; the fixture omitted it, which made "is this the company's
    // current research report?" unanswerable offline.
    company_id: null,
  };
}

// Phase 28A — a report whose LLM council actually ran. The council metadata
// lives inside source_summary_json.llm_council (no schema migration). All text
// is bounded, safety-scanned council output — never raw prompts or secrets.
const COUNCIL_REPORT_ID = "00000000-0000-0000-0000-0000000000c0";

function mockCouncilReport(id) {
  const base = mockReport(id);
  base.title =
    "LLM Council Analysis Draft — IBTEST — InvestingBuddy Test Company [MOCK DATA]";
  // Same company as the periods report below, and OLDER — so this one is the
  // superseded research and that one is current. Without a pair like this the
  // "do not present an old artefact as current" rule cannot be tested.
  base.company_id = IBTEST_COMPANY_ID;
  base.created_at = "2026-08-10T10:00:00Z";
  base.updated_at = "2026-08-10T10:00:00Z";
  base.content_markdown = finalReportMarkdown(sampleReportContent({ withCouncil: true }));
  base.source_summary_json = {
    total_sources: 3,
    total_citations: 2,
    llm_council: {
      llm_used: true,
      council_version: "v1",
      provider: "fake",
      model: "fake-council-model",
      evidence_pack_version: "v1",
      evidence_item_count: 4,
      agents_completed: 8,
      agents_failed: 0,
      agents_skipped: 0,
      committee_label: "requires_more_evidence",
      // Every agent the council runs, each with the structured output the
      // backend actually persists. The reader-facing report has to show what
      // each one CONCLUDED, so a fixture carrying only names and statuses
      // would let an empty implementation pass.
      agents: [
        {
          agent_name: "financial_analyst",
          status: "completed",
          summary:
            "Revenue grew for a fifth consecutive year and the operating margin held, but the interim period covers half a year and cannot be read against it.",
          key_points: [
            {
              claim:
                "FY2025 revenue of DKK 32,516m is the fifth consecutive annual increase.",
              citation_ids: ["E1"],
              confidence: "high",
              data_quality: "A",
            },
            {
              claim:
                "Operating profit of DKK 7,845m implies a group operating margin in the mid-twenties.",
              citation_ids: ["E1"],
              confidence: "medium",
              data_quality: "B",
            },
          ],
          implications: [
          {
            statement:
              "Margin held while revenue grew, which points to operating leverage rather than price-led growth.",
            mechanism:
              "revenue growth + flat margin -> EBIT grows with the top line -> stronger cash generation if it persists",
            direction: "supportive",
            citation_ids: ["E1"],
            confidence: "medium",
          },
          {
            statement:
              "Free cash flow covers roughly two thirds of operating cash flow, so capex is absorbing a third of what the business generates.",
            mechanism:
              "OCF 7,361m - FCF 5,022m -> ~2,300m capex -> reinvestment need constrains distributable cash",
            direction: "mixed",
            citation_ids: ["E1"],
            confidence: "medium",
          },
          ],
          risks_or_gaps: [
            {
              item: "What explains the margin held despite input-cost pressure?",
              citation_ids: ["E2"],
              severity: "medium",
            },
          ],
          unsupported_claims: [],
          safety_notes: [],
        },
        {
          agent_name: "business_moat",
          status: "completed",
          summary:
            "A vertically integrated branded manufacturer selling through owned and partner retail. Pricing power is visible in the gross margin, but customer concentration could not be established from the filings retrieved.",
          key_points: [
            {
              claim:
                "The issuer manufactures in-house, which the annual report links to its gross-margin level.",
              citation_ids: ["E1"],
              confidence: "medium",
              data_quality: "B",
            },
            {
              claim:
                "Owned retail is the largest channel by revenue in the segment table.",
              citation_ids: ["E1"],
              confidence: "medium",
              data_quality: "B",
            },
          ],
          implications: [
          {
            statement:
              "In-house manufacturing is what the filing links its gross margin to, which is a cost-side advantage rather than a pricing one.",
            mechanism:
              "vertical integration -> lower unit cost -> margin advantage that competitors can replicate with scale",
            direction: "supportive",
            citation_ids: ["E1"],
            confidence: "medium",
          },
          {
            statement:
              "Owned retail carries fixed occupancy cost, so the margin that looks like strength in growth would invert in a demand slowdown.",
            mechanism:
              "owned stores -> fixed cost base -> operating leverage works both ways",
            direction: "pressuring",
            citation_ids: ["E1"],
            confidence: "medium",
          },
          ],
          risks_or_gaps: [
            {
              item:
                "Customer and geographic concentration are not disclosed at a level the filings retrieved can support.",
              citation_ids: ["E2"],
              severity: "medium",
            },
          ],
          unsupported_claims: [],
          safety_notes: [],
        },
        {
          agent_name: "catalyst",
          status: "completed",
          summary:
            "One regulated interim disclosure in the window. No strategic announcement, capacity change or contract award was retrieved.",
          key_points: [
            {
              claim:
                "The H1 2026 interim report was published to the issuer's listing venue on 12 August 2026.",
              citation_ids: ["E3"],
              confidence: "high",
              data_quality: "A",
            },
          ],
          implications: [
          {
            statement:
              "The H1 disclosure is the only company event in the window, so there is no operational change pending that the evidence can point to.",
            mechanism:
              "no announced capacity, contract or regulatory change -> near-term revenue path is the existing base",
            direction: "neutral",
            citation_ids: ["E1"],
            confidence: "medium",
          },
          ],
          risks_or_gaps: [],
          unsupported_claims: [],
          safety_notes: [],
        },
        {
          agent_name: "risk_governance",
          status: "completed",
          summary:
            "Disclosure quality is adequate for the annual period. Leverage after the interim cash movements could not be computed from what was retrieved.",
          key_points: [],
          implications: [
          {
            statement:
              "Net debt exceeds equity, which limits how much of a demand shock the balance sheet can absorb before it constrains reinvestment.",
            mechanism:
              "net debt 13,719m vs equity 5,282m -> leverage above 2x book -> covenant and refinancing sensitivity rises if EBIT falls",
            direction: "pressuring",
            citation_ids: ["E1"],
            confidence: "medium",
          },
          ],
          risks_or_gaps: [
            {
              item: "What is leverage after the current-period cash movements?",
              citation_ids: ["E2"],
              severity: "high",
            },
          ],
          unsupported_claims: [],
          safety_notes: [],
        },
        {
          agent_name: "valuation_guard",
          status: "completed",
          summary:
            "Inputs present: latest close, revenue, operating profit. Inputs missing: EBITDA and share count. No valuation is produced here.",
          key_points: [],
          implications: [
          {
            statement:
              "Latest close and the annual earnings base are both present, so an earnings multiple is observable; enterprise value is not, so no cash-adjusted comparison can be made.",
            mechanism:
              "price + net income available -> P/E computable; market cap absent -> EV multiples are not",
            direction: "neutral",
            citation_ids: ["E1"],
            confidence: "medium",
          },
          ],
          risks_or_gaps: [
            {
              item: "EBITDA is not available from the statements retrieved.",
              citation_ids: ["E2"],
              severity: "low",
            },
          ],
          unsupported_claims: [],
          safety_notes: [],
        },
        {
          agent_name: "source_quality_critic",
          status: "completed",
          summary:
            "Financial claims rest on the issuer's own filings. Catalyst coverage rests on a single channel.",
          key_points: [],
          implications: [
          {
            statement:
              "Catalyst coverage rests on the issuer's own channel, so an adverse development would reach this report late.",
            mechanism:
              "single issuer-controlled channel -> no independent corroboration -> negative news is systematically slower to appear",
            direction: "pressuring",
            citation_ids: ["E1"],
            confidence: "medium",
          },
          ],
          risks_or_gaps: [
            {
              item:
                "No independent news coverage was retrieved, so catalyst evidence rests on the issuer's own channel alone.",
              citation_ids: ["E4"],
              severity: "medium",
            },
          ],
          unsupported_claims: [],
          safety_notes: [],
        },
        {
          agent_name: "red_team",
          status: "completed",
          summary:
            "The positive reading leans on five years of revenue growth without establishing what drove it. Volume, price and mix are not separated anywhere in the evidence.",
          key_points: [
            {
              claim:
                "Growth is asserted from the revenue series alone; no volume or price decomposition was retrieved.",
              citation_ids: ["E1"],
              confidence: "medium",
              data_quality: "B",
            },
            {
              claim:
                "The segment margin series is not comparable across the period, so segment strength cannot be inferred from it.",
              citation_ids: ["E1"],
              confidence: "high",
              data_quality: "A",
            },
          ],
          implications: [
          {
            statement:
              "The five-year revenue series is the whole positive case, and nothing retrieved separates volume from price or mix.",
            mechanism:
              "growth asserted from a revenue line alone -> if it is price-led it does not repeat -> the durability claim is unsupported",
            direction: "pressuring",
            citation_ids: ["E1"],
            confidence: "medium",
          },
          {
            statement:
              "The margin that looks defensive is measured in a period with no demand shock in it, so it has not been tested.",
            mechanism:
              "stable margin through a benign period -> no evidence about behaviour under stress -> resilience is assumed, not shown",
            direction: "pressuring",
            citation_ids: ["E1"],
            confidence: "medium",
          },
          ],
          risks_or_gaps: [
            {
              item: "Is the current revenue growth rate sustainable?",
              citation_ids: ["E1"],
              severity: "high",
            },
          ],
          unsupported_claims: [],
          safety_notes: [],
        },
        {
          agent_name: "committee_chair",
          status: "completed",
          summary:
            "The annual picture is well evidenced and the interim period is clearly separated from it. The case cannot be taken further until the growth decomposition and the post-interim leverage position are sourced.",
          key_points: [
            {
              claim:
                "Annual financial evidence comes from the issuer's own filing and is internally consistent.",
              citation_ids: ["E1"],
              confidence: "high",
              data_quality: "A",
            },
          ],
          implications: [
          {
            statement:
              "The annual picture is well evidenced and internally consistent; what it does not establish is why the growth happened.",
            mechanism:
              "consistent statements -> reliable base; missing decomposition -> no view on repeatability",
            direction: "mixed",
            citation_ids: ["E1"],
            confidence: "medium",
          },
          ],
          risks_or_gaps: [],
          unsupported_claims: [],
          safety_notes: [],
          committee_label: "requires_more_evidence",
          // The chair's investment-facing synthesis. This is what the reader
          // meets first, so the fixture carries the whole shape — an empty one
          // would let a report that says nothing about the business pass.
          synthesis: {
            fundamental_setup: "mixed",
            strongest_positive_evidence: [
              "Five consecutive years of revenue growth with the operating margin intact.",
              "Free cash flow of DKK 5,022m against DKK 7,361m of operating cash flow — the business converts profit into cash.",
            ],
            strongest_negative_evidence: [
              "Net debt of DKK 13,719m against equity of DKK 5,282m leaves little balance-sheet room.",
              "Nothing retrieved separates volume, price and mix, so the growth driver is unestablished.",
            ],
            resilience_factors: [
              "Cash generation has been positive in every reported year, so the leverage is serviced from operations rather than refinancing.",
              "In-house manufacturing gives a cost lever that does not depend on pricing.",
            ],
            fragility_factors: [
              "Owned retail carries fixed occupancy cost, so a demand fall hits margin faster than revenue.",
              "Leverage above two times book equity narrows the response available if EBIT falls.",
            ],
            key_debate:
              "The financial analyst reads the stable margin as operating leverage; the red team reads it as an untested margin in a benign period.",
            what_would_strengthen: [
              "A volume/price/mix decomposition showing growth is volume-led.",
              "An interim balance sheet showing net debt falling against EBIT.",
            ],
            what_would_weaken: [
              "Gross margin compressing while revenue growth slows.",
              "Capex rising as a share of operating cash flow without a revenue response.",
            ],
            what_to_watch: [
              "Organic revenue growth in the next interim disclosure",
              "Gross-margin direction against the input-cost commentary",
              "Net debt after the current-period cash movements",
              "Free-cash-flow conversion against the 68% annual level",
            ],
          },
        },
      ],
      // Phase 29B.2 — bounded primary-document (annual report) evidence the
      // connector layer extracted. Counts / domain / tier only — no raw text.
      primary_documents: [
        {
          title: "Annual Report 2024",
          domain: "richemont.com",
          tier: "T1_primary_filing",
          excerpt_count: 3,
          fact_count: 2,
          requires_translation: false,
          warnings: [
            "Bounded excerpt from the issuer's own annual report; not the full document. Human review required.",
          ],
        },
      ],
    },
  };
  return base;
}

// Phase 31 — a final report whose report_content carries the OFF-by-default
// INTERNAL RESEARCH MEMO block. Built on the council fixture (so council metadata
// + primary-documents render too); the readable renderer must surface the memo
// section (prominent "what is missing", cited claims, disallowed-outputs notice)
// without a raw "[object Object]" leak, and never as a rating/BUY-SELL UI.
const MEMO_REPORT_ID = "00000000-0000-0000-0000-0000000000a1";

function mockMemoReport(id) {
  const base = mockCouncilReport(id);
  base.title =
    "Internal Research Memo Draft — IBTEST — InvestingBuddy Test Company [MOCK DATA]";
  const rc = sampleReportContent({ withCouncil: true });
  rc.research_memo = sampleResearchMemo();
  base.content_markdown = finalReportMarkdown(rc);
  return base;
}

// Phase 31 hotfix — a report whose source-connector layer located verified
// PRIMARY-SOURCE REFERENCES (metadata only) but has 0 DB-persisted citations.
// The memo's Primary Evidence sub-block lists the references, and the top-level
// Source Citation Appendix carries `primary_source_reference_count` + a note so
// it no longer implies "zero sources" ("No sources cited yet") when references
// exist. No document text was fetched and no primary facts were parsed.
const METADATA_REFS_REPORT_ID = "00000000-0000-0000-0000-0000000000a2";

function mockMetadataRefsReport(id) {
  const base = mockCouncilReport(id);
  base.title =
    "Internal Research Memo Draft (metadata-only references) — IBTEST — InvestingBuddy Test Company [MOCK DATA]";
  const rc = sampleReportContent({ withCouncil: true });

  // Top-level appendix: 0 DB-persisted citations, but 3 verified references.
  rc.source_citation_appendix = {
    type: "source_citation_appendix",
    sources: { value: [], total: 0 },
    citations: { value: [], total: 0 },
    primary_source_reference_count: 3,
    note: "3 verified primary-source reference(s) (issuer investor relations / annual-report index / regulator venue) were located by the source-connector layer and are listed in the Internal Research Memo (Primary Evidence). DB-persisted workflow citations remain as counted above; a metadata-only reference is not yet a persisted citation and requires human review.",
  };

  const memo = sampleResearchMemo();
  memo.primary_evidence_summary = sampleMetadataOnlyPrimaryEvidence();
  memo.source_appendix = {
    reference: "See report_content.source_citation_appendix.",
    total_sources: 0,
    total_citations: 0,
    primary_source_reference_count: 3,
    metadata_only_source_count: 3,
    note: "3 primary-source reference(s) were located (metadata only). They are not yet persisted citations and require human review.",
  };
  rc.research_memo = memo;

  base.content_markdown = finalReportMarkdown(rc);
  return base;
}

// Phase 28A.1 — a legacy deterministic "Phase 9" Analysis Council draft. It has
// NO final_report_version (that is the legacy marker) and its historical
// markdown still says "Phase 9" / "[LLM: not used]". The UI must keep it
// readable but badge it clearly as legacy — never rewrite the stored content.
const LEGACY_REPORT_ID = "00000000-0000-0000-0000-0000000000e9";

function mockLegacyReport(id) {
  const base = mockReport(id);
  base.title = "InvestingBuddy Second Company — Analysis Council Draft [MOCK DATA]";
  // A DIFFERENT company, with no structured research at all — the state a
  // freshly screened discovery candidate is really in.
  base.company_id = IBTWO_COMPANY_ID;
  base.created_at = "2026-07-15T10:00:00Z";
  base.updated_at = "2026-07-15T10:00:00Z";
  base.final_report_version = null;
  base.source_summary_json = null;
  base.schema_validation_json = null;
  base.safety_validation_json = null;
  base.content_markdown = [
    "# InvestingBuddy Test Company — Phase 9 Analysis Council Draft [MOCK DATA]",
    "",
    "**LLM:** [LLM: not used]",
    "**Schema Validation:** SCHEMA INVALID",
    "",
    "> INTERNAL ADMIN DRAFT — PHASE 9 ANALYSIS COUNCIL. Not investment advice.",
    "",
    REPORT_MARKDOWN,
  ].join("\n");
  return base;
}

// Phase 28A.2 — a markdown report used by the markdown-preview / catalyst-preview
// tests. It has NO final_report_version, so the page renders it via the plain
// markdown preview (not the final-report readable renderer) — exactly what those
// tests exercise. Content is the rich human-readable REPORT_MARKDOWN.
const MARKDOWN_REPORT_ID = "00000000-0000-0000-0000-0000000000d0";

function mockMarkdownReport(id) {
  const base = mockReport(id);
  base.title = "InvestingBuddy Test Company — Internal Draft [MOCK DATA]";
  base.final_report_version = null;
  base.source_summary_json = null;
  base.content_markdown = REPORT_MARKDOWN;
  return base;
}

// Private-use-readiness shaped fixture: an issuer with BOTH a latest annual
// period and a newer part-year (interim) period, a reconstructed multi-year
// series, the canonical four-dimension evidence assessment, and the evidence
// CHANNEL inventory. This is the shape the user-facing research report must
// render without ever letting the two period kinds read as comparable.
const PERIODS_REPORT_ID = "00000000-0000-0000-0000-0000000000a3";
// What the company-analysis workflow writes: a deterministic draft with no
// final_report_version. It is NOT the structured report.
const DRAFT_REPORT_ID = "00000000-0000-0000-0000-0000000000e9";

// Distinct run ids per thesis, so a test can prove the run it is shown is the
// run its own request created — not a leftover from a previous one.
//
// Every id is a real UUID: a run's page lives at /research/discover/<run id>
// and anything that is not a UUID there is a 404.
const THESIS_RUN_IDS = {
  "European luxury goods companies": "77777777-0000-0000-0000-0000000001cc",
  "European defense suppliers benefiting from NATO spending":
    "77777777-0000-0000-0000-000000000def",
  [V319_THESIS]: V319_RUN_ID,
  // Open-web W6b: a run whose candidates were surfaced by live web search, and one whose
  // search was unavailable (labelled model-recall fallback).
  [W6B_THESIS]: W6B_RUN_ID,
  [W6B_OUTAGE_THESIS]: W6B_OUTAGE_RUN_ID,
  // Open-web W8b: web-found, recall-corroborated, recall-demoted, identity-unverified and
  // theme-missing candidates, with a council review that carries per-dimension confidence.
  [W8B_THESIS]: W8B_RUN_ID,
  // Source provenance and counts (owner test 2026-10-30): web search ran with model
  // recall off and nothing returned — current and legacy stored shapes — and a
  // recall-only run whose search was unavailable.
  ...Object.fromEntries(
    Object.entries(PROVENANCE_RUNS).map(([id, r]) => [r.thesis, id]),
  ),
  // Two plain runs for the run-address tests (discovery-run-routes.spec.ts):
  // distinct theses so the page can be seen to show THE run its URL names.
  "Route test A: Nordic grid equipment suppliers":
    "77777777-0000-0000-0000-0000000000a1",
  "Route test B: Alpine specialty chemicals":
    "77777777-0000-0000-0000-0000000000b2",
  __default: "77777777-0000-0000-0000-000000000027",
};
// Any well-formed run id NOT in this map (e.g. 77777777-…-0000000000ff, used
// by discovery-run-routes.spec.ts) is unknown: its GET answers 404.

function mockPeriodsReport(id) {
  const base = mockCouncilReport(id);
  base.title =
    "Internal Analysis Draft — IBTEST — InvestingBuddy Test Company (annual + interim) [MOCK DATA]";
  // The NEWEST structured report for this company: the current research.
  base.company_id = IBTEST_COMPANY_ID;
  base.created_at = "2026-08-25T10:00:00Z";
  base.updated_at = "2026-08-25T10:00:00Z";
  const rc = sampleReportContent({ withCouncil: true });

  rc.financial_snapshot = {
    type: "financial_snapshot",
    human_review_required: true,
    source_tier: "T1_primary_filing",
    latest_close: {
      value: 190.5,
      currency: "USD",
      as_of: "2026-07-24",
      provenance: "sourced_fact",
    },
    revenue_primary_filing: {
      value: "32,516",
      numeric_value: 32516,
      currency: "DKK",
      scale: "million",
      period: "FY2025",
      scope: "group",
      provenance: "sourced_fact",
      source_tier: "T1_primary_filing",
      source_url: "https://example-issuer.test/annual-report-2025.pdf",
      confidence: "high",
    },
    operating_profit_primary_filing: {
      value: "7,845",
      numeric_value: 7845,
      currency: "DKK",
      scale: "million",
      period: "FY2025",
      scope: "group",
      provenance: "sourced_fact",
      source_tier: "T1_primary_filing",
      confidence: "high",
    },
    revenue_current_period: {
      value: "14,301",
      numeric_value: 14301,
      currency: "DKK",
      scale: "million",
      period: "H1 2026",
      scope: "group",
      period_basis: "interim",
      provenance: "sourced_fact",
      source_tier: "T1_primary_filing",
      confidence: "high",
    },
    // The rest of the canonical set, shaped like a real issuer's. A live
    // Pandora report carries twelve of these slots across profitability, cash
    // generation and the balance sheet; a fixture with two made the investor
    // financial section look thin for reasons that had nothing to do with the
    // code rendering it.
    operating_margin_primary_filing: {
      value: "24.1",
      numeric_value: 24.1,
      unit: "%",
      period: "FY2025",
      scope: "group",
      provenance: "sourced_fact",
      source_tier: "T1_primary_filing",
      confidence: "high",
    },
    net_income_primary_filing: {
      value: "5,241",
      numeric_value: 5241,
      currency: "DKK",
      scale: "million",
      period: "FY2025",
      scope: "group",
      provenance: "sourced_fact",
      source_tier: "T1_primary_filing",
      confidence: "high",
    },
    operating_cash_flow_primary_filing: {
      value: "7,361",
      numeric_value: 7361,
      currency: "DKK",
      scale: "million",
      period: "FY2025",
      scope: "group",
      provenance: "sourced_fact",
      source_tier: "T1_primary_filing",
      confidence: "high",
    },
    free_cash_flow_primary_filing: {
      value: "5,022",
      numeric_value: 5022,
      currency: "DKK",
      scale: "million",
      period: "FY2025",
      scope: "group",
      provenance: "sourced_fact",
      source_tier: "T1_primary_filing",
      confidence: "high",
    },
    total_assets_primary_filing: {
      value: "29,603",
      numeric_value: 29603,
      currency: "DKK",
      scale: "million",
      period: "FY2025",
      scope: "group",
      provenance: "sourced_fact",
      source_tier: "T1_primary_filing",
      confidence: "high",
    },
    total_equity_primary_filing: {
      value: "5,282",
      numeric_value: 5282,
      currency: "DKK",
      scale: "million",
      period: "FY2025",
      scope: "group",
      provenance: "sourced_fact",
      source_tier: "T1_primary_filing",
      confidence: "high",
    },
    net_debt_primary_filing: {
      value: "13,719",
      numeric_value: 13719,
      currency: "DKK",
      scale: "million",
      period: "FY2025",
      scope: "group",
      provenance: "sourced_fact",
      source_tier: "T1_primary_filing",
      confidence: "high",
    },
    operating_profit_current_period: {
      value: "2,951",
      numeric_value: 2951,
      currency: "DKK",
      scale: "million",
      period: "H1 2026",
      scope: "group",
      period_basis: "interim",
      provenance: "sourced_fact",
      source_tier: "T1_primary_filing",
      confidence: "high",
    },
    net_income_current_period: {
      value: "1,817",
      numeric_value: 1817,
      currency: "DKK",
      scale: "million",
      period: "H1 2026",
      scope: "group",
      period_basis: "interim",
      provenance: "sourced_fact",
      source_tier: "T1_primary_filing",
      confidence: "high",
    },
    reporting_periods: {
      latest_annual: "FY2025",
      latest_interim: "H1 2026",
      latest_quarter: null,
      latest_current_period: "H1 2026",
      provenance: "derived",
      note: "Separate, simultaneously-true states — never comparable with each other and never annualised.",
    },
    current_period_note: {
      value:
        "Fields suffixed `_current_period` are the issuer's LATEST INTERIM reporting (H1 2026). They cover part of a year and are NOT comparable with the `_primary_filing` annual figures beside them. No interim figure has been annualised or extrapolated.",
      provenance: "sourced_fact",
      periods: ["H1 2026"],
    },
    fundamentals_note: {
      value:
        "Statement fundamentals resolved from the issuer's own primary document (T1_primary_filing).",
      provenance: "sourced_fact",
      fundamentals_source: "issuer_primary_document",
      fundamentals_source_tier: "T1_primary_filing",
    },
  };

  rc.historical_trends = {
    type: "historical_trends",
    series: {
      value: [
        {
          metric: "revenue",
          scope: "group",
          scope_type: "group",
          period_type: "annual",
          unit: "DKK million",
          comparability: "comparable",
          completeness: "complete",
          missing_periods: [],
          periods: [
            { period: "FY2021", value: 23400 },
            { period: "FY2022", value: 26500 },
            { period: "FY2023", value: 28100 },
            { period: "FY2024", value: 31200 },
            { period: "FY2025", value: 32516 },
          ],
        },
        {
          metric: "operating_cash_flow",
          scope: "group",
          scope_type: "group",
          period_type: "annual",
          unit: "DKK million",
          comparability: "comparable",
          completeness: "complete",
          missing_periods: [],
          periods: [
            { period: "FY2022", value: 6410 },
            { period: "FY2023", value: 6980 },
            { period: "FY2024", value: 8721 },
            { period: "FY2025", value: 7361 },
          ],
        },
        {
          metric: "free_cash_flow",
          scope: "group",
          scope_type: "group",
          period_type: "annual",
          unit: "DKK million",
          comparability: "comparable",
          completeness: "complete",
          missing_periods: [],
          periods: [
            { period: "FY2022", value: 4890 },
            { period: "FY2023", value: 5110 },
            { period: "FY2024", value: 5240 },
            { period: "FY2025", value: 5022 },
          ],
        },
        {
          metric: "net_debt",
          scope: "group",
          scope_type: "group",
          period_type: "annual",
          unit: "DKK million",
          comparability: "comparable",
          completeness: "complete",
          missing_periods: [],
          periods: [
            { period: "FY2022", value: 9120 },
            { period: "FY2023", value: 10480 },
            { period: "FY2024", value: 12060 },
            { period: "FY2025", value: 13719 },
          ],
        },
        {
          metric: "operating_margin",
          scope: "Segment A",
          scope_type: "segment",
          period_type: "annual",
          unit: "%",
          comparability: "not_comparable",
          comparability_reasons: ["segment definition changed in FY2024"],
          missing_periods: ["FY2022"],
          periods: [
            { period: "FY2023", value: 21.4 },
            { period: "FY2025", value: 24.1 },
          ],
        },
      ],
    },
    note: "Reconstructed from the issuer's own multi-period tables. Historical only.",
  };

  rc.evidence_quality = {
    type: "evidence_quality",
    schema_version: 1,
    identity_quality: {
      label: "strong",
      basis: ["LEI resolved", "ticker and exchange confirmed"],
    },
    financial_evidence_quality: {
      label: "adequate",
      basis: ["issuer primary document statements extracted"],
    },
    catalyst_evidence_quality: {
      label: "weak",
      basis: ["no independent news coverage retrieved"],
    },
    overall_research_evidence_quality: {
      label: "weak",
      basis: ["overall reflects the weakest dimension: catalyst evidence"],
    },
    note: "One canonical assessment of the evidence this report actually holds.",
    human_review_required: true,
  };

  rc.evidence_channels = {
    type: "evidence_channels",
    note: "These channels are DISTINCT evidence types and are reported separately on purpose.",
    channels: [
      {
        channel: "issuer_document",
        label: "Issuer primary document",
        available: true,
        detail: "2 issuer/filing document(s) extracted",
        extracted_count: 2,
        metadata_only_count: 0,
        failed_count: 0,
      },
      {
        channel: "regulator_facts",
        label: "Regulator structured facts",
        available: false,
        detail: "not sourced",
        venue: null,
      },
    ],
  };

  // Regression fixture: machine field paths long enough to overflow a phone.
  // The previous fixture's "identity.isin" wrapped fine at 390px and so hid a
  // real defect that only appeared against live data.
  rc.missing_information = {
    type: "missing_information",
    total_missing_items: 4,
    missing_items: {
      value: [
        {
          field: "fundamentals.consolidated_statement_of_comprehensive_income.operating_expenses",
          source: "company_snapshot",
        },
        {
          field: "profile.reporting_currency_translation_reference_rate",
          source: "company_snapshot",
        },
        { field: "identity.isin", source: "company_snapshot" },
        { field: "financials.ebitda", source: "financial_data_agent" },
      ],
    },
  };

  rc.regulated_disclosures = {
    type: "regulated_disclosures",
    events: {
      value: [
        {
          title: "Interim report H1 2026",
          date: "2026-08-12",
          venue: "Nasdaq Copenhagen",
          url: "https://example-issuer.test/disclosures/h1-2026",
          provenance: ["issuer", "exchange"],
          channel_count: 2,
          requires_translation: false,
        },
      ],
    },
    disclaimer:
      "Regulated disclosures are retrieved from official venues. Human review required.",
  };

  // Regression fixture: an appendix source with no title, so its URL is the
  // only label available — the same fallback path as the untitled document in
  // the primary-documents route.
  rc.source_citation_appendix = {
    type: "source_citation_appendix",
    sources: {
      value: [
        {
          source_type: "company_ir",
          source_tier: "T1_primary_filing",
          title: null,
          url: "https://example-issuer.a.bigcontent.io/v1/static/Interim%20Financial%20Report%20First%20Half%20Year%20Twenty%20Twenty%20Six.pdf",
        },
      ],
      total: 1,
    },
    citations: { value: [], total: 0 },
  };

  base.content_markdown = finalReportMarkdown(rc);
  return base;
}

// A report whose COUNCIL contradicts its own canonical financials.
//
// This is not hypothetical: council prose and the financial snapshot are two
// representations of the same facts, produced by different paths, and a report
// showing both while they disagree gives a reader no way to know which is
// right. The fixture states an annual revenue the snapshot does not support, so
// the reconciliation has something real to catch.
const CONFLICT_REPORT_ID = "00000000-0000-0000-0000-0000000000a4";

function mockConflictReport(id) {
  const base = mockPeriodsReport(id);
  base.title =
    "Internal Analysis Draft — IBTEST — contradictory council figure [MOCK DATA]";
  base.company_id = null;
  const council = JSON.parse(JSON.stringify(base.source_summary_json));
  const analyst = council.llm_council.agents.find(
    (a) => a.agent_name === "financial_analyst",
  );
  // The snapshot's annual revenue is 32,516m DKK. This says 41,900m.
  analyst.key_points.unshift({
    claim: "Full-year revenue was DKK 41,900 million.",
    citation_ids: ["E1"],
    confidence: "high",
    data_quality: "A",
  });
  analyst.implications.unshift({
    statement:
      "Revenue of DKK 41,900 million represents a step change in scale for the group.",
    mechanism: "higher revenue base -> operating leverage on a fixed cost base",
    direction: "supportive",
    citation_ids: ["E1"],
    confidence: "high",
  });
  base.source_summary_json = council;
  return base;
}

// ---------------------------------------------------------------------------
// A SEGMENT-REPORTING issuer, shaped like Richemont
// ---------------------------------------------------------------------------
//
// Every previous report fixture reported at GROUP scope only, so no local test
// could have caught what the live CFR report did: the numeric guard built its
// canonical set from Group figures alone and tested EVERY council sentence
// against them. "Specialist Watchmakers operating profit of EUR 107m" was held
// up against the GROUP operating profit of ~EUR 4.5bn, called a contradiction,
// and withheld — 32 statements suppressed in one report, including the ones
// that made the segment picture legible.
//
// This fixture carries the three scopes a segment reporter actually has, and a
// council that talks about all of them: correctly-scoped segment claims that
// must SURVIVE, and mis-scoped claims that must still be caught.
const SCOPE_REPORT_ID = "00000000-0000-0000-0000-0000000000a5";
const SCOPE_COMPANY_ID = "00000000-0000-0000-0000-0000000000b4";

function scopeCouncilAgent(name, claims, implications, summary) {
  return {
    agent_name: name,
    status: "completed",
    // Qualitative, like a real agent summary. A summary is not passed through
    // the numeric guard — it reconciles the agent's FINDINGS and
    // IMPLICATIONS — so putting a figure here would be testing something this
    // fixture is not for.
    summary: summary ?? "",
    key_points: claims.map((claim) => ({
      claim,
      citation_ids: ["E1"],
      confidence: "high",
      data_quality: "A",
    })),
    implications: (implications ?? []).map((statement) => ({
      statement,
      mechanism: null,
      direction: "supportive",
      citation_ids: ["E1"],
      confidence: "medium",
    })),
    risks_or_gaps: [],
    unsupported_claims: [],
    safety_notes: [],
  };
}

// V3 research state, attached to a report exactly as the V3 pipeline attaches it:
// additively, under `source_summary_json.v3_research`, beside the V2 council block the
// report's own narrative is still assembled from.
//
// The payload below is shaped from the real `V3ResearchOutcome.to_dict()`, and it
// deliberately carries the case the provenance rule exists for: THREE provider leads,
// of which exactly ONE was retrieved by InvestingBuddy and survived verification. The
// other two must never render as sources.
const V3_REPORT_ID = "00000000-0000-0000-0000-0000000000e3";

function mockV3Report(id) {
  const base = mockCouncilReport(id);
  base.title =
    "LLM Council Analysis Draft — IBTEST — V3 Research Test Issuer [MOCK DATA]";
  base.source_summary_json = {
    ...base.source_summary_json,
    v3_research: {
      research_run_id: "3f1c9a6e-0000-4000-8000-000000000a1b",
      mode: "standard",
      playbook_versions: { biotech_clinical: 1 },
      routing: {
        slots: {
          investigator: {
            slot: "investigator",
            vendor: "azure_openai",
            reason: "configured",
          },
          chair: { slot: "chair", vendor: "azure_openai", reason: "configured" },
        },
        red_team_shares_vendor_with_chair: true,
      },
      loop: {
        stopped_by: "all_questions_resolved",
        stopped_by_a_limit: false,
        is_complete_analysis: true,
        rounds: 2,
        tasks_run: 6,
        tool_calls: 14,
        findings: 4,
        gaps_open: 1,
        gaps_accepted: 0,
        open_question_keys: ["pipeline_readouts_next_12m"],
        blocking_open_question_keys: [],
        council_may_convene: true,
        elapsed_seconds: 61.2,
        fabricated_citations_discarded: 1,
      },
      council: {
        research_run_id: "3f1c9a6e-0000-4000-8000-000000000a1b",
        convened: true,
        refusal_reason: null,
        refusal_detail: null,
        finding_count: 4,
        verified_finding_count: 3,
        gap_count: 1,
        disagreement_count: 1,
        unresolved_disagreement_count: 0,
        open_question_keys: ["pipeline_readouts_next_12m"],
        playbook_versions: { biotech_clinical: 1 },
        truncated: {},
      },
      challenges: {
        challenges: 3,
        resolved: 2,
        partially_resolved: 0,
        unresolved: 1,
        withdrawn_findings: 1,
        confidence_lowered: 1,
        disagreements_created: 1,
        skipped_unchallengeable: [],
        discarded_unknown_targets: 0,
      },
      chair: {
        label: "requires_more_evidence",
        fundamental_setup: "mixed",
        synthesis:
          "Three findings survived challenge. The revenue trajectory is established from the issuer's own filing; the pipeline question remains open.",
        key_points: [
          {
            text: "Product revenue declined year over year.",
            finding_id: "aaaaaaaa-0000-4000-8000-000000000001",
            evidence_ids: ["ev:x:abc1234567890abc"],
          },
        ],
        open_questions: ["pipeline_readouts_next_12m"],
        unresolved_disagreement_ids: [],
        deterministic_fallback: false,
        discarded_citations: [],
      },
      findings: [
        {
          finding_id: "aaaaaaaa-0000-4000-8000-000000000001",
          statement: "Product revenue declined year over year in the latest quarter.",
          mechanism: "Lower COVID-19 vaccine volumes.",
          direction: "negative",
          confidence: "high",
          evidence_ids: ["ev:x:abc1234567890abc"],
          calculation_ids: [],
          period_key: "2026-Q2",
          scope_key: "group",
          originating_role: "external_research_analyst",
          verification_status: "verified",
        },
        {
          finding_id: "aaaaaaaa-0000-4000-8000-000000000002",
          statement: "Cash and investments cover more than two years of operations.",
          mechanism: null,
          direction: "positive",
          confidence: "medium",
          evidence_ids: ["ev:doc:9f8e7d6c"],
          calculation_ids: ["calc:runway:1"],
          period_key: "2026-Q2",
          scope_key: "group",
          originating_role: "financial_analyst",
          verification_status: "verified",
        },
      ],
      gaps: [
        {
          gap_id: "bbbbbbbb-0000-4000-8000-000000000001",
          gap_type: "no_source_found",
          description: "No disclosed timeline for the next pipeline readout.",
          why_it_matters:
            "The near-term catalyst set cannot be assessed without it.",
          status: "open",
          closable: false,
        },
      ],
      external_research: {
        leads_discovered: 3,
        leads_by_status: { verified: 1, rejected: 2 },
        leads_rejected_by_reason: { value_mismatch: 1, source_not_permitted: 1 },
        sources_retrieved_by_investingbuddy: 2,
        evidence_promoted: 1,
        note:
          "Provider claims and what InvestingBuddy did with them. A lead is NOT evidence: only a row with an evidence_id was retrieved and verified against bytes this platform fetched itself.",
        leads: [
          {
            provider: "deepseek",
            model: "deepseek-v4-flash",
            claim: "Total revenue was $145 million for the second quarter of 2026.",
            url: "https://www.sec.gov/Archives/edgar/data/1682852/exhibit991.htm",
            status: "verified",
            rejection_reason: null,
            detail: null,
            claimed_value: "145",
            claimed_period: "2026-Q2",
            claimed_scope: null,
            period_verified: true,
            scope_verified: false,
            host: "www.sec.gov",
            fetched_url:
              "https://www.sec.gov/Archives/edgar/data/1682852/exhibit991.htm",
            content_hash: "a1b2c3d4e5f60718",
            evidence_id: "ev:x:abc1234567890abc",
            is_canonical_evidence: true,
          },
          {
            claim: "The company reported $8,675 million in cash.",
            status: "rejected",
            rejection_reason: "value_mismatch",
            detail:
              "The retrieved document states 8,650; the claimed 8,675 does not appear.",
            claimed_value: "8675",
            claimed_period: "2026-Q2",
            claimed_scope: null,
            period_verified: true,
            scope_verified: false,
            host: "www.sec.gov",
            fetched_url:
              "https://www.sec.gov/Archives/edgar/data/1682852/10q.htm",
            content_hash: "f0e1d2c3b4a59687",
            evidence_id: null,
            is_canonical_evidence: false,
          },
          {
            claim: "An analyst note projects a return to growth in 2027.",
            status: "rejected",
            rejection_reason: "source_not_permitted",
            detail: "The host is not an allowed source class.",
            claimed_value: null,
            claimed_period: "2027",
            claimed_scope: null,
            period_verified: null,
            scope_verified: null,
            host: "example-research-blog.com",
            fetched_url: null,
            content_hash: null,
            evidence_id: null,
            is_canonical_evidence: false,
          },
        ],
      },
      consumption: {
        tool_calls: 14,
        tasks_run: 6,
        rounds: 2,
        web_search_calls: 2,
        url_fetch_calls: 5,
        documents_fetched: 2,
        provider_model_calls: 2,
        provider_input_tokens: 27136,
        provider_output_tokens: 3086,
        provider_cached_tokens: 22656,
        elapsed_seconds: 61.2,
        findings_total: 4,
        findings_withdrawn_by_red_team: 1,
        verified_useful_findings: 3,
        gaps_open: 1,
        model: {
          model_input_tokens: 41288,
          model_output_tokens: 5120,
          model_calls: 9,
        },
        model_by_vendor: {
          azure_openai: { calls: 9, input: 41288, output: 5120 },
        },
        estimated_cost_usd: null,
        unpriced_units: ["model_input_tokens", "model_output_tokens"],
        cost_per_verified_useful_finding: null,
        cost_is_unknown_because:
          "No price list is configured, so this run is unpriced. Unpriced is never zero.",
      },
      delta: {
        company_id: null,
        from_run_id: "3f1c9a6e-0000-4000-8000-00000000aaaa",
        to_run_id: "3f1c9a6e-0000-4000-8000-000000000a1b",
        is_first_run: false,
        unchanged_core_thesis: false,
        new_evidence: [],
        changed_facts: [],
        resolved_questions: [],
        new_gaps: [],
        closed_gaps: [],
        invalidated_findings: [],
        counts: {
          new_evidence: 2,
          changed_facts: 1,
          resolved_questions: 3,
          new_gaps: 1,
          closed_gaps: 2,
          invalidated_findings: 0,
        },
      },
      elapsed_seconds: 63.418,
      degraded: [],
      error: null,
      note:
        "V3 research state, recorded beside the report. The report's narrative is assembled by the existing generator; this is the ledger, the council's verdict and the Red Team's challenges, with citable ids.",
    },
  };
  return base;
}

// V3.18.8 — the professional research report, attached under
// `v3_research.professional_research`. The payload is the PRODUCER's shape
// (`app/services/pipeline/professional_research.py`), read from the shared fixture
// rather than written here, so the reader is tested against what the backend emits.
const PROFESSIONAL_REPORT_ID = "00000000-0000-0000-0000-0000000000f8";
const PROFESSIONAL_LEGACY_REPORT_ID = "00000000-0000-0000-0000-0000000000f9";
const PROFESSIONAL_RESEARCH = JSON.parse(
  readFileSync(
    new URL("../fixtures/professional-research-payload.json", import.meta.url),
    "utf8",
  ),
);

function professionalResearchPayload() {
  const payload = structuredClone(PROFESSIONAL_RESEARCH);
  // One long unbroken evidence id, the length live ids reach. The fixture's ids are
  // short, and a phone-width check that never meets a long string proves nothing.
  const business = payload.sections.find((s) => s.key === "business_model");
  business.findings[0].evidence_ids.push(
    "ev:issuer_filing:https://www.sec.gov/Archives/edgar/data/1001838/000100183826000012/scco-20251231x10k.htm#item7-segment-net-sales-by-product",
  );
  // V3.20 slice 10.2 — the cited passage of F2 is Spanish: the producer
  // (`corpus/translation.citation_translations`) attaches the original and the held
  // machine translation, figures in English notation.
  payload.translated_citations = [
    {
      evidence_id: "ev:a",
      language: "es",
      language_name: "Spanish",
      original: "El cobre representó el 78 % de las ventas netas de 2025.",
      original_truncated: false,
      page_start: 41,
      translation: "Copper accounted for 78 % of 2025 net sales.",
      translation_note:
        "Machine translation (Azure OpenAI) of the original-language text, for reading and search only. The original is the evidence: quotes and figures are checked against it.",
      translation_model: "gpt-test",
    },
  ];
  return payload;
}

// A structured V3 report that carries the professional report: the V1 narrative
// sections must give way to it.
function mockProfessionalReport(id) {
  const base = mockV3Report(id);
  base.title =
    "LLM Council Analysis Draft — SCCO — Professional Research Test Issuer [MOCK DATA]";
  base.source_summary_json.v3_research.professional_research =
    professionalResearchPayload();
  return base;
}

// V3.23 (ADR-133) — a professional report carrying the investor-brief block (company
// profile, verified competitors, relative valuation, paragraphs), read from
// tests/fixtures/investor-brief-block.json in the producer's shape (spec §5).
const BRIEF_REPORT_ID = "00000000-0000-0000-0000-000000023b01";
const INVESTOR_BRIEF_BLOCK = JSON.parse(
  readFileSync(new URL("../fixtures/investor-brief-block.json", import.meta.url), "utf8"),
);

function mockInvestorBriefReport(id) {
  const base = mockProfessionalReport(id);
  base.source_summary_json.v3_research.professional_research.investor_brief =
    structuredClone(INVESTOR_BRIEF_BLOCK);
  return base;
}

// Open-web W8b — a professional report carrying EVERY open-web block (producer shapes, read
// from tests/fixtures/w8b-web-evidence.json): web_evidence in four sections, the
// evidence-quality web_research block with not-accessible sources and follow-up summary, the
// run's web_context, red-team risk-evidence counts, and V2 catalyst web evidence.
function mockW8bWebReport(id) {
  const base = mockProfessionalReport(id);
  base.title =
    "LLM Council Analysis Draft — TRL — Web Evidence Test Issuer [MOCK DATA]";
  const content = sampleReportContent({ withCouncil: true });
  applyW8bWebEvidence(base, content);
  base.content_markdown = finalReportMarkdown(content);
  return base;
}

// A report the V2 generator wrote no structured content for, but whose V3 run did
// produce the professional report — it must still be the research on the page.
function mockProfessionalLegacyReport(id) {
  const base = mockLegacyReport(id);
  base.source_summary_json = {
    v3_research: {
      research_run_id: "3f1c9a6e-0000-4000-8000-000000000f09",
      degraded: [],
      error: null,
      professional_research: professionalResearchPayload(),
    },
  };
  return base;
}

// Report reconciliation (items 18, 19, 22). A V3 report whose V2 half was assembled
// BEFORE the research ran: its own gap statements carry the backend's labels
// (`v3_research.gap_reconciliation.v2`), and the page must not show a closed one as open.
const RECONCILED_V2_REPORT_ID = "00000000-0000-0000-0000-0000000000fa";
const RECONCILED_PRO_REPORT_ID = "00000000-0000-0000-0000-0000000000fb";
const CAPEX_CONCERN = "Capital expenditure is not disclosed in the filings retrieved.";

function withReconciliationLabels(base) {
  const v3 = base.source_summary_json.v3_research;
  // Nothing in the pipeline verifies a finding: the count that matters is how many cite
  // the issuer's own documents.
  v3.council.verified_finding_count = 0;
  v3.council.primary_source_finding_count = 2;
  v3.consumption.useful_findings = 3;
  v3.consumption.estimated_cost_usd = 0.0369;
  v3.consumption.cost_per_useful_finding = 0.0123;
  v3.consumption.cost_per_verified_useful_finding = 0.0123;
  v3.gap_reconciliation = {
    version: 1,
    counts: { closed: 1, partially_closed: 1, still_open: 1 },
    gaps: [],
    supersessions: [],
    temporal_disagreements: [],
    closing_findings: [],
    v2: {
      missing_information: [
        {
          field: "fundamentals.capital_expenditure",
          source: "company_snapshot",
          status: "closed",
          fields: ["metric:capex"],
          field_labels: ["capital expenditure"],
          finding_ids: ["aaaaaaaa-0000-4000-8000-000000000001"],
          reasons: [],
        },
        {
          field: "fundamentals.cash_and_equivalents",
          source: "company_snapshot",
          status: "partially_closed",
          fields: ["metric:cash"],
          field_labels: ["cash and equivalents"],
          finding_ids: ["aaaaaaaa-0000-4000-8000-000000000002"],
          reasons: ["older_period"],
        },
      ],
      council_concerns: [
        {
          text: CAPEX_CONCERN,
          key: CAPEX_CONCERN.toLowerCase().replace(/[.]+$/, ""),
          agent: "valuation_guard",
          index: 0,
          status: "closed",
          fields: ["metric:capex"],
          field_labels: ["capital expenditure"],
          finding_ids: ["aaaaaaaa-0000-4000-8000-000000000001"],
          reasons: [],
        },
      ],
    },
  };
  return base;
}

function withReconciledV2Content(base) {
  const content = sampleReportContent({ withCouncil: true });
  content.missing_information.missing_items.value.push(
    { field: "fundamentals.capital_expenditure", source: "company_snapshot" },
    { field: "fundamentals.cash_and_equivalents", source: "company_snapshot" },
  );
  content.missing_information.total_missing_items += 2;
  base.content_markdown = finalReportMarkdown(content);
  const guard = base.source_summary_json.llm_council.agents.find(
    (a) => a.agent_name === "valuation_guard",
  );
  guard.risks_or_gaps.unshift({ item: CAPEX_CONCERN, citation_ids: ["E2"], severity: "low" });
  return base;
}

function mockReconciledV2Report(id) {
  return withReconciliationLabels(withReconciledV2Content(mockV3Report(id)));
}

function mockReconciledProfessionalReport(id) {
  const base = withReconciliationLabels(withReconciledV2Content(mockProfessionalReport(id)));
  const pro = base.source_summary_json.v3_research.professional_research;
  const growth = pro.sections.find((s) => s.key === "growth_and_catalysts");
  const finding = (label, findingId, statement, extra) => ({
    label,
    finding_id: findingId,
    statement,
    question_key: "growth_projects",
    domain: "growth_pipeline",
    domain_label: "Growth pipeline",
    evidence_ids: [`ev:${findingId}`],
    calculation_ids: [],
    source_kinds: ["issuer_filing"],
    confidence: 0.8,
    direction: "neutral",
    period_key: null,
    references: [],
    source_published_at: null,
    superseded_by_finding_id: null,
    ...extra,
  });
  growth.findings = [
    finding("F7", "h", "First production at the Tia Maria Project is expected in 2028.", {
      source_published_at: "2025-11-03",
      superseded_by_finding_id: "i",
      guidance_status: "prior",
      superseded_fields: ["first production"],
      superseded_by_label: "F8",
      superseded_on: "2026-08-12",
    }),
    finding("F8", "i", "First production at the Tia Maria Project is expected in 2027.", {
      source_published_at: "2026-08-12",
      guidance_status: "current",
      supersedes: [{ label: "F7", source_published_at: "2025-11-03" }],
    }),
    finding("F9", "j", "Capex of US$1,400m for the Tia Maria Project.", {
      source_published_at: "2026-08-12",
    }),
  ];
  Object.assign(pro.finding_labels, { h: "F7", i: "F8", j: "F9" });
  const evidence = pro.sections.find((s) => s.key === "evidence_quality_and_gaps");
  evidence.platform_evidence_gaps.push({
    description: "Group capital expenditure was not acquired.",
    question_key: "capex_and_capacity",
    knowledge_state: "not_acquired_by_platform",
    reconciliation_status: "partially_closed",
    partially_addressed_by: ["F9"],
    reconciliation_reasons: ["scope_differs"],
  });
  evidence.platform_evidence_gaps_reconciled = 2;
  return base;
}

// Item 21 — non-US statements. The V2 snapshot was assembled before the V3 run
// acquired the issuer's reports, so it names no annual period; the V3 statements view
// says which of the situations the report is in.
const STATEMENTS_C_REPORT_ID = "00000000-0000-0000-0000-0000000000fc";
const STATEMENTS_B_REPORT_ID = "00000000-0000-0000-0000-0000000000fd";
const STATEMENTS_A_REPORT_ID = "00000000-0000-0000-0000-0000000000fe";

function statementDatapoint(value, period) {
  return {
    value: String(value),
    numeric_value: value,
    unit: "currency_amount",
    currency: "AUD",
    scale: "thousand",
    period,
    scope: "group",
    provenance: "sourced_fact",
    source_tier: "T1_primary_filing",
    source: "issuer_document",
    source_url: "https://official.example/annual-report-2025.pdf",
    confidence: "high",
    human_review_required: true,
  };
}

const NO_CURRENT_PERIOD = {
  state: "not_acquired",
  period: null,
  label: "No interim report acquired",
  knowledge_state: "not_acquired_by_platform",
  document: null,
  reason: "No interim or quarterly report is in the research corpus.",
};

function mockStatementsReport(id, statements) {
  const base = mockV3Report(id);
  base.title =
    "LLM Council Analysis Draft — EXRTEST — Example Resources Test Issuer [MOCK DATA]";
  base.company_id = "00000000-0000-0000-0000-00000000c0fc";
  base.source_summary_json.v3_research.financial_statements_state = statements;
  return base;
}

function mockStatementsReportC(id) {
  return mockStatementsReport(id, {
    version: 1,
    annual: {
      state: "facts_extracted",
      period: "FY2025",
      label: "FY2025",
      knowledge_state: null,
      document: null,
      reason: null,
    },
    current_period: NO_CURRENT_PERIOD,
    reporting_periods: {
      latest_annual: "FY2025",
      latest_interim: null,
      latest_quarter: null,
      latest_current_period: null,
    },
    slots: {
      cash_and_equivalents_primary_filing: statementDatapoint(9470, "2025"),
      net_income_primary_filing: statementDatapoint(-3265, "2025"),
      operating_cash_flow_primary_filing: statementDatapoint(-2980, "2025"),
      capital_expenditure_primary_filing: statementDatapoint(450, "2025"),
      exploration_capitalised_primary_filing: statementDatapoint(5200, "2025"),
    },
    derived: [
      {
        definition_key: "cash_runway_quarters",
        label: "Cash runway (quarter-equivalents, derived)",
        status: "computed",
        value: 11.04,
        period_key: "2025",
        basis: "annual",
        provenance: "derived",
        interpretation:
          "Quarters the period-end cash would last if operating cash flow and capital expenditure continued at the rate of the period measured.",
      },
    ],
    conflicts: [],
    provenance: "derived",
    source: "issuer_documents",
  });
}

function mockStatementsReportB(id) {
  return mockStatementsReport(id, {
    version: 1,
    annual: {
      state: "report_acquired_facts_not_extracted",
      period: "FY2025",
      label: "FY2025 annual report acquired (2025-09-30) — figures not yet extracted",
      knowledge_state: "not_acquired_by_platform",
      document: {
        document_kind: "annual_report",
        headline: "Annual Report 2025",
        filing_date: "2025-09-30",
        source_url: "https://official.example/annual-report-2025.pdf",
      },
      reason:
        "The report is in the research corpus, but no validated Group statement figure was extracted from it.",
    },
    current_period: NO_CURRENT_PERIOD,
    reporting_periods: {
      latest_annual: null,
      latest_interim: null,
      latest_quarter: null,
      latest_current_period: null,
    },
    slots: {},
    derived: [],
    conflicts: [],
  });
}

function mockStatementsReportA(id) {
  return mockStatementsReport(id, {
    version: 1,
    annual: {
      state: "not_reported_by_issuer",
      period: null,
      label: "Issuer has not reported an annual report in the last 18 months",
      knowledge_state: "not_disclosed_by_issuer",
      document: null,
      reason:
        "The official listing (asx_announcements) was read back to 2024-11-02 and holds no annual report or full-year results.",
    },
    current_period: NO_CURRENT_PERIOD,
    reporting_periods: {
      latest_annual: null,
      latest_interim: null,
      latest_quarter: null,
      latest_current_period: null,
    },
    slots: {},
    derived: [],
    conflicts: [],
  });
}

// Item 20 — a proved pre-revenue developer: the professional report names the stage and
// revenue is "pre-revenue / not applicable yet", never a missing figure.
const DEV_STAGE_REPORT_ID = "00000000-0000-0000-0000-0000000001a0";

function mockDevStageReport(id) {
  const base = mockStatementsReportB(id);
  const content = sampleReportContent({ withCouncil: true });
  content.missing_information.missing_items.value.push({
    field: "fundamentals.revenue",
    source: "company_snapshot",
  });
  content.missing_information.total_missing_items += 1;
  base.content_markdown = finalReportMarkdown(content);
  const v3 = base.source_summary_json.v3_research;
  v3.professional_research = professionalResearchPayload();
  v3.professional_research.subject = {
    ticker: "EXRTEST",
    exchange: "AU",
    name: "Example Resources Test Issuer",
    stage: "development_stage_resource",
  };
  v3.stage = {
    stage: "development_stage_resource",
    signals: ["development_stage_resource"],
    basis: ["P1: no revenue line in the FY2025 statements, which report a loss"],
  };
  v3.financial_statements_state.revenue_status = {
    state: "pre_revenue",
    label: "Revenue: pre-revenue / not applicable yet",
    note: "Revenue and margins are not applicable yet; this is a stage, not a missing figure.",
  };
  return base;
}

function mockScopeReport(id, { basisChangeNote = null, agentsFailed = 0 } = {}) {
  const base = mockReport(id);
  base.title =
    "LLM Council Analysis Draft — CFRTEST — Segment Reporting Test Issuer [MOCK DATA]";
  base.company_id = SCOPE_COMPANY_ID;
  base.created_at = "2026-08-28T10:00:00Z";
  base.updated_at = "2026-08-28T10:00:00Z";

  const rc = sampleReportContent({ withCouncil: true });
  rc.executive_summary.company_name = "Segment Reporting Test Issuer";
  rc.executive_summary.ticker = "CFRTEST";
  rc.company_identity.legal_name.value = "Segment Reporting Test Issuer";
  rc.company_identity.ticker.value = "CFRTEST";

  // GROUP figures. The consolidated slots, as the report layer fills them.
  rc.financial_snapshot = {
    type: "financial_snapshot",
    human_review_required: true,
    source_tier: "T1_primary_filing",
    reporting_periods: {
      latest_annual: { value: "FY2026", provenance: "sourced_fact" },
      latest_current_period: { value: "Q1 FY2027", provenance: "sourced_fact" },
    },
    revenue_primary_filing: {
      value: "22,400",
      numeric_value: 22400,
      currency: "EUR",
      scale: "million",
      period: "FY2026",
      scope: "group",
      provenance: "sourced_fact",
      source_tier: "T1_primary_filing",
      confidence: "high",
    },
    operating_profit_primary_filing: {
      value: "4,500",
      numeric_value: 4500,
      currency: "EUR",
      scale: "million",
      period: "FY2026",
      scope: "group",
      provenance: "sourced_fact",
      source_tier: "T1_primary_filing",
      confidence: "high",
    },
    operating_margin_primary_filing: {
      value: "20.1",
      numeric_value: 20.1,
      unit: "%",
      period: "FY2026",
      scope: "group",
      provenance: "sourced_fact",
      source_tier: "T1_primary_filing",
      confidence: "high",
    },
    revenue_current_period: {
      value: "6,300",
      numeric_value: 6300,
      currency: "EUR",
      scale: "million",
      period: "Q1 FY2027",
      scope: "group",
      period_basis: "quarter",
      provenance: "sourced_fact",
      source_tier: "T1_primary_filing",
      confidence: "high",
    },
  };

  // The SEGMENT series, alongside the Group one. Two periods each, which is
  // what the history reconstructor requires before it emits a series at all.
  rc.historical_trends = {
    type: "historical_trends",
    available: true,
    max_periods: 5,
    series: {
      value: [
        {
          metric: "operating_profit",
          scope: "group",
          scope_type: "group",
          period_type: "annual",
          currency: "EUR",
          unit: "EUR million",
          comparability: "comparable",
          completeness: "complete",
          missing_periods: [],
          periods: [
            { period: "FY2025", value: 4200 },
            { period: "FY2026", value: 4500 },
          ],
        },
        {
          metric: "operating_profit",
          scope: "Jewellery Maisons",
          scope_type: "segment",
          period_type: "annual",
          currency: "EUR",
          unit: "EUR million",
          comparability: "comparable",
          completeness: "complete",
          missing_periods: [],
          periods: [
            { period: "FY2025", value: 4780 },
            { period: "FY2026", value: 5037 },
          ],
        },
        {
          metric: "operating_profit",
          scope: "Specialist Watchmakers",
          scope_type: "segment",
          period_type: "annual",
          currency: "EUR",
          unit: "EUR million",
          comparability: "comparable",
          completeness: "complete",
          missing_periods: [],
          periods: [
            { period: "FY2025", value: 203 },
            { period: "FY2026", value: 107 },
          ],
        },
        {
          metric: "operating_margin",
          scope: "Specialist Watchmakers",
          scope_type: "segment",
          period_type: "annual",
          currency: null,
          unit: "%",
          comparability: "comparable",
          completeness: "complete",
          missing_periods: [],
          periods: [
            { period: "FY2025", value: 6.1 },
            { period: "FY2026", value: 3.4 },
          ],
        },
      ],
      provenance: "sourced_fact",
    },
    human_review_required: true,
  };

  if (basisChangeNote) rc.financial_snapshot.basis_change_note = basisChangeNote;
  base.content_markdown = finalReportMarkdown(rc);
  base.source_summary_json = {
    total_sources: 3,
    total_citations: 2,
    llm_council: {
      llm_used: true,
      council_version: "v1",
      provider: "fake",
      model: "fake-council-model",
      evidence_pack_version: "v1",
      evidence_item_count: 6,
      agents_completed: 8 - agentsFailed,
      agents_failed: agentsFailed,
      agents_skipped: 0,
      committee_label: "requires_more_evidence",
      agents: [
        // MUST SURVIVE — correctly scoped, and each one contradicts the GROUP
        // figure for its metric, which is exactly why the old guard killed it.
        scopeCouncilAgent(
          "financial_analyst",
          [
            "Specialist Watchmakers operating profit was EUR 107m in FY2026.",
            "The Specialist Watchmakers operating margin was 3.4% in FY2026.",
            "Jewellery Maisons operating profit was EUR 5,037m in FY2026.",
            "Group operating profit was EUR 4,500m in FY2026.",
          ],
          [
            "Specialist Watchmakers operating profit of EUR 107m is a small fraction of the group total, so the division is not what drives consolidated earnings.",
          ],
          "The consolidated result is carried by the jewellery division; the watch division is close to break-even.",
        ),
        // MUST BE CAUGHT — the number is real, the SCOPE it is attached to is
        // not. A guard that only knew Group figures could not tell these two
        // classes apart, and it suppressed the first while passing nothing.
        scopeCouncilAgent(
          "red_team",
          [
            "Group operating profit was EUR 107m in FY2026.",
            "The group operating margin was 3.4% in FY2026.",
          ],
          [],
          "The positive reading rests on one division holding its margin.",
        ),
        {
          agent_name: "committee_chair",
          status: "completed",
          summary:
            "The consolidated result is carried by one division; the watch division is close to break-even.",
          key_points: [],
          implications: [],
          risks_or_gaps: [],
          unsupported_claims: [],
          safety_notes: [],
          synthesis: {
            fundamental_setup: "mixed",
            strongest_positive_evidence: [
              "Jewellery Maisons operating profit of EUR 5,037m in FY2026 exceeds the group total, so the other divisions are a net drag rather than a contributor.",
            ],
            strongest_negative_evidence: [
              "Specialist Watchmakers operating margin fell to 3.4% in FY2026, leaving the division with almost no cushion.",
            ],
            resilience_factors: [
              "The jewellery division's margin absorbs the watch division's losses at the group level.",
            ],
            fragility_factors: [
              "Group profitability depends on a single division holding its margin.",
            ],
            key_debate:
              "Whether the watch division's FY2026 operating profit of EUR 107m is cyclical or structural.",
            what_would_strengthen: [
              "A recovery in Specialist Watchmakers operating profit above the EUR 203m it earned in FY2025.",
            ],
            what_would_weaken: [
              "A further fall in the Specialist Watchmakers operating margin below 3.4%.",
            ],
            what_to_watch: [
              "Specialist Watchmakers operating profit in the next annual period.",
            ],
          },
        },
      ],
    },
  };
  return base;
}

// QA campaign 2026-11: a report whose annual figures predate a change of basis (a
// spin-off recast and a share consolidation) and whose council lost one agent.
const BASIS_REPORT_ID = "00000000-0000-0000-0000-0000000000b7";

function mockBasisChangeReport(id) {
  return mockScopeReport(id, {
    agentsFailed: 1,
    basisChangeNote:
      "The annual figures predate a change of basis. The latest 10-Q restates revenue " +
      "for 2025-07-01 to 2025-09-30 from 9,437m to 4,929m (-47.8%): a recast perimeter. " +
      "Diluted EPS for the same quarter moved from 2.86 to 5.71 with net income " +
      "unchanged: a 1-for-2 share consolidation.",
  });
}

// ---------------------------------------------------------------------------
// A LEGACY report whose bull/bear are written in implementation vocabulary
// ---------------------------------------------------------------------------
//
// The clean report used to render `bull_case` / `bear_case` verbatim from the
// deterministic layer. On live PNDORA / CFR / MRNA reports those slots name
// source tiers, provider states and machine field paths, so the argument a
// reader was shown for owning a business included the sentence that an ISIN
// had not been sourced.
//
// This report has NO council at all, which is the case the legacy fallback
// exists for. Its prose must still render — routed, and with the
// implementation vocabulary translated.
const LEGACY_TECH_REPORT_ID = "00000000-0000-0000-0000-0000000000a6";

function mockLegacyTechnicalReport(id) {
  const base = mockReport(id);
  base.title =
    "Internal Analysis Draft — IBTEST — legacy deterministic prose [MOCK DATA]";
  base.company_id = null;
  base.created_at = "2026-06-01T10:00:00Z";
  base.updated_at = "2026-06-01T10:00:00Z";

  const rc = sampleReportContent({ withCouncil: false });
  rc.bull_case = {
    type: "bull_case",
    available: true,
    positive_thesis_points: {
      value: [
        "Revenue is supported at T1_primary_filing and grew for a fifth consecutive year.",
        "Owned retail is the largest channel by revenue in the segment table.",
      ],
      provenance: "model_interpretation",
    },
    potential_tailwinds: {
      value: ["Input costs eased in the period covered by the issuer_primary_document."],
      provenance: "model_interpretation",
    },
    confidence_level: { value: "medium", provenance: "model_interpretation" },
  };
  rc.bear_case = {
    type: "bear_case",
    available: true,
    negative_thesis_points: {
      value: [
        "Discretionary demand is cyclical in the issuer's stated end markets.",
        "Valuation inputs are at T6_model_estimate and free_real_not_sourced.",
      ],
      provenance: "model_interpretation",
    },
    key_unknowns: {
      value: [
        "Blocking gap: Required field missing: identity.isin",
        "fundamentals.ebitda_mln",
      ],
      provenance: "missing_data",
    },
    confidence_level: { value: "low", provenance: "model_interpretation" },
  };
  base.content_markdown = finalReportMarkdown(rc);
  base.source_summary_json = { total_sources: 1, total_citations: 0 };
  return base;
}

// ---------------------------------------------------------------------------
// Async company-research jobs (in-memory, per mock-backend process)
// ---------------------------------------------------------------------------

const COMPANY_JOB_STAGES = [
  ["queued", "Queued"],
  ["company_identity", "Resolving the company's identity"],
  ["source_discovery", "Locating the issuer's sources"],
  ["primary_document_ingestion", "Reading the issuer's own documents"],
  ["financial_extraction", "Extracting period-labelled financial facts"],
  ["evidence_validation", "Validating and citing the evidence"],
  ["council_analysis", "Running the research council"],
  ["final_report_assembly", "Assembling the research report"],
  ["completed", "Complete"],
];

const COMPANY_JOBS = new Map();
let companyJobSeq = 0;

const COMPANY_JOB_DISCLAIMER =
  "INTERNAL USE ONLY. NOT INVESTMENT ADVICE. NOT A PUBLIC RECOMMENDATION. " +
  "No rating, price target, fair value or return projection is produced. " +
  "Human review is required before any use.";

function companyJobPayload(job) {
  const index = COMPANY_JOB_STAGES.findIndex(([key]) => key === job.stage);
  return {
    job_id: job.job_id,
    status: job.status,
    stage: job.stage,
    stage_label:
      (COMPANY_JOB_STAGES.find(([key]) => key === job.stage) ?? [])[1] ??
      job.stage,
    stages: COMPANY_JOB_STAGES.map(([key, label], i) => ({
      key,
      label,
      complete: i < index,
      current: i === index,
    })),
    company: job.company,
    provider_name: job.provider_name,
    started_at: job.started_at,
    completed_at: job.completed_at,
    workflow_status: job.status === "completed" ? "completed" : null,
    error: null,
    recoverable: null,
    interrupted_reason: null,
    analysis_report_id: job.analysis_report_id,
    agent_run_id: "aaaaaaaa-0000-0000-0000-000000000001",
    legacy_draft_report_id: null,
    report: job.analysis_report_id
      ? {
          report_id: job.analysis_report_id,
          report_kind: "final",
          llm_used: true,
          schema_valid: true,
          safety_valid: true,
        }
      : null,
    warnings: [],
    message:
      job.status === "completed"
        ? `Research complete for ${job.company.ticker}. Internal draft only — human review required.`
        : "Research is running on the server. Internal draft only — human review required.",
    human_review_required: true,
    disclaimer: COMPANY_JOB_DISCLAIMER,
  };
}

function newCompanyJob(company, providerName) {
  companyJobSeq += 1;
  const job = {
    job_id: `00000000-0000-0000-0000-00000000f${String(companyJobSeq).padStart(3, "0")}`,
    status: "pending",
    stage: "queued",
    polls: 0,
    company: {
      id: company.id,
      ticker: company.ticker,
      exchange: company.exchange,
      name: company.name,
    },
    provider_name: providerName ?? "free_real",
    started_at: new Date().toISOString(),
    completed_at: null,
    analysis_report_id: null,
  };
  COMPANY_JOBS.set(job.job_id, job);
  return companyJobPayload(job);
}

/** Advance one stage per poll, so the UI's progress path is deterministic. */
function advanceCompanyJob(job, { advance = true } = {}) {
  if (advance && job.status !== "completed") {
    job.polls += 1;
    const next = Math.min(job.polls, COMPANY_JOB_STAGES.length - 1);
    job.stage = COMPANY_JOB_STAGES[next][0];
    job.status = job.stage === "completed" ? "completed" : "running";
    if (job.status === "completed") {
      job.completed_at = new Date().toISOString();
      job.analysis_report_id = PERIODS_REPORT_ID;
    }
  }
  return companyJobPayload(job);
}

const DISC =
  "INTERNAL ADMIN USE ONLY. NOT INVESTMENT ADVICE. NOT A PUBLIC RECOMMENDATION.";

// ---------------------------------------------------------------------------
// Run-level discovery council review (Phase 28B)
//
// The user-facing discovery page reads this EXISTING review and starts the
// EXISTING job — it defines no council of its own. The fixture therefore has
// to carry the whole persisted shape: the chair's buckets, every agent's own
// candidate notes (which is the only honest basis for showing disagreement),
// the run-level claims, and the gaps.
// ---------------------------------------------------------------------------

const COUNCIL_DISCLAIMER =
  "Internal, citation-bound discovery-run research aid. NOT investment advice " +
  "and NOT a public recommendation. No rating, no valuation conclusion, and no " +
  "return projection is produced. Every claim cites bounded run/candidate " +
  "evidence; human review is required.";

function discoveryCouncilReview(runId) {
  return {
    run_id: runId,
    status: "completed",
    review_available: true,
    llm_used: true,
    council_version: "v1",
    provider: "fake",
    model: "fake-discovery-council-model",
    evidence_pack_version: "v1",
    evidence_item_count: 11,
    candidate_count: 3,
    agents_completed: 8,
    agents_failed: 0,
    agents_skipped: 0,
    run_quality: "adequate",
    candidates_to_research_next: [
      {
        candidate_ref: "C1",
        candidate_id: "cccccccc-0000-0000-0000-000000000001",
        ticker: "KER",
        exchange: "PA",
        rationale:
          "Most complete evidence package in the cohort and the only candidate with a current-period filing retrieved.",
        confidence: "medium",
        upside_drivers: [
          "Owned retail is the largest and fastest-growing channel in its segment table.",
        ],
        downside_drivers: [
          "Fixed occupancy cost in owned retail inverts the operating leverage in a downturn.",
        ],
        resilience: "Positive free cash flow in every reported year.",
        key_financial_signal: "FCF conversion of 68% of operating cash flow.",
        strongest_dimension: "cash_generation",
        // V3.19.11 — what the reader asked for that is still unverified here.
        unverified_constraints: ["growth"],
      },
      {
        candidate_ref: "C3",
        candidate_id: "cccccccc-0000-0000-0000-000000000003",
        ticker: "MC",
        exchange: "PA",
        rationale:
          "Segment disclosure is granular enough to test the thesis directly.",
        confidence: "low",
        upside_drivers: [
          "Segment disclosure is granular enough to attribute growth to a division.",
        ],
        downside_drivers: [
          "Concentration in one end market carries the whole thesis.",
        ],
        resilience: "Net cash position absorbs a demand slowdown without refinancing.",
        key_financial_signal: "Operating margin above 20% at group level.",
        strongest_dimension: "business_quality",
      },
    ],
    candidates_to_monitor: [
      {
        candidate_ref: "C2",
        candidate_id: "cccccccc-0000-0000-0000-000000000002",
        ticker: "RMS",
        exchange: "PA",
        rationale: "No fundamentals were sourced; revisit once a filing lands.",
        confidence: "medium",
        upside_drivers: [
          "Brand pricing power is visible in the gross margin.",
        ],
        downside_drivers: [
          "No fundamentals were sourced, so nothing about cash generation is established.",
        ],
        resilience: "Not assessed — no financial statements retrieved.",
        key_financial_signal: "Not sourced.",
        strongest_dimension: "evidence_confidence",
      },
    ],
    candidates_to_reject: [],
    candidates_insufficient_data: [],
    evidence_gaps: [
      "No candidate has an independently sourced current-period balance sheet.",
      "Sell-side coverage depth is unavailable for every candidate in this cohort.",
    ],
    next_source_tasks: [
      "Retrieve the Euronext regulated-information feed for each candidate.",
    ],
    warnings: [],
    safety_valid: true,
    human_review_required: true,
    publication_ready: false,
    created_at: "2026-08-30T12:00:00Z",
    disclaimer: COUNCIL_DISCLAIMER,
    agent_outputs: {
      run_coordinator: {
        agent_name: "run_coordinator",
        status: "completed",
        summary:
          "Three candidates were screened against a European luxury-goods description. All three are French-listed, so the cohort matches the description but not its breadth.",
        candidate_notes: [],
        run_notes: [
          {
            claim: "All three candidates are listed on the same venue.",
            citation_ids: ["R1"],
            confidence: "high",
          },
        ],
        evidence_gaps: [],
        unsupported_claims: [],
        safety_notes: [],
        next_source_tasks: [],
      },
      candidate_prioritization: {
        agent_name: "candidate_prioritization",
        status: "completed",
        summary:
          "KER carries the most complete evidence; MC is close behind on disclosure granularity; RMS has no sourced fundamentals.",
        candidate_notes: [
          {
            candidate_ref: "C1",
            ticker: "KER",
            exchange: "PA",
            internal_action: "research_next",
            rationale: "Most complete data coverage in the cohort.",
            citation_ids: ["C1"],
            confidence: "medium",
            upside_drivers: [
              "Owned retail is the largest and fastest-growing channel in its segment table.",
            ],
            downside_drivers: [
              "Fixed occupancy cost in owned retail inverts the operating leverage in a downturn.",
            ],
            resilience: "Positive free cash flow in every reported year.",
            key_financial_signal: "FCF conversion of 68% of operating cash flow.",
            strongest_dimension: "cash_generation",
          },
          {
            candidate_ref: "C2",
            ticker: "RMS",
            exchange: "PA",
            internal_action: "monitor_for_evidence",
            rationale: "Fundamentals were not sourced.",
            citation_ids: ["C2"],
            confidence: "medium",
            upside_drivers: [
              "Brand pricing power is visible in the gross margin.",
            ],
            downside_drivers: [
              "No fundamentals were sourced, so nothing about cash generation is established.",
            ],
            resilience: "Not assessed — no financial statements retrieved.",
            key_financial_signal: "Not sourced.",
            strongest_dimension: "evidence_confidence",
          },
          {
            candidate_ref: "C3",
            ticker: "MC",
            exchange: "PA",
            internal_action: "research_next",
            rationale: "Segment disclosure supports a direct thesis test.",
            citation_ids: ["C3"],
            confidence: "low",
            upside_drivers: [
              "Segment disclosure is granular enough to attribute growth to a division.",
            ],
            downside_drivers: [
              "Concentration in one end market carries the whole thesis.",
            ],
            resilience: "Net cash position absorbs a demand slowdown without refinancing.",
            key_financial_signal: "Operating margin above 20% at group level.",
            strongest_dimension: "business_quality",
          },
        ],
        run_notes: [],
        evidence_gaps: [],
        unsupported_claims: [],
        safety_notes: [],
        next_source_tasks: [],
      },
      novelty_coverage: {
        agent_name: "novelty_coverage",
        status: "completed",
        summary:
          "None of the three looks under-researched: all are large, widely followed issuers on a major venue.",
        candidate_notes: [],
        run_notes: [],
        evidence_gaps: ["Coverage-depth proxies are unavailable for this cohort."],
        unsupported_claims: [],
        safety_notes: [],
        next_source_tasks: [],
      },
      diversity_anti_convergence: {
        agent_name: "diversity_anti_convergence",
        status: "completed",
        summary:
          "The cohort is concentrated in one country and one venue, so differences between candidates are within-market rather than structural.",
        candidate_notes: [],
        run_notes: [
          {
            claim: "Three of three candidates are French-listed.",
            citation_ids: ["R1", "C1"],
            confidence: "high",
          },
        ],
        evidence_gaps: [],
        unsupported_claims: [],
        safety_notes: [],
        next_source_tasks: [],
      },
      evidence_sufficiency: {
        agent_name: "evidence_sufficiency",
        status: "completed",
        summary:
          "Only KER has enough sourced evidence for a full analysis today. MC needs a filing retrieved first.",
        candidate_notes: [
          {
            candidate_ref: "C1",
            ticker: "KER",
            exchange: "PA",
            internal_action: "research_next",
            rationale: "A current-period filing was retrieved.",
            citation_ids: ["C1"],
            confidence: "high",
            upside_drivers: [
              "Owned retail is the largest and fastest-growing channel in its segment table.",
            ],
            downside_drivers: [
              "Fixed occupancy cost in owned retail inverts the operating leverage in a downturn.",
            ],
            resilience: "Positive free cash flow in every reported year.",
            key_financial_signal: "FCF conversion of 68% of operating cash flow.",
            strongest_dimension: "cash_generation",
          },
          {
            // The SAME candidate the prioritisation analyst put in
            // research_next. Two agents, two bands — a real disagreement, and
            // the only kind this product is allowed to show.
            candidate_ref: "C3",
            ticker: "MC",
            exchange: "PA",
            internal_action: "insufficient_data",
            rationale: "No primary document was retrieved for this issuer.",
            citation_ids: ["C3"],
            confidence: "medium",
            upside_drivers: [
              "Segment disclosure is granular enough to attribute growth to a division.",
            ],
            downside_drivers: [
              "Concentration in one end market carries the whole thesis.",
            ],
            resilience: "Net cash position absorbs a demand slowdown without refinancing.",
            key_financial_signal: "Operating margin above 20% at group level.",
            strongest_dimension: "business_quality",
          },
        ],
        run_notes: [],
        evidence_gaps: [],
        unsupported_claims: [],
        safety_notes: [],
        next_source_tasks: [],
      },
      risk_gatekeeper: {
        agent_name: "risk_gatekeeper",
        status: "completed",
        summary:
          "Nothing in the cohort should be gated on governance grounds. The gating risk is stale data, not disclosure quality.",
        candidate_notes: [],
        run_notes: [],
        evidence_gaps: [],
        unsupported_claims: [],
        safety_notes: [],
        next_source_tasks: [],
      },
      run_red_team: {
        agent_name: "run_red_team",
        status: "completed",
        summary:
          "This result is the obvious one: three of the largest names in the sector. A screen that returns only mega-caps has not narrowed anything.",
        candidate_notes: [],
        run_notes: [
          {
            claim: "No candidate below large-cap scale entered the cohort.",
            citation_ids: ["R1"],
            confidence: "medium",
          },
        ],
        evidence_gaps: [],
        unsupported_claims: [],
        safety_notes: [],
        next_source_tasks: [],
      },
      discovery_chair: {
        agent_name: "discovery_chair",
        status: "completed",
        summary:
          "The cohort matches the description but not its breadth: three large French-listed issuers, differing mainly in how much evidence was retrieved rather than in what they do. KER is the strongest candidate for deeper research on evidence completeness alone; MC is worth research if a filing can be retrieved first, and the council did not agree on that. RMS should wait for fundamentals.",
        candidate_notes: [
          {
            candidate_ref: "C1",
            ticker: "KER",
            exchange: "PA",
            internal_action: "research_next",
            rationale:
              "Most complete evidence package in the cohort and the only candidate with a current-period filing retrieved.",
            citation_ids: ["C1"],
            confidence: "medium",
            upside_drivers: [
              "Owned retail is the largest and fastest-growing channel in its segment table.",
            ],
            downside_drivers: [
              "Fixed occupancy cost in owned retail inverts the operating leverage in a downturn.",
            ],
            resilience: "Positive free cash flow in every reported year.",
            key_financial_signal: "FCF conversion of 68% of operating cash flow.",
            strongest_dimension: "cash_generation",
          },
          {
            candidate_ref: "C3",
            ticker: "MC",
            exchange: "PA",
            internal_action: "research_next",
            rationale:
              "Segment disclosure is granular enough to test the thesis directly.",
            citation_ids: ["C3"],
            confidence: "low",
            upside_drivers: [
              "Segment disclosure is granular enough to attribute growth to a division.",
            ],
            downside_drivers: [
              "Concentration in one end market carries the whole thesis.",
            ],
            resilience: "Net cash position absorbs a demand slowdown without refinancing.",
            key_financial_signal: "Operating margin above 20% at group level.",
            strongest_dimension: "business_quality",
          },
          {
            candidate_ref: "C2",
            ticker: "RMS",
            exchange: "PA",
            internal_action: "monitor_for_evidence",
            rationale: "No fundamentals were sourced; revisit once a filing lands.",
            citation_ids: ["C2"],
            confidence: "medium",
            upside_drivers: [
              "Brand pricing power is visible in the gross margin.",
            ],
            downside_drivers: [
              "No fundamentals were sourced, so nothing about cash generation is established.",
            ],
            resilience: "Not assessed — no financial statements retrieved.",
            key_financial_signal: "Not sourced.",
            strongest_dimension: "evidence_confidence",
          },
        ],
        run_notes: [
          {
            claim:
              "Evidence completeness, not business quality, is what separates these candidates today.",
            citation_ids: ["C1", "C2", "C3"],
            confidence: "medium",
          },
        ],
        evidence_gaps: [],
        unsupported_claims: [],
        safety_notes: [],
        next_source_tasks: [
          "Retrieve the Euronext regulated-information feed for each candidate.",
        ],
        run_quality: "adequate",
      },
    },
  };
}

// Which runs already carry a persisted review. The luxury run does — that is
// the "read what exists" path. The defense run does not, which is the "the
// council has not run, and the page must not start it by itself" path. A POST
// moves a run into this set, so the trigger is testable end to end.
const COUNCIL_REVIEWED_RUNS = new Set([
  THESIS_RUN_IDS["European luxury goods companies"],
  W8B_RUN_ID,
]);

const KNOWN_RUN_IDS = new Set(Object.values(THESIS_RUN_IDS));

const THESIS_BY_RUN_ID = Object.fromEntries(
  Object.entries(THESIS_RUN_IDS)
    .filter(([thesis]) => thesis !== "__default")
    .map(([thesis, id]) => [id, thesis]),
);

/** One screening candidate. Scores are internal research-priority only. */
function mockCandidate(runId, overrides) {
  return {
    id: "cccccccc-0000-0000-0000-000000000000",
    discovery_run_id: runId,
    ticker: "KER",
    exchange: "PA",
    company_name: "Kering SA",
    sector: "Consumer Discretionary",
    industry: "Luxury Goods",
    country: "France",
    candidate_score: 0.0,
    candidate_score_grade: "data_insufficient",
    rank: 1,
    momentum_score: 0,
    fundamentals_score: 0,
    catalyst_score: 4,
    source_quality_score: 21,
    data_completeness_score: 0,
    risk_penalty_score: 26,
    labels_json: [],
    score_explanation:
      "Internal prioritization score only. It ranks a candidate for internal human research triage and implies no investment action.",
    momentum_label: null,
    catalyst_coverage_status: "none_found",
    latest_catalyst_date: null,
    positive_catalyst_count: 0,
    high_strength_catalyst_count: 0,
    press_release_event_count: 0,
    news_event_count: 0,
    filing_event_count: 0,
    primary_or_regulator_event_count: 0,
    aggregator_only_event_count: 0,
    source_quality: "weak",
    missing_info_count: 24,
    blocking_gap_count: 30,
    analysis_report_id: null,
    agent_run_id: null,
    human_review_required: true,
    is_public: false,
    safety_valid: true,
    schema_valid: false,
    created_at: "2026-08-29T10:00:00Z",
    disclaimer: DISC,
    ...overrides,
  };
}

/** The run envelope, shaped like DiscoveryRunRead. */
function mockThesisRun(runId, thesis) {
  return {
    id: runId,
    status: "pending",
    mode: "thesis",
    provider_name: "free_real",
    universe_source: "thesis_generated",
    universe_count: 2,
    requested_tickers: ["KER", "RMS"],
    thesis_text: thesis,
    parsed_thesis_json: null,
    universe_json: null,
    processed_count: 0,
    candidate_count: 0,
    error_count: 0,
    lookback_days: 90,
    warnings: [],
    warning_groups: [],
    config_json: { mode: "thesis" },
    safety_notes: { internal_only: true, no_recommendation: true },
    created_by: null,
    human_review_required: true,
    started_at: null,
    completed_at: null,
    created_at: "2026-08-29T10:00:00Z",
    updated_at: "2026-08-29T10:00:00Z",
    is_async: true,
    progress_pct: 0,
    disclaimer: DISC,
  };
}

function mockCompany(id, ticker, exchange, name) {
  return {
    id,
    ticker,
    exchange,
    name,
    country: null,
    region: null,
    sector: null,
    industry: null,
    market_cap: null,
    currency: null,
    website: null,
    description: null,
    status: "active",
    created_at: "2026-07-15T10:00:00Z",
    updated_at: "2026-07-15T10:00:00Z",
  };
}

// Two REAL issuer identities plus the generic fixture. The real ones exist so
// the contract tests can assert that the exact selected company travels to the
// backend — the failure they guard against is a selected company arriving as a
// different one.
const PNDORA_ID = "00000000-0000-0000-0000-0000000000b3";
const CFR_ID = "00000000-0000-0000-0000-0000000000b4";

const MOCK_COMPANIES = [
  mockCompany(PNDORA_ID, "PNDORA", "CO", "Pandora A/S"),
  mockCompany(CFR_ID, "CFR", "SW", "Compagnie Financiere Richemont SA"),
  mockCompany(
    IBTEST_COMPANY_ID,
    "IBTEST",
    "NASDAQ",
    "InvestingBuddy Test Company",
  ),
  mockCompany(IBTWO_COMPANY_ID, "IBTWO", "CO", "InvestingBuddy Second Company"),
];

function send(res, status, body) {
  res.writeHead(status, { "Content-Type": "application/json" });
  res.end(JSON.stringify(body));
}

// ── Offline GitHub OAuth stand-in ──────────────────────────────────────────
//
// The sign-in corrective is about what happens when ONE authorization code
// reaches our callback more than once, so the tests have to be run against a
// provider that enforces the real rule: a code works exactly once and every
// later exchange is rejected with `bad_verification_code`. That is what this
// implements. Without it a test could only assert against a mock of our own
// behaviour, which is not evidence of anything.
//
// Reached only when AUTH_TEST_MODE=true AND AUTH_GITHUB_TEST_BASE_URL points
// here (see src/lib/auth/github-endpoints.ts). No real GitHub credential,
// token or code exists anywhere in this file — every value below is an obvious
// fake.
const GITHUB_ACCOUNTS = {
  "test-admin@example.com": { login: "test-admin", name: "Test Admin" },
  "outsider@example.com": { login: "outsider", name: "Outsider" },
};

/** Codes handed out by the authorize step and not yet exchanged. */
const githubUnusedCodes = new Map(); // code -> email
/** Codes already exchanged — kept so a replay is rejected, as GitHub does. */
const githubSpentCodes = new Set();
/** Access tokens minted by a successful exchange. */
const githubTokens = new Map(); // token -> email

function readJsonBody(req) {
  return new Promise((resolve) => {
    let raw = "";
    req.on("data", (chunk) => (raw += chunk));
    req.on("end", () => {
      try {
        resolve(JSON.parse(raw || "{}"));
      } catch {
        resolve({});
      }
    });
  });
}

function handleMockGithub(req, res, url, path) {
  // Authorize: stands in for the user approving the app. Mints a one-time code
  // and bounces straight back to the caller's redirect_uri, state intact.
  if (path === "/login/oauth/authorize") {
    const email = url.searchParams.get("ib_test_email") ?? "test-admin@example.com";
    const redirectUri = url.searchParams.get("redirect_uri") ?? "";
    const state = url.searchParams.get("state") ?? "";
    const code = `fake-authorization-code-${randomUUID()}`;
    githubUnusedCodes.set(code, email);
    const back = new URL(redirectUri);
    back.searchParams.set("code", code);
    back.searchParams.set("state", state);
    res.writeHead(302, { Location: back.toString(), "Cache-Control": "no-store" });
    res.end();
    return true;
  }

  // Token exchange: single-use, exactly like the real endpoint. Note the 200 —
  // GitHub reports OAuth failures with an `error` slug in a 200 body.
  if (path === "/login/oauth/access_token") {
    readJsonBody(req).then((body) => {
      const code = String(body.code ?? "");
      if (githubUnusedCodes.has(code)) {
        const email = githubUnusedCodes.get(code);
        githubUnusedCodes.delete(code);
        githubSpentCodes.add(code);
        const token = `fake-access-token-${randomUUID()}`;
        githubTokens.set(token, email);
        return send(res, 200, { access_token: token, token_type: "bearer" });
      }
      // GitHub answers a spent code and an unknown code with the same slug.
      return send(res, 200, {
        error: "bad_verification_code",
        error_description: "The code passed is incorrect or expired.",
      });
    });
    return true;
  }

  if (path === "/user" || path === "/user/emails") {
    const auth = req.headers.authorization ?? "";
    const email = githubTokens.get(auth.replace(/^Bearer /, ""));
    if (!email) {
      send(res, 401, { message: "Bad credentials" });
    } else if (path === "/user") {
      const account = GITHUB_ACCOUNTS[email] ?? { login: email, name: email };
      // `email` deliberately null so the /user/emails fallback is exercised.
      send(res, 200, { login: account.login, name: account.name, email: null });
    } else {
      send(res, 200, [{ email, primary: true, verified: true }]);
    }
    return true;
  }

  // Test-only introspection: how many times each code was exchanged. Lets a
  // spec assert that our server never spent one code twice.
  if (path === "/__spent_codes") {
    send(res, 200, { spent: githubSpentCodes.size });
    return true;
  }

  return false;
}

// ── V3.21.2 — team watchlists and monitoring signals ─────────────────────
const WATCHLIST_REPORT_ID = "00000000-0000-0000-0000-0000000021a2";
const WL_SHORTLIST_ID = "21a20000-0000-4000-8000-000000000001";
const WL_WATCHLIST_ID = "21a20000-0000-4000-8000-000000000002";
const WL_COMPANY_ID = "21a20000-0000-4000-8000-0000000000c1";
const WL_ENTRY_ID = "21a20000-0000-4000-8000-0000000000e1";
const WL_SIGNAL_GAP = "21a20000-0000-4000-8000-0000000000a1";
const WL_SIGNAL_DOC = "21a20000-0000-4000-8000-0000000000b2";

function wlSignal(id, kind, summary, extra = {}) {
  return {
    id,
    company_id: WL_COMPANY_ID,
    kind,
    summary,
    status: "open",
    relates_to_question_key: null,
    relates_to_run_id: null,
    source_ref: null,
    detail: {},
    observed_at: "2026-11-22T03:00:00Z",
    acknowledged_at: null,
    material: true,
    ...extra,
  };
}

const WL_SIGNALS = [
  wlSignal(
    WL_SIGNAL_GAP,
    "missing_information",
    "The latest research record (as of 2026-11-01) still lists a blocking gap: no computed valuation range (ADR-099 fails closed).",
    { relates_to_question_key: "valuation_insufficient" },
  ),
  wlSignal(
    WL_SIGNAL_DOC,
    "new_document",
    "A document not seen at the last run was retrieved: https://www.sec.gov/Archives/powl-10q.htm",
    { material: false },
  ),
];

function wlSummary(id, name, entries, open) {
  return {
    id,
    name,
    description: `Team ${name.toLowerCase()}.`,
    is_active: true,
    is_team_list: true,
    created_at: "2026-11-22T00:00:00Z",
    entry_count: entries,
    open_signal_count: open,
  };
}

function handleWatchlists(req, res, url, path) {
  if (path === "/api/v1/watchlists" && req.method === "GET") {
    return send(res, 200, [
      wlSummary(WL_SHORTLIST_ID, "Shortlist", 1, 2),
      wlSummary(WL_WATCHLIST_ID, "Watchlist", 0, 0),
    ]);
  }
  const detail = /^\/api\/v1\/watchlists\/([^/]+)$/.exec(path);
  if (detail && req.method === "GET") {
    if (detail[1] === WL_SHORTLIST_ID) {
      return send(res, 200, {
        ...wlSummary(WL_SHORTLIST_ID, "Shortlist", 1, 2),
        entries: [
          {
            id: WL_ENTRY_ID,
            company_id: WL_COMPANY_ID,
            company: { id: WL_COMPANY_ID, ticker: "POWL", exchange: "NASDAQ", name: "Powell Industries" },
            note: "rank 1 of the grid run",
            source: "discovery_candidate",
            added_at: "2026-11-20T10:00:00Z",
            added_by_hash: "0".repeat(64),
            latest_record: {
              id: "21a20000-0000-4000-8000-0000000000d1",
              research_run_id: null,
              as_of: "2026-11-01",
              verdict: "WATCHLIST",
              verdict_meaning: "The thesis is plausible but the evidence is incomplete.",
              composite_score: 3.2,
            },
            open_signals: WL_SIGNALS,
          },
        ],
      });
    }
    if (detail[1] === WL_WATCHLIST_ID) {
      return send(res, 200, { ...wlSummary(WL_WATCHLIST_ID, "Watchlist", 0, 0), entries: [] });
    }
    return send(res, 404, { detail: "watchlist not found" });
  }
  const entries = /^\/api\/v1\/watchlists\/([^/]+)\/entries$/.exec(path);
  if (entries && req.method === "POST") {
    readJsonBody(req).then((body) =>
      send(res, 201, {
        entry_id: "21a20000-0000-4000-8000-0000000000e9",
        watchlist_id: entries[1],
        company_id: body.company_id ?? WL_COMPANY_ID,
        created: true,
      }),
    );
    return;
  }
  if (/^\/api\/v1\/watchlists\/[^/]+\/entries\/[^/]+$/.test(path) && req.method === "DELETE") {
    res.writeHead(204);
    return res.end();
  }
  if (path === "/api/v1/monitoring/signals" && req.method === "GET") {
    const status = url.searchParams.get("status") ?? "open";
    return send(res, 200, status === "open" || status === "all" ? WL_SIGNALS : []);
  }
  const ack = /^\/api\/v1\/monitoring\/signals\/([^/]+)\/acknowledge$/.exec(path);
  if (ack && req.method === "POST") {
    const sig = WL_SIGNALS.find((s) => s.id === ack[1]);
    if (!sig) return send(res, 404, { detail: "signal not found" });
    return send(res, 200, { ...sig, status: "acknowledged", acknowledged_at: "2026-11-22T09:00:00Z" });
  }
  if (path === "/api/v1/monitoring/run" && req.method === "POST") {
    return send(res, 200, {
      mode: "inline",
      job_id: null,
      created: null,
      result: { companies: 1, persisted: 2, reason: null },
    });
  }
  return send(res, 404, { detail: "Not found (mock backend)" });
}

const server = createServer((req, res) => {
  const url = new URL(req.url, `http://localhost:${PORT}`);
  const path = url.pathname;

  if (path.startsWith(MOCK_GITHUB_PREFIX)) {
    const handled = handleMockGithub(
      req,
      res,
      url,
      path.slice(MOCK_GITHUB_PREFIX.length) || "/",
    );
    if (handled) return;
    return send(res, 404, { message: "Not Found (mock github)" });
  }

  // V3.21.2 — team watchlists and monitoring (apps/api watchlists.py). STATELESS
  // fixtures: the suite runs fully parallel, so a spec asserts on the request the
  // page sent (page.route + fallback) rather than on state held here.
  if (handleMe(req, res, url, path, send)) return;
  if (path === `/api/v1/reports/${APPROVED_REPORT_ID}`) {
    return send(res, 200, {
      ...mockReport(APPROVED_REPORT_ID),
      company_id: WL_COMPANY_ID,
      review_status: "approved_internal",
    });
  }

  if (path.startsWith("/api/v1/watchlists") || path.startsWith("/api/v1/monitoring")) {
    return handleWatchlists(req, res, url, path);
  }

  if (path === "/health") {
    return send(res, 200, {
      status: "ok",
      version: "e2e-mock",
      environment: "test",
    });
  }

  // Open-web W8a — the admin web research audit (apps/api web_research_admin.py).
  // 404 for an unknown job/run, 503 when migration 042 is missing.
  const webAudit =
    /^\/api\/v1\/admin\/web-research\/(jobs|discovery-runs)\/([^/]+)$/.exec(path);
  if (webAudit) {
    const [, scope, id] = webAudit;
    const scopeName = scope === "jobs" ? "research_job" : "discovery_run";
    if (id === WR_SCHEMA_MISSING_ID) {
      return send(res, 503, {
        detail:
          "The web research provenance tables are not present in this environment. Migration 042 has not been applied here. This is a schema state, not a failure, and it is not answered with an empty audit.",
      });
    }
    if (id === WR_EMPTY_ID) {
      return send(res, 200, webResearchEmptyAudit(scopeName, id));
    }
    if (scope === "jobs" && id === WR_JOB_ID) {
      return send(res, 200, webResearchJobAudit(id));
    }
    if (scope === "discovery-runs" && id === WR_RUN_ID) {
      return send(res, 200, webResearchRunAudit(id));
    }
    return send(res, 404, {
      detail: scope === "jobs" ? "Research job not found" : "Discovery run not found",
    });
  }

  // Review events for the report detail page.
  const reviewEvents = /^\/api\/v1\/admin\/reports\/([^/]+)\/review-events$/.exec(
    path,
  );
  if (reviewEvents) {
    return send(res, 200, { items: [], total: 0 });
  }

  // Primary-document / OCR ingestion provenance for one report. The real
  // endpoint answers with an honest all-zero summary when a report had no
  // ingestion activity, so this must be a 200 rather than a 404.
  const primaryDocs = /^\/api\/v1\/reports\/([^/]+)\/primary-documents$/.exec(
    path,
  );
  if (primaryDocs) {
    const rid = primaryDocs[1];
    const hasDocs = rid === COUNCIL_REPORT_ID || rid === PERIODS_REPORT_ID;
    return send(res, 200, {
      report_id: rid,
      company_id: "00000000-0000-0000-0000-0000000000b1",
      agent_run_id: "aaaaaaaa-0000-0000-0000-000000000001",
      summary: {
        discovered_count: hasDocs ? 3 : 0,
        attempted_count: hasDocs ? 2 : 0,
        extracted_count: hasDocs ? 1 : 0,
        metadata_only_count: hasDocs ? 1 : 0,
        failed_count: 0,
        native_count: hasDocs ? 1 : 0,
        ocr_count: 0,
        validated_fact_count: hasDocs ? 52 : 0,
        fact_count_scope: "persisted_validated",
        fact_count_label: "persisted validated facts",
        fact_count_scope_definitions: {
          persisted_validated:
            "Facts persisted for this document that passed validation.",
        },
        reused_count: 0,
        evidence_reference_count: hasDocs ? 4 : 0,
      },
      documents: hasDocs
        ? [
            {
              attempt_id: "dddddddd-0000-0000-0000-000000000001",
              canonical_url: "https://example-issuer.test/annual-report-2025.pdf",
              title: "Annual Report 2025",
              source_type: "company_ir",
              source_tier: "T1_primary_filing",
              doc_kind: "annual_report",
              discovery_strategy: "issuer_document_domain",
              attempted_at: "2026-08-20T09:00:00Z",
              status: "extracted",
              failure_code: null,
              mime_type: "application/pdf",
              extraction_method: "native_pdf",
              page_count: 169,
              fetch_ms: 4210,
              extraction_ms: 18400,
              total_ms: 22610,
              pinned: false,
              content_hash: "sha256:mock",
              reused: false,
              excerpts: [],
              facts: [],
              persisted_validated_fact_count: 52,
              fact_count_scope: "persisted_validated",
              fact_count_label: "persisted validated facts",
            },
            {
              // Regression fixture: NO title, and a long percent-encoded CDN
              // URL. This is the shape that pushed the whole page sideways at
              // 390px live — every previous fixture had a short title, so no
              // local test could have caught it.
              attempt_id: "dddddddd-0000-0000-0000-000000000003",
              canonical_url:
                "https://example-issuer.a.bigcontent.io/v1/static/Annual%20Report%202025%20Consolidated%20Financial%20Statements%20And%20Notes%20Final%20Signed.pdf",
              title: null,
              source_type: "company_ir",
              source_tier: "T1_primary_filing",
              doc_kind: "annual_report",
              discovery_strategy: "issuer_document_domain",
              attempted_at: "2026-08-20T09:02:00Z",
              status: "extracted",
              failure_code: null,
              mime_type: "application/pdf",
              extraction_method: "native_pdf",
              page_count: 88,
              fetch_ms: 3100,
              extraction_ms: 9400,
              total_ms: 12500,
              pinned: false,
              content_hash: "sha256:mock-untitled",
              reused: false,
              excerpts: [],
              facts: [],
              persisted_validated_fact_count: 7,
              fact_count_scope: "persisted_validated",
              fact_count_label: "persisted validated facts",
            },
            {
              attempt_id: "dddddddd-0000-0000-0000-000000000002",
              canonical_url: "https://example-issuer.test/interim-h1-2026.pdf",
              title: "Interim Report H1 2026",
              source_type: "company_ir",
              source_tier: "T1_primary_filing",
              doc_kind: "interim_report",
              discovery_strategy: "issuer_document_domain",
              attempted_at: "2026-08-20T09:04:00Z",
              status: "metadata_only",
              failure_code: null,
              mime_type: "application/pdf",
              extraction_method: null,
              page_count: 43,
              fetch_ms: 900,
              extraction_ms: null,
              total_ms: 900,
              pinned: false,
              content_hash: null,
              reused: false,
              excerpts: [],
              facts: [],
              persisted_validated_fact_count: 0,
              fact_count_scope: "persisted_validated",
              fact_count_label: "persisted validated facts",
            },
          ]
        : [],
    });
  }

  // Single report (report detail page).
  const reportDetail = /^\/api\/v1\/reports\/([^/]+)$/.exec(path);
  if (reportDetail) {
    const rid = reportDetail[1];
    if (rid === COUNCIL_REPORT_ID) {
      return send(res, 200, mockCouncilReport(rid));
    }
    if (rid === MEMO_REPORT_ID) {
      return send(res, 200, mockMemoReport(rid));
    }
    if (rid === METADATA_REFS_REPORT_ID) {
      return send(res, 200, mockMetadataRefsReport(rid));
    }
    if (rid === PERIODS_REPORT_ID) {
      return send(res, 200, mockPeriodsReport(rid));
    }
    if (rid === CONFLICT_REPORT_ID) {
      return send(res, 200, mockConflictReport(rid));
    }
    if (rid === SCOPE_REPORT_ID) {
      return send(res, 200, mockScopeReport(rid));
    }
    if (rid === BASIS_REPORT_ID) {
      return send(res, 200, mockBasisChangeReport(rid));
    }
    if (rid === V3_REPORT_ID) {
      return send(res, 200, mockV3Report(rid));
    }
    if (rid === PROFESSIONAL_REPORT_ID) {
      return send(res, 200, mockProfessionalReport(rid));
    }
    if (rid === BRIEF_REPORT_ID) {
      return send(res, 200, mockInvestorBriefReport(rid));
    }
    if (rid === PROFESSIONAL_LEGACY_REPORT_ID) {
      return send(res, 200, mockProfessionalLegacyReport(rid));
    }
    if (rid === W8B_REPORT_ID) {
      return send(res, 200, mockW8bWebReport(rid));
    }
    if (rid === RECONCILED_V2_REPORT_ID) {
      return send(res, 200, mockReconciledV2Report(rid));
    }
    if (rid === RECONCILED_PRO_REPORT_ID) {
      return send(res, 200, mockReconciledProfessionalReport(rid));
    }
    if (rid === STATEMENTS_C_REPORT_ID) {
      return send(res, 200, mockStatementsReportC(rid));
    }
    if (rid === STATEMENTS_B_REPORT_ID) {
      return send(res, 200, mockStatementsReportB(rid));
    }
    if (rid === STATEMENTS_A_REPORT_ID) {
      return send(res, 200, mockStatementsReportA(rid));
    }
    if (rid === DEV_STAGE_REPORT_ID) {
      return send(res, 200, mockDevStageReport(rid));
    }
    if (rid === LEGACY_TECH_REPORT_ID) {
      return send(res, 200, mockLegacyTechnicalReport(rid));
    }
    if (rid === LEGACY_REPORT_ID) {
      return send(res, 200, mockLegacyReport(rid));
    }
    if (rid === MARKDOWN_REPORT_ID) {
      return send(res, 200, mockMarkdownReport(rid));
    }
    if (rid === WATCHLIST_REPORT_ID) {
      // V3.21.2 — a report that names its company, so the header offers the
      // "Add to shortlist / watchlist" buttons.
      return send(res, 200, { ...mockReport(rid), company_id: WL_COMPANY_ID });
    }
    return send(res, 200, mockReport(rid));
  }

  // Report list. Carries more than one shape so the research library's filters
  // and search have something real to work on.
  if (path === "/api/v1/reports" && url.searchParams.get("review_status")) {
    // The second row is NOT approved: the page must not rely on the backend's filter.
    const items = [
      { ...mockReport(APPROVED_REPORT_ID), review_status: "approved_internal" },
      mockReport("00000000-0000-0000-0000-000000000098"),
    ];
    return send(res, 200, { items, total: items.length });
  }
  if (path === "/api/v1/reports") {
    // Three companies' worth of shapes, so "which report is this company's
    // CURRENT research?" is a real question here rather than a formality:
    //   IBTEST  — a current structured report AND an older superseded one.
    //   IBTWO   — a legacy pre-council draft and nothing else.
    //   (none)  — an unlinked report, which can never be claimed superseded.
    const unlinked = "00000000-0000-0000-0000-000000000099";
    const all = [
      mockPeriodsReport(PERIODS_REPORT_ID),
      mockCouncilReport(COUNCIL_REPORT_ID),
      mockLegacyReport(LEGACY_REPORT_ID),
      mockReport(unlinked),
    ];
    // `company_id` is a plain read filter — the same one the real endpoint
    // applies in SQL.
    const companyId = url.searchParams.get("company_id");
    const items = companyId
      ? all.filter((r) => r.company_id === companyId)
      : all;
    return send(res, 200, { items, total: items.length });
  }

  // Companies. The user-facing "Analyze a company" flow searches this list to
  // resolve a company before the workflow can run, so the fixture carries a
  // couple of real-shaped entries. The admin dashboard only renders `total`.
  if (path === "/api/v1/companies" && req.method === "GET") {
    return send(res, 200, { items: MOCK_COMPANIES, total: MOCK_COMPANIES.length });
  }

  // ── Async company research (the product front door) ────────────────────
  //
  // The real endpoints commit a job and return; the pipeline runs behind them.
  // The fixture models the same lifecycle so the UI's submit → poll → open
  // path is exercised end to end without waiting minutes for anything: a job
  // reports `pending`, then `running` with a stage, then `completed` with the
  // report it produced. Polls, not elapsed time, drive it, so the test is
  // deterministic.
  const companyJobDetail =
    /^\/api\/v1\/company-research\/jobs\/([^/]+)$/.exec(path);
  if (companyJobDetail && req.method === "GET") {
    const job = COMPANY_JOBS.get(companyJobDetail[1]);
    if (!job) {
      return send(res, 404, {
        detail: `No company-research job ${companyJobDetail[1]} exists.`,
      });
    }
    return send(res, 200, advanceCompanyJob(job));
  }

  if (path === "/api/v1/company-research/jobs" && req.method === "GET") {
    const companyId = url.searchParams.get("company_id");
    const found = [...COMPANY_JOBS.values()]
      .filter((j) => j.company?.id === companyId)
      .pop();
    if (!found) {
      return send(res, 404, {
        detail: "No company-research job has been run for this company.",
      });
    }
    return send(res, 200, advanceCompanyJob(found));
  }

  if (path === "/api/v1/company-research/jobs" && req.method === "POST") {
    let raw = "";
    req.on("data", (chunk) => (raw += chunk));
    req.on("end", () => {
      let body = {};
      try {
        body = JSON.parse(raw || "{}");
      } catch {
        body = {};
      }
      const company =
        MOCK_COMPANIES.find((c) => c.id === body.company_id) ??
        MOCK_COMPANIES.find(
          (c) => c.ticker === body.ticker && c.exchange === body.exchange,
        ) ??
        null;
      if (!company) {
        return send(res, 404, { detail: "Company not found (mock backend)" });
      }
      // IDEMPOTENT: a second submit while a job for this company is in flight
      // joins the first one. A double-click must not buy a second council run.
      const inFlight = [...COMPANY_JOBS.values()].find(
        (j) =>
          j.company?.id === company.id &&
          (j.status === "pending" || j.status === "running"),
      );
      if (inFlight) {
        return send(res, 202, {
          ...advanceCompanyJob(inFlight, { advance: false }),
          message:
            "Research is already in progress for this company — no second run was started.",
        });
      }
      return send(res, 202, newCompanyJob(company, body.provider_name));
    });
    return;
  }

  // Register a company (the inline "add this company" path).
  if (path === "/api/v1/companies" && req.method === "POST") {
    let bodyStr = "";
    req.on("data", (chunk) => (bodyStr += chunk));
    req.on("end", () => {
      let payload = {};
      try {
        payload = JSON.parse(bodyStr || "{}");
      } catch {
        payload = {};
      }
      send(res, 201, {
        ...mockCompany(
          "00000000-0000-0000-0000-0000000000f1",
          payload.ticker ?? "NEW",
          payload.exchange ?? "XX",
          payload.name ?? "New Company",
        ),
      });
    });
    return;
  }

  // Company analysis workflow run. Synchronous in the real backend; the mock
  // answers immediately with a completed run linked to the council fixture so
  // the "open the research report" hand-off can be exercised end to end.
  if (
    path === "/api/v1/workflows/company-analysis/run" &&
    req.method === "POST"
  ) {
    let raw = "";
    req.on("data", (chunk) => (raw += chunk));
    req.on("end", () => {
      let body = {};
      try {
        body = JSON.parse(raw || "{}");
      } catch {
        body = {};
      }
      // Answer about the company that was ASKED FOR. Echoing the request is
      // what lets a preview reveal an identity bug instead of masking it.
      const company =
        MOCK_COMPANIES.find((c) => c.id === body.company_id) ??
        MOCK_COMPANIES.find(
          (c) => c.ticker === body.ticker && c.exchange === body.exchange,
        ) ??
        null;
      if (!company) {
        return send(res, 422, {
          detail: "Company not found in database (mock backend)",
        });
      }
      send(res, 202, {
        agent_run_id: "aaaaaaaa-0000-0000-0000-000000000001",
        draft_report_id: DRAFT_REPORT_ID,
        status: "completed",
        summary:
          `Internal analysis draft generated for ${company.name} ` +
          `(${company.ticker}). Human review required.`,
        company_name: company.name,
        ticker: company.ticker,
        provider_name: body.provider_name ?? "free_real",
        is_mock: body.provider_name === "mock",
        llm_used: Boolean(body.use_llm),
        llm_provider: body.use_llm ? (body.llm_provider ?? null) : null,
        schema_valid: true,
        validation_errors: [],
        research_team_warnings: [],
        analysis_council_warnings: [],
        human_review_required: true,
        provisional_internal_status: "research_incomplete",
        quality_gate_status: null,
        bull_case_summary: null,
        bear_case_summary: null,
        risk_summary: null,
        valuation_guard_summary: null,
        committee_chair_summary: null,
        disclaimer:
          "INTERNAL ADMIN USE ONLY. NOT INVESTMENT ADVICE. NOT A PUBLIC RECOMMENDATION.",
      });
    });
    return;
  }

  // The final-report generator: the SECOND step both consoles run. It returns a
  // NEW report id — the structured report — which is what the research view
  // renders and what the caller must navigate to.
  const fromReport = /^\/api\/v1\/final-reports\/from-report\/([^/]+)$/.exec(
    path,
  );
  if (fromReport && req.method === "POST") {
    return send(res, 201, {
      report_id: PERIODS_REPORT_ID,
      status: "draft",
      review_status: "draft",
      schema_valid: true,
      safety_valid: true,
      human_review_required: true,
      research_complete: false,
      publication_ready: false,
      internal_status: "research_incomplete",
      sections_generated: ["executive_summary", "financial_snapshot"],
      missing_sections: [],
      safety_validation: { passed: true },
      schema_validation_errors: [],
      schema_validation_warnings: [],
      validation_warnings: [],
      scorecard_id: null,
      source_count: 1,
      citation_count: 0,
      human_review_checklist: [],
      disclaimer:
        "INTERNAL ADMIN USE ONLY. NOT INVESTMENT ADVICE. NOT A PUBLIC RECOMMENDATION.",
    });
  }

  // Phase 25 / 25.1 — Market Candidate Discovery (internal only, async runs).

  // Phase 27.1C — controlled selector options for the thesis form.
  if (path === "/api/v1/market-discovery/supported-filters") {
    return send(res, 200, {
      regions: [
        { value: "Europe", label: "Europe" },
        { value: "North America", label: "North America" },
        { value: "Asia", label: "Asia" },
        { value: "Japan", label: "Japan" },
      ],
      countries: [
        { value: "Switzerland", label: "Switzerland", region: "Europe" },
        { value: "Denmark", label: "Denmark", region: "Europe" },
        { value: "France", label: "France", region: "Europe" },
        { value: "United Kingdom", label: "United Kingdom", region: "Europe" },
        { value: "Germany", label: "Germany", region: "Europe" },
        { value: "United States", label: "United States", region: "North America" },
        { value: "Japan", label: "Japan", region: "Japan" },
      ],
      sectors: [
        { value: "Consumer Discretionary", label: "Consumer Discretionary" },
        { value: "Industrials", label: "Industrials" },
        { value: "Technology", label: "Technology" },
        { value: "Energy", label: "Energy" },
        { value: "Financials", label: "Financials" },
        { value: "Healthcare", label: "Healthcare" },
        { value: "Materials", label: "Materials" },
        { value: "Utilities", label: "Utilities" },
      ],
      industries: [
        { value: "Watches & Jewelry", label: "Watches & Jewelry", sector: "Consumer Discretionary" },
        { value: "Semiconductors", label: "Semiconductors", sector: "Technology" },
        { value: "Aerospace & Defense", label: "Aerospace & Defense", sector: "Industrials" },
      ],
      disclaimer: DISC,
    });
  }

  // Phase 27.1C — parse a thesis for selector auto-fill (does NOT create a run).
  // Naive local-dev keyword detection; e2e tests override this route per-case.
  if (path === "/api/v1/market-discovery/parse-thesis" && req.method === "POST") {
    let bodyStr = "";
    req.on("data", (chunk) => (bodyStr += chunk));
    req.on("end", () => {
      let thesis = "";
      try {
        thesis = String(JSON.parse(bodyStr || "{}").thesis ?? "");
      } catch {
        thesis = "";
      }
      const t = thesis.toLowerCase();
      let region = null;
      let country = null;
      let sector = null;
      let industry = null;
      let theme = null;
      const themes = [];
      if (/watch|jewel|luxur|timepiece/.test(t)) {
        sector = "Consumer Discretionary";
        industry = "Watches & Jewelry";
        theme = "luxury_goods";
        themes.push("luxury_goods");
      } else if (/semiconductor|chip|wafer|lithography/.test(t)) {
        sector = "Technology";
        industry = "Semiconductors";
        theme = "semiconductors";
        themes.push("semiconductors");
      } else if (/defen[cs]e|aerospace|nato|military/.test(t)) {
        sector = "Industrials";
        industry = "Aerospace & Defense";
        theme = "defense";
        themes.push("defense");
      }
      if (/\bswiss\b/.test(t)) {
        country = "Switzerland";
        region = "Europe";
      } else if (/\bdanish\b|denmark/.test(t)) {
        country = "Denmark";
        region = "Europe";
      } else if (/\bus\b|u\.s\.|\busa\b|united states/.test(t)) {
        country = "United States";
        region = "North America";
      } else if (/europ/.test(t)) {
        region = "Europe";
      }
      const needs_narrowing = themes.length === 0 && !sector;
      // V3.19 — the structured intent for the small-cap/growing luxury thesis.
      const v319 = t.includes("small cap") && t.includes("luxury");
      const w6b = t.includes("gallium")
        ? W6B_INTENT
        : t.includes("lithium")
          ? W6B_OUTAGE_INTENT
          : t.includes("tungsten")
            ? W8B_INTENT
            : null;
      const prov = Object.values(PROVENANCE_RUNS).find(
        (r) => r.thesis.toLowerCase() === t,
      );
      send(res, 200, {
        discovery_intent: prov ? prov.intent : v319 ? V319_INTENT : w6b,
        dynamic_discovery_enabled: prov !== undefined || v319 || w6b !== null,
        ...(prov ? { open_discovery_sources: BIO_OPEN_DISCOVERY_SOURCES } : {}),
        themes,
        region,
        country,
        sector,
        industry,
        theme,
        confidence: needs_narrowing ? 0.1 : 0.9,
        extraction_source: "prompt_text",
        needs_narrowing: prov ? false : needs_narrowing,
        warnings: [],
        disclaimer: DISC,
      });
    });
    return;
  }

  // Phase 27.1B — supported themes / sector taxonomy for the thesis form.
  if (path === "/api/v1/market-discovery/supported-themes") {
    return send(res, 200, {
      themes: [
        {
          id: "defense",
          label: "Defense / aerospace",
          keywords: ["defense", "aerospace", "nato"],
          sectors: ["Industrials"],
          industries: ["Aerospace & Defense"],
          examples: [
            "European defense suppliers benefiting from NATO spending",
          ],
          regions: ["Europe", "North America"],
          countries: ["Germany", "United States"],
          universe_company_count: 10,
        },
        {
          id: "semiconductors",
          label: "Semiconductors / chip equipment",
          keywords: ["semiconductor", "chip"],
          sectors: ["Technology"],
          industries: ["Semiconductors"],
          examples: [
            "US semiconductor equipment companies with recent positive catalysts",
          ],
          regions: ["North America"],
          countries: ["United States"],
          universe_company_count: 9,
        },
        {
          id: "luxury_goods",
          label: "Luxury goods / watches / jewelry",
          keywords: ["luxury", "watches", "jewelry", "personal goods"],
          sectors: ["Consumer Discretionary"],
          industries: ["Luxury Goods", "Watches & Jewelry"],
          examples: [
            "European watch producers",
            "Swiss watch companies",
            "European luxury goods companies",
          ],
          regions: ["Europe"],
          countries: ["Switzerland", "France"],
          universe_company_count: 11,
        },
      ],
      sectors: [
        {
          sector: "Consumer Discretionary",
          aliases: ["luxury", "luxury goods", "watches", "jewelry"],
          industries: ["Luxury Goods", "Watches & Jewelry"],
        },
        { sector: "Industrials", aliases: ["defense"], industries: ["Aerospace & Defense"] },
      ],
      examples: [
        "European defense suppliers benefiting from NATO spending",
        "US semiconductor equipment companies with recent positive catalysts",
        "European watch producers",
        "Swiss watch companies",
        "European luxury goods companies",
      ],
      coverage_note:
        "Thesis discovery runs against a bounded curated universe bootstrap, not a full-market scan. Results are internal research candidates requiring human review; they are not investment advice and carry no recommendation.",
      disclaimer: DISC,
    });
  }

  // Phase 27 — thesis / market-segment discovery run (POST returns pending).
  if (path === "/api/v1/market-discovery/thesis-runs" && req.method === "POST") {
    let raw = "";
    req.on("data", (chunk) => (raw += chunk));
    req.on("end", () => {
      let body = {};
      try {
        body = JSON.parse(raw || "{}");
      } catch {
        body = {};
      }
      // Echo the SUBMITTED thesis and filters. The previous fixture returned a
      // fixed defense run whatever was asked, which made a preview of a luxury
      // query display a defense run — indistinguishable, on screen, from the UI
      // submitting the wrong thing. A mock may be deterministic; it must not be
      // unfaithful about what it was asked.
      const thesis = String(body.thesis_text ?? "");
      const runId = THESIS_RUN_IDS[thesis] ?? THESIS_RUN_IDS.__default;
      send(res, 201, {
        id: runId,
        status: "pending",
        mode: "thesis",
        provider_name: body.provider_name ?? "free_real",
        universe_source: "thesis_generated",
        universe_count: 2,
        requested_tickers: ["RHM", "BA"],
        thesis_text: thesis,
        parsed_thesis_json: {
          normalized_text: thesis,
          themes: [],
          sectors: body.sector ? [body.sector] : [],
          industries: body.industry ? [body.industry] : [],
          regions: body.region ? [body.region] : [],
          countries: body.country ? [body.country] : [],
          keywords: [],
          exclusion_keywords: [],
          size_hints: [],
          source_intent_hints: [],
          catalyst_hints: [],
          risk_hints: [],
          unmatched_terms: [],
          warnings: [],
          confidence: 1.0,
          needs_narrowing: false,
        },
        universe_json: null,
        processed_count: 0,
        candidate_count: 0,
        error_count: 0,
        lookback_days: body.lookback_days ?? 90,
        warnings: [],
        config_json: { mode: "thesis" },
        safety_notes: { internal_only: true, no_recommendation: true },
        created_by: null,
        human_review_required: true,
        started_at: null,
        completed_at: null,
        created_at: "2026-07-19T10:00:00Z",
        updated_at: "2026-07-19T10:00:00Z",
        is_async: true,
        progress_pct: 0,
        message:
          "Thesis discovery run started. A bounded universe was generated and is being scanned in the background.",
        disclaimer: DISC,
      });
    });
    return;
  }

  if (path === "/api/v1/market-discovery/runs") {
    // GET list / POST create-and-schedule. POST returns a pending run quickly.
    if (req.method === "POST") {
      return send(res, 201, {
        id: "11111111-0000-0000-0000-000000000025",
        status: "pending",
        provider_name: "free_real",
        universe_source: "curated_seed",
        universe_count: 3,
        requested_tickers: ["AAPL", "MSFT", "NVDA"],
        processed_count: 0,
        candidate_count: 0,
        error_count: 0,
        lookback_days: 90,
        warnings: [],
        config_json: { provider_name: "free_real" },
        safety_notes: { internal_only: true },
        created_by: null,
        human_review_required: true,
        started_at: null,
        completed_at: null,
        created_at: "2026-07-18T10:00:00Z",
        updated_at: "2026-07-18T10:00:00Z",
        is_async: true,
        progress_pct: 0,
        message:
          "Discovery run started. Processing in the background — refresh or poll run status for progress.",
        disclaimer: DISC,
      });
    }
    return send(res, 200, { runs: [], total: 0, disclaimer: DISC });
  }
  // Candidates for a run. Two shapes on purpose:
  //
  //   KER — carries an `analysis_report_id`. The real screening scan writes one
  //         of these for EVERY ticker it touches, so its presence means "a
  //         report is linked", NOT "a full analysis has run". A candidate in
  //         this state must still offer to be researched.
  //   RMS — carries none.
  const discCands =
    /^\/api\/v1\/market-discovery\/runs\/([^/]+)\/candidates$/.exec(path);
  if (discCands) {
    const runId = discCands[1];
    if (!KNOWN_RUN_IDS.has(runId)) {
      return send(res, 200, {
        candidates: [],
        total: 0,
        run_id: runId,
        disclaimer: DISC,
      });
    }
    // Three linkage shapes, one per CTA state the product must distinguish:
    //
    //   KER — linked to a LEGACY pre-council draft whose company has no
    //         structured research. "Run full research", and the draft offered
    //         as a named secondary. This is the state that produced the
    //         "View linked report → pre-council historical draft" defect.
    //   RMS — nothing linked at all: screening only.
    //   MC  — linked to a SUPERSEDED structured report whose company DOES have
    //         a newer one. The card must offer the newer one, not the link it
    //         happens to carry.
    if (runId === V319_RUN_ID) {
      const v319 = v319Candidates(mockCandidate, runId);
      return send(res, 200, { candidates: v319, total: v319.length, run_id: runId,
                              disclaimer: DISC });
    }
    if (PROVENANCE_RUNS[runId]) {
      return send(res, 200, { candidates: [], total: 0, run_id: runId, disclaimer: DISC });
    }
    if (W6B_RUNS[runId]) {
      const w6b = w6bCandidates(mockCandidate, runId);
      return send(res, 200, { candidates: w6b, total: w6b.length, run_id: runId,
                              disclaimer: DISC });
    }
    if (W8B_RUNS[runId]) {
      const w8b = w8bCandidates(mockCandidate, runId);
      return send(res, 200, { candidates: w8b, total: w8b.length, run_id: runId,
                              disclaimer: DISC });
    }
    const candidates = [
      mockCandidate(runId, {
        id: "cccccccc-0000-0000-0000-000000000001",
        ticker: "KER",
        exchange: "PA",
        company_name: "Kering SA",
        country: "France",
        candidate_score: 60.9,
        candidate_score_grade: "medium_internal_interest",
        source_quality: "adequate",
        catalyst_coverage_status: "adequate",
        missing_info_count: 4,
        blocking_gap_count: 0,
        labels_json: [
          "internal_research_candidate",
          "needs_human_review",
          "fundamentals_available",
          "catalyst_rich_candidate",
        ],
        analysis_report_id: LEGACY_REPORT_ID,
      }),
      mockCandidate(runId, {
        id: "cccccccc-0000-0000-0000-000000000002",
        ticker: "RMS",
        exchange: "PA",
        company_name: "Hermes International SCA",
        country: "France",
        candidate_score: 41.2,
        source_quality: "weak",
        missing_info_count: 12,
        blocking_gap_count: 2,
        labels_json: [
          "internal_research_candidate",
          "needs_human_review",
          "data_sparse",
        ],
        analysis_report_id: null,
      }),
      mockCandidate(runId, {
        id: "cccccccc-0000-0000-0000-000000000003",
        ticker: "MC",
        exchange: "PA",
        company_name: "LVMH Moet Hennessy Louis Vuitton SE",
        country: "France",
        candidate_score: 55.4,
        source_quality: "adequate",
        catalyst_coverage_status: "adequate",
        missing_info_count: 6,
        blocking_gap_count: 0,
        labels_json: [
          "internal_research_candidate",
          "needs_human_review",
          "positive_momentum_candidate",
        ],
        analysis_report_id: COUNCIL_REPORT_ID,
      }),
    ];
    return send(res, 200, {
      candidates,
      total: candidates.length,
      run_id: runId,
      disclaimer: DISC,
    });
  }
  // Run-level discovery council review. GET reads what exists (404 until a job
  // has run — the honest "no council here yet" answer the real endpoint gives);
  // POST starts the EXISTING job. Nothing here runs because a page loaded.
  const councilReview =
    /^\/api\/v1\/market-discovery\/runs\/([^/]+)\/council-review$/.exec(path);
  if (councilReview) {
    const runId = councilReview[1];
    if (req.method === "POST") {
      // Deliberately does NOT move the run into the reviewed set. The trigger
      // path has to stay reproducible: a POST that persisted would make the
      // "the council has not run yet" state depend on which test ran first,
      // and a state that only holds on the first run is not a fixture.
      return send(res, 202, {
        ...discoveryCouncilReview(runId),
        message: "Discovery council review started.",
      });
    }
    if (!COUNCIL_REVIEWED_RUNS.has(runId)) {
      return send(res, 404, {
        detail: "No discovery council review found for this run.",
      });
    }
    return send(
      res,
      200,
      W8B_RUNS[runId]
        ? w8bCouncilReview(discoveryCouncilReview(runId), runId)
        : discoveryCouncilReview(runId),
    );
  }

  const discRun = /^\/api\/v1\/market-discovery\/runs\/([^/]+)$/.exec(path);
  if (discRun) {
    const runId = discRun[1];
    if (!KNOWN_RUN_IDS.has(runId)) {
      return send(res, 404, { detail: "Discovery run not found (mock backend)" });
    }
    const base = mockThesisRun(runId, THESIS_BY_RUN_ID[runId] ?? "");
    if (PROVENANCE_RUNS[runId]) {
      return send(res, 200, provenanceRun(base, runId));
    }
    if (runId === V319_RUN_ID) {
      base.parsed_thesis_json = { ...(base.parsed_thesis_json ?? {}), discovery_intent: V319_INTENT };
      base.universe_json = { items: [], excluded: [], source_summary: {}, warnings: [],
                             needs_narrowing: false, requested_max: 25, dynamic: V319_STAGE };
    }
    if (W6B_RUNS[runId]) {
      const w6b = W6B_RUNS[runId];
      base.parsed_thesis_json = { ...(base.parsed_thesis_json ?? {}), discovery_intent: w6b.intent };
      base.universe_json = { items: [], excluded: [], source_summary: {}, warnings: [],
                             needs_narrowing: false, requested_max: 25, dynamic: w6b.stage };
      base.web_search_state = w6b.stage.web.state;
      base.web_search_label = w6b.stage.web.label;
    }
    if (W8B_RUNS[runId]) {
      const w8b = W8B_RUNS[runId];
      base.parsed_thesis_json = { ...(base.parsed_thesis_json ?? {}), discovery_intent: w8b.intent };
      base.universe_json = { items: [], excluded: [], source_summary: {}, warnings: [],
                             needs_narrowing: false, requested_max: 25, dynamic: w8b.stage };
      base.web_search_state = w8b.stage.web.state;
      base.web_search_label = w8b.stage.web.label;
    }
    return send(res, 200, {
      ...base,
      status: "completed",
      processed_count: 3,
      candidate_count: 3,
      progress_pct: 100,
      // Grouped warnings, as the backend has emitted since Phase C. One is
      // cohort-wide and one names a single candidate — the split the page has
      // to make so a shared limitation is not repeated under every card.
      warning_raw_count: 4,
      warning_groups: [
        {
          code: "aggregator_tier_only",
          severity: "warning",
          scope: "run",
          message: "Some citations rest on aggregator-tier sources only.",
          count: 3,
          subjects: ["KER", "RMS", "MC"],
          samples: ["KER: citation rests on an aggregator-tier source."],
        },
        {
          code: "fundamentals_not_sourced",
          severity: "warning",
          scope: "candidate",
          message: "Financial fundamentals were not sourced for this candidate.",
          count: 1,
          subjects: ["RMS"],
          samples: ["RMS: fundamentals not sourced."],
        },
      ],
    });
  }

  // Start a full analysis for ONE candidate (async job envelope).
  const candRun =
    /^\/api\/v1\/market-discovery\/candidates\/([^/]+)\/run-analysis$/.exec(
      path,
    );
  if (candRun && req.method === "POST") {
    return send(res, 202, {
      candidate_id: candRun[1],
      ticker: "KER",
      status: "pending",
      analysis_report_id: null,
      agent_run_id: null,
      provider_name: "free_real",
      message: "Full analysis started in the background.",
      human_review_required: true,
      disclaimer: DISC,
    });
  }
  const candJob =
    /^\/api\/v1\/market-discovery\/candidates\/([^/]+)\/analysis-job$/.exec(
      path,
    );
  if (candJob) {
    return send(res, 200, {
      candidate_id: candJob[1],
      ticker: "KER",
      status: "completed",
      analysis_report_id: PERIODS_REPORT_ID,
      agent_run_id: "aaaaaaaa-0000-0000-0000-000000000001",
      provider_name: "free_real",
      message: "Full analysis complete.",
      human_review_required: true,
      disclaimer: DISC,
    });
  }

  // Source registry + connector framework (Phase 29A). Secret-free by design.
  if (path === "/api/v1/sources/registry") {
    return send(res, 200, {
      generated_at: "2026-07-24T00:00:00Z",
      summary: {
        enabled: 2,
        configured: 1,
        scaffolded: 1,
        planned: 0,
        disabled: 0,
        total: 3,
      },
      tiers: [
        {
          code: "T1_primary_filing",
          rank: 1,
          label: "Primary filing",
          description: "The company's own regulatory filing content.",
        },
        {
          code: "T2_regulator_or_gov",
          rank: 2,
          label: "Regulator or government",
          description: "A regulator or government transport/publisher.",
        },
      ],
      sources: [
        {
          source_id: "sec_edgar",
          name: "SEC EDGAR",
          provider_type: "primary_filing",
          tier: "T2_regulator_or_gov",
          status: "enabled",
          enabled: true,
          jurisdiction: "US",
          region: "North America",
          language: "en",
          cost_model: "free",
          access_mode: "rest_api",
          connector_key: "sec_edgar",
          connector_implemented: true,
          planned_phase: null,
          capabilities: ["fetch_filings"],
          rate_limit: "30/min",
          reliability_note:
            "Transport tier T2; filing content is T1_primary_filing.",
        },
        {
          source_id: "gleif",
          name: "GLEIF (Legal Entity Identifier)",
          provider_type: "identity",
          tier: "T2_regulator_or_gov",
          status: "enabled",
          enabled: true,
          jurisdiction: "Global",
          region: null,
          language: "en",
          cost_model: "free",
          access_mode: "rest_api",
          connector_key: "gleif",
          connector_implemented: true,
          planned_phase: null,
          capabilities: ["search_company"],
          rate_limit: null,
          reliability_note: null,
        },
        {
          source_id: "sedar_plus",
          name: "SEDAR+ (Canada)",
          provider_type: "regulator",
          tier: "T2_regulator_or_gov",
          status: "scaffolded",
          enabled: false,
          jurisdiction: "CA",
          region: "North America",
          language: "en",
          cost_model: "free",
          access_mode: "web_scrape",
          connector_key: "sedar_plus",
          connector_implemented: true,
          planned_phase: "Phase 29B",
          capabilities: ["fetch_filings", "fetch_events"],
          rate_limit: null,
          reliability_note:
            "Scaffolded — no live fetch yet; produces honest gaps, never evidence.",
        },
      ],
      gaps: [
        {
          source_id: "sedar_plus",
          connector_key: "sedar_plus",
          gap_type: "connector_scaffolded",
          severity: "info",
          message: "SEDAR+ (Canada) connector scaffold present; live fetch pending.",
          suggested_followup_phase: "Phase 29B",
          blocks_research_complete: false,
        },
      ],
      disclaimer:
        "Source registry is an internal capability catalogue. No secrets are exposed.",
    });
  }

  if (path === "/api/v1/sources/health") {
    return send(res, 200, {
      generated_at: "2026-07-24T00:00:00Z",
      connectors: [
        {
          connector_key: "sec_edgar",
          status: "enabled",
          enabled: true,
          last_checked_at: "2026-07-24T00:00:00Z",
          detail: null,
          latency_ms: null,
        },
        {
          connector_key: "sedar_plus",
          status: "scaffolded",
          enabled: false,
          last_checked_at: "2026-07-24T00:00:00Z",
          detail: "Scaffolded (Phase 29B); returns honest gaps, no evidence.",
          latency_ms: null,
        },
      ],
    });
  }

  // Source evidence preview (Phase 29B). Read-only, identity-only, secret-free.
  if (
    path === "/api/v1/sources/evidence-preview" &&
    req.method === "POST"
  ) {
    let bodyStr = "";
    req.on("data", (chunk) => (bodyStr += chunk));
    req.on("end", () => {
      const parsed = JSON.parse(bodyStr || "{}");
      const ids = parsed.source_ids ?? ["sec_edgar", "company_ir"];
      const unknown = ids.filter(
        (s) =>
          ![
            "sec_edgar",
            "company_ir",
            "sedar_plus",
            "asx_announcements",
            "uk_fca_nsm",
            "euronext_regulated_info",
            "deutsche_boerse",
            "nordic_disclosures",
          ].includes(s),
      );
      if (unknown.length) {
        return send(res, 400, {
          detail: `Unknown source_id(s): ${unknown.join(", ")}`,
        });
      }
      // Phase 29B.1 — known non-US issuers surface company-IR metadata evidence
      // (offline, metadata-only). Everything else is honest gaps only.
      const t = (parsed.ticker ?? "").toUpperCase();
      const KNOWN_IR = {
        CFR: {
          name: "Compagnie Financière Richemont SA",
          domain: "richemont.com",
        },
        KER: { name: "Kering SA", domain: "kering.com" },
        UHR: { name: "The Swatch Group AG", domain: "swatchgroup.com" },
        BRBY: { name: "Burberry Group plc", domain: "burberryplc.com" },
        BA: { name: "BAE Systems plc", domain: "baesystems.com" },
      };
      const known = KNOWN_IR[t];
      // Phase 29B.2 — when document extraction is requested for a known issuer,
      // add bounded annual-report excerpt + parsed-fact evidence (offline mock).
      const wantDocs = Boolean(parsed.include_document_text) && Boolean(known);
      const documentItems = wantDocs
        ? [
            {
              id: "IRDOC1",
              source_id: "company_ir",
              source_name: known.name,
              provider_transport_tier: "T1_primary_company_source",
              content_source_tier: "T1_primary_filing",
              source_type: "company_ir_annual_report_excerpt",
              title: `${known.name} — Annual Report 2024 — excerpt`,
              url: `https://www.${known.domain}/reports/ar2024.pdf`,
              excerpt:
                "Revenue reached 20,616 million for the fiscal year. The Group operates a portfolio of luxury Maisons.",
              data_quality: "B",
              requires_translation: false,
              warnings: [
                "Bounded excerpt from the issuer's own annual report; not the full document. Human review required.",
              ],
            },
            {
              id: "IRFACT1",
              source_id: "company_ir",
              source_name: known.name,
              provider_transport_tier: "T1_primary_company_source",
              content_source_tier: "T1_primary_filing",
              source_type: "company_ir_financial_fact",
              title: `${known.name} — Annual Report 2024: revenue`,
              url: `https://www.${known.domain}/reports/ar2024.pdf`,
              excerpt: "revenue = 20,616 million (million EUR) [2024]",
              data_quality: "B",
              requires_translation: false,
              warnings: ["Parsed primary fact — unverified; human review required."],
            },
          ]
        : [];
      const evidence_items = known
        ? [
            {
              id: "IRPROFILE",
              source_id: "company_ir",
              source_name: known.name,
              provider_transport_tier: "T1_primary_company_source",
              content_source_tier: "T1_primary_company_source",
              source_type: "company_ir_profile",
              title: `${known.name} — Investor Relations`,
              url: `https://www.${known.domain}/investors/`,
              excerpt: "Issuer investor-relations landing page (company-owned).",
              data_quality: "metadata_only",
              requires_translation: false,
              warnings: [
                "Metadata only — page content / document text is not extracted.",
              ],
            },
            {
              id: "IRANNUALIDX",
              source_id: "company_ir",
              source_name: known.name,
              provider_transport_tier: "T1_primary_company_source",
              content_source_tier: "T1_primary_company_source",
              source_type: "company_ir_annual_reports_index",
              title: `${known.name} — Annual reports & results`,
              url: `https://www.${known.domain}/investors/reports/`,
              excerpt: "Issuer annual-reports / results index (company-owned).",
              data_quality: "metadata_only",
              requires_translation: false,
              warnings: [
                "Metadata only — page content / document text is not extracted.",
              ],
            },
          ]
        : [];
      send(res, 200, {
        generated_at: "2026-07-24T00:00:00Z",
        ticker: parsed.ticker ?? null,
        exchange: parsed.exchange ?? null,
        connector_layer_enabled: wantDocs,
        live_fetch_performed: wantDocs,
        document_extraction_performed: wantDocs,
        evidence_items: [...documentItems, ...evidence_items],
        source_gaps: [
          {
            source_id: "sec_edgar",
            connector_key: "sec_edgar",
            gap_type: known ? "source_not_eligible" : "primary_filing_unavailable",
            severity: "info",
            message: known
              ? `SEC EDGAR covers US issuers only; ${t} on exchange '${parsed.exchange ?? ""}' is not SEC-eligible. Its primary filings are sourced through the issuer's home regulator (scaffolded, not yet live).`
              : "No SEC filing metadata was available in this context (offline preview).",
            suggested_followup_phase: null,
            blocks_research_complete: false,
          },
        ],
        warnings: ["SEC EDGAR fetcher not bound; no filing metadata."],
        disclaimer:
          "Read-only source evidence preview. Not investment advice, no rating, no valuation. Human review required.",
      });
    });
    return;
  }

  return send(res, 404, { detail: "Not found (mock backend)" });
});

server.listen(PORT, "127.0.0.1", () => {
  console.log(`[mock-backend] listening on http://127.0.0.1:${PORT}`);
});
