/**
 * Reading the V3 research state off a report.
 *
 * WHY THIS EXISTS
 * ===============
 * The V3 pipeline attaches everything it did to the report under
 * `source_summary_json.v3_research`. Until now nothing read it. A run could execute in
 * full — search the web, fetch sources, verify claims, convene a council, hear a red
 * team — and the reader of the report would see a page identical to one where V3 never
 * ran. The state was persisted and silently ignored.
 *
 * WHAT THIS MODULE PROMISES
 * =========================
 * `readV3Research` returns `null` for every report that has no V3 payload, which is
 * every report written before this and every report written with the pipeline flag off.
 * That is the property the whole addition rests on: **an old report renders exactly as
 * it did.** Everything below is written to survive a payload that is partly missing,
 * because the pipeline degrades by design and a narrowed run must still be readable.
 *
 * THE DISTINCTION THIS MODULE REFUSES TO BLUR
 * ===========================================
 * A provider's `ResearchLead` is a CLAIM. It becomes evidence only when InvestingBuddy
 * fetched the source itself and the claim survived verification against those bytes.
 * The backend records that as `promoted_evidence_id`, and `ExternalLead.isEvidence`
 * carries it here unchanged. Rejected leads are kept and shown — they are the honest
 * denominator of the survival rate — but they are never presented as sources.
 */

import {
  readRiskEvidenceSummary,
  readWebContext,
  readWebEvidenceBlock,
  readWebResearchQuality,
  type RiskEvidenceSummary,
  type WebContext,
  type WebEvidenceBlock,
  type WebResearchQuality,
} from "./webEvidence";
import {
  readPassiveOwnershipBlock,
  type PassiveOwnershipBlock,
} from "./passiveOwnership";
import {
  readEarningsTrackRecordBlock,
  type EarningsTrackRecordBlock,
} from "./earningsTrackRecord";
import { type ElectricityLayersBlock, readElectricityLayersBlock } from "./electricityLayers";
import { type ChangeEventsBlock, readChangeEventsBlock } from "./changeEvents";
import {
  readTradePressMentionsBlock,
  type TradePressMentionsBlock,
} from "./tradePressMentions";
import { type EnterpriseValueBlock, readEnterpriseValueBlock } from "./enterpriseValue";
import { type InvestorBriefBlock, readInvestorBriefBlock } from "./investorBriefBlock";
import { type LayerPeersBlock, readLayerPeersBlock } from "./layerPeers";
import { type PrecedentTransactionsBlock, readPrecedentTransactionsBlock } from "./precedentTransactions";
import { type MarketImpliedBlock, readMarketImpliedBlock } from "./marketImplied";
import { type ResearchVerdictBlock, readResearchVerdictBlock } from "./researchVerdict";
import { type ValuationRangeBlock, readValuationRangeBlock } from "./valuationRange";
import { type SelfCritiqueBlock, readSelfCritiqueBlock } from "./selfCritique";
import { type TranslatedCitation, readTranslatedCitations } from "./translatedCitations";
import { type LatestPeriodBlock, readLatestPeriodBlock } from "./latestPeriod";
import { type FinancialDepthBlock, readFinancialDepthBlock } from "./financialDepth";
import { type ObscurityBlock, readObscurityBlock } from "./obscurity";
import {
  type IndependentResearchBlock,
  readIndependentResearchBlock,
} from "./independentResearch";
import { type RealAssetBlock, readRealAssetBlock } from "./realAsset";
import {
  type QualificationEvidenceBlock,
  readQualificationEvidenceBlock,
} from "./qualificationEvidence";
import { readRelationshipBlock, type RelationshipBlock } from "./relationships";
import { type DemandTriangulationBlock, readDemandTriangulationBlock } from "./demandTriangulation";
import { type IndustryContextBlock, readIndustryContextBlock } from "./industryContext";

/** One statement the ledger holds, with the ids that make it citable. */
export type V3Finding = {
  findingId: string | null;
  statement: string;
  mechanism: string | null;
  direction: string | null;
  confidence: string | null;
  evidenceIds: string[];
  calculationIds: string[];
  periodKey: string | null;
  scopeKey: string | null;
  originatingRole: string | null;
  verificationStatus: string | null;
};

/** Something the run could not establish. */
export type V3Gap = {
  gapId: string | null;
  gapType: string | null;
  description: string;
  whyItMatters: string | null;
  status: string | null;
  closable: boolean | null;
};

/** One provider claim and what InvestingBuddy did with it. */
export type ExternalLead = {
  claim: string;
  status: string | null;
  rejectionReason: string | null;
  rejectionDetail: string | null;
  claimedValue: string | null;
  claimedPeriod: string | null;
  claimedScope: string | null;
  periodVerified: boolean | null;
  scopeVerified: boolean | null;
  host: string | null;
  fetchedUrl: string | null;
  contentHash: string | null;
  evidenceId: string | null;
  /** True only when this platform retrieved the source and the claim survived. */
  isEvidence: boolean;
  /** Tier of the source actually retrieved. */
  sourceTier: string | null;
  /** True when a HIGHER-tier source established the same fact in this run, so this
      one stands as corroboration rather than as the citation. */
  corroboratingOnly: boolean;
};

export type V3ExternalResearch = {
  leadsDiscovered: number;
  leadsByStatus: Record<string, number>;
  rejectedByReason: Record<string, number>;
  sourcesRetrieved: number;
  evidencePromoted: number;
  leads: ExternalLead[];
  note: string | null;
};

export type V3Chair = {
  label: string | null;
  fundamentalSetup: string | null;
  synthesis: string | null;
  keyPoints: { text: string; findingId: string | null; evidenceIds: string[] }[];
  openQuestions: string[];
  unresolvedDisagreementIds: string[];
  /** True when the verdict is the ledger's own arithmetic rather than a model's. */
  deterministicFallback: boolean;
  /** WHY. "council_did_not_convene" and "no_chair_model_available" are opposite
      statements about the deployment and must never be shown interchangeably. */
  fallbackReason: string | null;
};

export type V3Council = {
  convened: boolean;
  /** One of a closed set of reasons. "The council did not run" as free text is a
      list of sentences; aggregated by reason it is a coverage finding. */
  refusalReason: string | null;
  refusalDetail: string | null;
  findingCount: number | null;
  verifiedFindingCount: number | null;
  /** Findings citing the issuer's own filings or IR documents. NOT "verified":
      nothing in the pipeline verifies a finding yet. Null on older reports. */
  primarySourceFindingCount: number | null;
  gapCount: number | null;
  disagreementCount: number | null;
  unresolvedDisagreementCount: number | null;
};

/**
 * ADR-082 — the run's ONE research state, computed from the ledger at report assembly
 * (`v3_research.canonical_state`). Every count and status line reads it when present;
 * `null` on every report written before it existed.
 */
export type V3CanonicalState = {
  version: number;
  findingTotal: number | null;
  verifiedFindingCount: number | null;
  primarySourceFindingCount: number | null;
  openGapCount: number | null;
  unresolvedDisagreementCount: number | null;
  councilStatusText: string | null;
  councilDegraded: boolean;
  chairReasonText: string | null;
  /** Report-status sentences repaired or withheld at assembly. */
  invariantViolations: number;
  /** ADR-091 — the run's web searches: the company web stage's plus the investigators'.
   *  ADR-095 — EXECUTED searches, from the one search-status producer. */
  webSearchesTotal: number | null;
  /** ADR-095 — of the executed web searches: planned, succeeded, failed, outcome unknown. */
  webSearchesPlanned: number | null;
  webSearchesSucceeded: number | null;
  webSearchesFailed: number | null;
  webSearchesOutcomeUnknown: number | null;
  /** ADR-095 review — of the succeeded, served from the same-day cache. */
  webSearchesFromCache: number | null;
  webStageSearches: number | null;
  investigatorSearches: number | null;
  /** ADR-095 review — Red Team objections to one finding each that no cited evidence
   *  answered. Never a disagreement between findings. */
  unresolvedChallengeCount: number | null;
  unresolvedChallenges: V3UnresolvedChallenge[];
  /** ADR-091 — primary documents the run read (one per document). */
  documentsRead: number | null;
  /** ADR-091 — how many of the open gaps the payload lists. */
  gapsListed: number | null;
  /** ADR-094 — the gap queue's counts, shown on the report page's research panel.
   *  Null on older reports. */
  gapQueue: V3GapQueueCounts | null;
};

/** ADR-095 review — one unresolved Red Team challenge, as the run recorded it. */
export type V3UnresolvedChallenge = {
  findingId: string;
  weaknessClass: string | null;
  text: string;
};

function readUnresolvedChallenges(v: unknown): V3UnresolvedChallenge[] {
  if (!isRecord(v)) return [];
  return records(v.items)
    .map((item) => ({
      findingId: str(item.finding_id) ?? "",
      weaknessClass: str(item.weakness_class),
      text: str(item.text) ?? "",
    }))
    .filter((item) => item.findingId !== "" && item.text !== "");
}

/** ADR-094 — how every gap of the run was routed and what the re-read did. */
export type V3GapQueueCounts = {
  created: number | null;
  mappedExisting: number | null;
  reread: number | null;
  /** Answered by a finding of the report. Never a re-read passage. */
  found: number | null;
  /** A held passage the re-read located that no finding has read (unverified). */
  locatedUnverified: number | null;
  failed: number | null;
  notRun: number | null;
  rereadQueries: number | null;
};

/** How the page labels the legacy V2 council beside a V3 run. */
export type V3LegacyCouncil = {
  label: string | null;
  statusText: string | null;
};

export type V3Challenges = {
  challenges: number;
  resolved: number;
  partiallyResolved: number;
  unresolved: number;
  withdrawnFindings: number;
  confidenceLowered: number;
  disagreementsCreated: number;
  /** Challenges aimed at a finding that is not in this run's ledger. */
  discardedUnknownTargets: number;
  /** Open-web W7: what the Red Team's web risk search contributed (counts). Null when
      the follow-up loop did not run, so every earlier report is unchanged. */
  riskEvidence: RiskEvidenceSummary | null;
  skippedUnchallengeable: { findingId: string | null; reason: string | null }[];
};

export type V3Consumption = {
  toolCalls: number | null;
  tasksRun: number | null;
  rounds: number | null;
  webSearchCalls: number | null;
  urlFetchCalls: number | null;
  documentsFetched: number | null;
  providerModelCalls: number | null;
  providerInputTokens: number | null;
  providerOutputTokens: number | null;
  providerCachedTokens: number | null;
  modelInputTokens: number | null;
  modelOutputTokens: number | null;
  modelCalls: number | null;
  findingsTotal: number | null;
  findingsWithdrawn: number | null;
  /** Findings not withdrawn by the red team. Read from `useful_findings`, falling
      back to the older, misleadingly named `verified_useful_findings`. */
  verifiedUsefulFindings: number | null;
  gapsOpen: number | null;
  estimatedCostUsd: number | null;
  /** Cost per useful finding (`cost_per_useful_finding`, else the older key). */
  costPerVerifiedUsefulFinding: number | null;
  /** Present when the run could not be priced. Unpriced is NOT free. */
  costUnknownBecause: string | null;
  byVendor: { vendor: string; calls: number; input: number; output: number }[];
};

export type V3Delta = {
  isFirstRun: boolean;
  unchangedCoreThesis: boolean | null;
  newEvidence: number;
  changedFacts: number;
  resolvedQuestions: number;
  newGaps: number;
  closedGaps: number;
  invalidatedFindings: number;
};

/**
 * How the company was classified, and by whom.
 *
 * Both vocabularies are kept. `industryRaw` is what the source itself said — for a US
 * filer, the SEC's own SIC description — and `industry` is the platform's canonical
 * label, the one methodology is selected on. Showing only the second would ask the
 * reader to take the translation on faith; showing both lets them check it.
 */
export type V3Classification = {
  sector: string | null;
  industry: string | null;
  /** The classification source's own words, before normalisation. */
  industryRaw: string | null;
  sicCode: string | null;
  /** Provenance tier: `T2_regulator_or_gov` for a SIC-derived classification. */
  tier: string | null;
  /** How the canonical industry was reached: `sec_sic`, `stored_industry`, … */
  source: string | null;
  /** True when the classification is the platform's own estimate, not a sourced fact. */
  isInferred: boolean | null;
};

/* ── The professional research report (V3.18.8) ────────────────────────────────────
 *
 * `v3_research.professional_research` is the report a reader reads: thirteen sections
 * assembled from the ledger, in which every finding appears ONCE, in the section its
 * domain owns, under a short label ("F3") that every other section refers to. The types
 * below mirror `app/services/pipeline/professional_research.py`; the key sets are pinned
 * against a producer payload in `tests/e2e/professional-research-report.spec.ts`. */

/** A sentence the report states, and the findings (by label) it rests on. */
export type LabelledSentence = { text: string; labels: string[] };

export type ProfessionalSectionStatus =
  | "evidenced"
  | "partially_evidenced"
  | "not_established"
  | "no_thesis";

export type ProfessionalFinding = {
  /** "F3" — the handle every other section uses instead of restating the finding. */
  label: string | null;
  findingId: string | null;
  statement: string;
  questionKey: string | null;
  domain: string | null;
  domainLabel: string | null;
  evidenceIds: string[];
  calculationIds: string[];
  sourceKinds: string[];
  confidence: string | null;
  direction: string | null;
  periodKey: string | null;
  references: string[];
  /** When the cited source was published (ISO date). */
  sourcePublishedAt: string | null;
  /** "current" guidance, "prior" (superseded) guidance, or null when never compared. */
  guidanceStatus: "current" | "prior" | null;
  /** Prior guidance only: the label of the finding that superseded it, and when. */
  supersededByLabel: string | null;
  supersededOn: string | null;
  /** Which of its fields were superseded (labels) — the rest may still be current. */
  supersededFields: string[];
  /** Current guidance only: the prior statements it replaced. */
  supersedes: { label: string | null; sourcePublishedAt: string | null }[];
  /** ADR-091 — another company's figure shown as context, never as a peer benchmark,
      because no comparable company was found. Null on every other finding. */
  contextLabel: string | null;
};

/** A question a section was asked and could not settle. */
export type ProfessionalOpenQuestion = {
  questionKey: string | null;
  text: string | null;
  whyItMatters: string | null;
  contractStatus: string | null;
  unresolvedReason: string | null;
  /** What evidence would settle it. */
  missing: string[];
};

export type ProfessionalThesis = {
  text: string | null;
  dimensions: string[];
  themes: string[];
  matchedTheme: string | null;
  relevanceReason: string | null;
  councilRationale: string | null;
};

export type ThesisDimension = {
  questionKey: string | null;
  dimension: string;
  status: ProfessionalSectionStatus | null;
  findingLabels: string[];
  /**
   * Why findings sit under a dimension that is not established: they are findings on
   * the question, and they do not NAME the dimension, so they are not exposure to it.
   * Present only when there are such findings.
   */
  note: string | null;
};

export type SizeFit = {
  requested: string[];
  marketCapUsd: number | null;
  /** null is "could not be determined", which is not the same as "does not fit". */
  fits: boolean | null;
  note: string | null;
};

export type CommodityRow = {
  commodity: string | null;
  displayName: string | null;
  latestPeriod: string | null;
  latestValue: number | null;
  unit: string | null;
  change12mPct: number | null;
  change36mPct: number | null;
  sourceTier: string | null;
  evidenceId: string | null;
};

/** One company's figures in the peer comparison. A null is unsourced — never zero. */
export type PeerRow = {
  ticker: string;
  isSubject: boolean;
  period: string | null;
  revenueUsdM: number | null;
  operatingMarginPct: number | null;
  netMarginPct: number | null;
  cashConversion: number | null;
  capexToOcfPct: number | null;
  netDebtUsdM: number | null;
};

export type PlatformEvidenceGap = {
  description: string;
  questionKey: string | null;
  knowledgeState: string | null;
  /** The final reconciliation's verdict: "partially_closed" or "still_open" (closed
      and superseded gaps are never listed). Null on older reports. */
  reconciliationStatus: string | null;
  /** Labels of the findings that partly address it. */
  partiallyAddressedBy: string[];
  /** ADR-086 report status ("PARTIALLY_CLOSED", "NONCOMPARABLE", …). Null on older
      reports. */
  gapStatus: string | null;
  /** ADR-094 — the gap queue's result and its honest wording. Null when the queue did
      not run (older reports). */
  resolution: GapResolutionView | null;
};

/** ADR-094 — one gap's research state, as the backend worded it. */
export type GapResolutionView = {
  result: string | null;
  route: string | null;
  words: string | null;
  /** Only NOT_FOUND_AFTER_SEARCH may be shown as "not found in the evidence". */
  maySayNotFound: boolean;
  foundIn: string[];
};

type SectionHead = {
  key: string;
  title: string;
  lead: LabelledSentence | null;
};

export type SynthesisSection = SectionHead & {
  kind: "synthesis";
  sentences: LabelledSentence[];
  /** "deterministic" or "editor_model_verified", read as stored. */
  author: string | null;
};

/** A section one research domain owns: its findings, its status, its open questions. */
export type DomainSection = SectionHead & {
  kind: "domain";
  status: ProfessionalSectionStatus | null;
  findings: ProfessionalFinding[];
  findingsOmitted: number;
  openQuestions: ProfessionalOpenQuestion[];
  questionsAsked: number | null;
  note: string | null;
  /** thesis_fit only. */
  thesis: ProfessionalThesis | null;
  dimensions: ThesisDimension[];
  sizeFit: SizeFit | null;
  /** industry_and_market only. */
  commodityTable: CommodityRow[];
  /** V3.21.4 (industry_and_market): dated, attributed market statistics (Ember, IRENA,
      EIA) for the listing / domicile country, chosen by electricity layer. Null when every
      industry data source is off, and on older reports. */
  industryContext: IndustryContextBlock | null;
  /** competitive_position only. */
  peerTable: PeerRow[];
  /** ADR-089 (competitive_position): why no peer comparison is shown when no held
      company in the industry was comparable. Null when peers were selected, when no
      peer set ran, and on older reports. */
  peerSelectionNote: string | null;
  /** ADR-069 (financial_capacity, competitive_position): why generic metrics such as
      cash conversion or net debt are not shown for this business model. Null on every
      company the generic metrics describe, and on older reports. */
  metricsNote: string | null;
  /** Open-web W5: the findings here that rest on web documents (competitive_position,
      industry_and_market, growth_and_catalysts, risks_and_counter_thesis). Null on every
      report written before open-web research. */
  webEvidence: WebEvidenceBlock | null;
  /** V3.20 slice 2.6 (business_model): customers, suppliers, parent & group, each with
      its citations and a disclosed / not disclosed / not researched state. Null when the
      relationship graph is off, and on older reports. */
  relationships: RelationshipBlock | null;
  /** V3.20 slice 7.3 (business_model): named customers vs published grid plans. Null outside
      the electricity stack, and on older reports. */
  demandTriangulation: DemandTriangulationBlock | null;
  /** V3.20 slice 3.4 (valuation_context): US-registered funds / ETFs holding the
      company (SEC N-PORT). Null when off, and on older reports. */
  passiveOwnership: PassiveOwnershipBlock | null;
  /** V3.20 slice 4.4 (financial_capacity): filed quarterly results vs the pre-report
      third-party expectation and guidance. Null when off, and on older reports. */
  earningsTrackRecord: EarningsTrackRecordBlock | null;
  /** V3.20 slice 5.2 (business_model): layers of the electricity stack with revenue share
      and quoted evidence. Null when off, and on older reports. */
  electricityLayers: ElectricityLayersBlock | null;
  /** V3.20 slice 5.4 (operations): capacity in its natural unit, expansions, utilisation
      and certificates from cited findings. Null unless the company is in the electricity
      stack, and on older reports. */
  realAsset: RealAssetBlock | null;
  /** V3.21 slice 21.5 (competitive_position): certificates by body with their
      verification states and STL membership. Null when off, outside the electricity
      stack, and on older reports. */
  qualificationEvidence: QualificationEvidenceBlock | null;
  /** V3.20 slice 6.3 (valuation_context): the obscurity score with its components.
      Null when off, and on older reports. */
  obscurity: ObscurityBlock | null;
  /** V3.20 slice 6.2 (growth_and_catalysts): change events in held disclosures and
      Form 4 insider purchase clusters. Null when off or nothing found, and on older
      reports. */
  changeEvents: ChangeEventsBlock | null;
  /** V3.21.6 (growth_and_catalysts): recent trade-press headlines naming the company.
      Null when off or none, and on older reports. */
  tradePressMentions: TradePressMentionsBlock | null;
  /** V3.20 slice 8.1 (valuation_context): enterprise value and multiples over dated,
      cited inputs. Null when off or no input, and on older reports. */
  enterpriseValue: EnterpriseValueBlock | null;
  /** V3.20 slice 8.2 (valuation_context): companies researched in the same electricity
      layer, from the comparable-set store. Null when none, and on older reports. */
  layerPeers: LayerPeersBlock | null;
  /** V3.20 slice 8.3 (valuation_context): admin-approved deals in the same electricity
      layer, each cited. Null when none, and on older reports. */
  precedentTransactions: PrecedentTransactionsBlock | null;
  marketImplied: MarketImpliedBlock | null;
  /** V3.20 slice 8.5 (financial_capacity): debt maturity ladder, diluted shares, contract
      balances from SEC XBRL. Null when off / nothing tagged, and on older reports. */
  financialDepth: FinancialDepthBlock | null;
  latestPeriod: LatestPeriodBlock | null;
};

/** Refers to findings by label; it never restates them. */
export type ChangeSection = SectionHead & {
  kind: "change";
  counterThesisLabels: string[];
  catalystLabels: string[];
  unestablishedThesisDimensions: string[];
  evidenceToSettle: { questionKey: string; missing: string[] }[];
};

export type EvidenceSection = SectionHead & {
  kind: "evidence";
  sourceDiversity: {
    acquiredBySourceKind: Record<string, number>;
    acquiredDistinctSources: number | null;
    findingsCitingKind: Record<string, number>;
    explanation: string | null;
  } | null;
  questionsByContractStatus: Record<string, number>;
  unresolvedByReason: Record<string, number>;
  /** What the platform could not acquire — a limit of the research, not of the company. */
  platformEvidenceGaps: PlatformEvidenceGap[];
  /** Findings about the company, by label. */
  businessRiskLabels: string[];
  explanation: string | null;
  domainCost: { domain: string; counts: Record<string, number> }[];
  /** Open-web W5: what the web stage did, including the sources it found but could not
      read. Null on every report written before open-web research. */
  webResearch: WebResearchQuality | null;
  /** V3.21 slice 21.7: sponsored / independent research coverage pages, with absence
      stated as what was looked at. Null when off, and on older reports. */
  independentResearch: IndependentResearchBlock | null;
};

export type ProfessionalSection =
  | SynthesisSection
  | DomainSection
  | ChangeSection
  | EvidenceSection;

export type ProfessionalEditor = {
  used: boolean | null;
  reason: string | null;
  synthesisSentencesKept: number | null;
  leadsKept: number | null;
  rejectedByReason: Record<string, number>;
  fallback: boolean | null;
};

export type ProfessionalResearch = {
  version: number | null;
  subject: {
    ticker: string | null;
    name: string | null;
    /** Item 20 — "development_stage_resource" when the stage detector proved it. */
    stage?: string | null;
  } | null;
  sections: ProfessionalSection[];
  /** Findings shown across all sections. Zero means the ledger had nothing to say. */
  findingCount: number;
  findingLabels: Record<string, string>;
  councilConvened: boolean | null;
  editor: ProfessionalEditor | null;
  disclaimer: string | null;
  /** V3.20 slice 9.2 (ADR-098): the computed research verdict. Null when off, and on
      older reports. */
  verdict: ResearchVerdictBlock | null;
  /** V3.20 slice 8.6 wiring (ADR-099): the computed valuation range beside a dated price.
      Null when the engine is off, and on older reports. */
  valuation: ValuationRangeBlock | null;
  /** V3.20 slice 9.3: the report's self-critique (bear case, weakest links). Null when
      off, and on older reports. */
  selfCritique: SelfCritiqueBlock | null;
  /** V3.20 slice 10.2: cited non-English passages by evidence id — the original and
      its machine translation. Empty when off, and on older reports. */
  translatedCitations: Record<string, TranslatedCitation>;
  /** V3.23 (ADR-133): company profile, competitors, relative valuation and the brief's
      paragraphs. Null when not built, and on older reports. */
  investorBrief?: InvestorBriefBlock | null;
};

export type V3Research = {
  runId: string | null;
  mode: string | null;
  /** Which limit or condition ended the investigation loop. */
  stoppedBy: string | null;
  stoppedByALimit: boolean | null;
  isCompleteAnalysis: boolean | null;
  councilMayConvene: boolean | null;
  rounds: number | null;
  tasksRun: number | null;
  toolCalls: number | null;
  /** Citations the investigator emitted that resolved to nothing, and were dropped. */
  fabricatedCitationsDiscarded: number | null;
  blockingOpenQuestions: string[];
  elapsedSeconds: number | null;
  /** Why the run produced less than a full one. Never invented — read as stored. */
  degraded: string[];
  error: string | null;
  findings: V3Finding[];
  gaps: V3Gap[];
  council: V3Council | null;
  challenges: V3Challenges | null;
  chair: V3Chair | null;
  external: V3ExternalResearch | null;
  consumption: V3Consumption | null;
  delta: V3Delta | null;
  classification: V3Classification | null;
  routing: { slot: string; vendor: string | null; reason: string | null }[];
  /** The reader-facing report assembled from the ledger, when the run produced one. */
  professionalResearch: ProfessionalResearch | null;
  /** How the run's gaps and the V2 report's own gap statements were reconciled
      against its findings. Null on reports written before reconciliation existed. */
  gapReconciliation: V3GapReconciliation | null;
  /** Item 21 — the issuer's own statements as the run found them. Null on reports
      written before this existed. */
  financialStatements: V3FinancialStatements | null;
  /** Open-web W5/W7: the company web stage's run record. Null unless the stage ran. */
  webContext: WebContext | null;
  /** ADR-082 — the canonical research state. Null on reports written before it. */
  canonicalState: V3CanonicalState | null;
  /** ADR-082 — the legacy V2 council's label and true status. Null when absent. */
  legacyCouncil: V3LegacyCouncil | null;
};

/**
 * Item 21 — which of the reporting situations a report is in. Never merged into one
 * "Not reported": an acquired-but-unread annual report and an issuer that filed none are
 * opposite statements.
 */
export type StatementStateKind =
  | "facts_extracted"
  | "report_acquired_facts_not_extracted"
  | "not_acquired"
  | "not_reported_by_issuer";

export type StatementState = {
  state: StatementStateKind;
  /** "FY2025" when known — the extracted period, or the period the document names. */
  period: string | null;
  /** The backend's own sentence, e.g. "FY2025 annual report acquired (2026-04-30) —
      figures not yet extracted". */
  label: string;
  reason: string | null;
};

export type DerivedMetric = {
  key: string;
  label: string;
  basis: string | null;
  computed: boolean;
  value: number | null;
  periodKey: string | null;
  refusalDetail: string | null;
  interpretation: string | null;
  /** ADR-096 — which liquidity components the runway used, or what it excludes. */
  liquidityNote: string | null;
};

export type V3FinancialStatements = {
  annual: StatementState | null;
  currentPeriod: StatementState | null;
  reportingPeriods: {
    latestAnnual: string | null;
    latestInterim: string | null;
    latestQuarter: string | null;
    latestCurrent: string | null;
  };
  /** `<field>_primary_filing` / `<field>_current_period` datapoints, the V2 shape. */
  slots: Record<string, unknown>;
  derived: DerivedMetric[];
  conflictCount: number;
  /** Item 20 — "Revenue: pre-revenue / not applicable yet" for a proved developer. */
  revenueStatus: { label: string; note: string | null } | null;
  /** ADR-091 — the latest part-year period the run HOLDS
      (`canonical_state.status.latest_interim`): a quarter is an interim period, and an
      interim stated only in issuer findings is labelled so. Null when none is held. */
  canonicalLatestInterim?: string | null;
};

/** A V2 gap statement, labelled against the V3 findings. */
export type V2ItemLabel = {
  /** V2 `missing_information` field, verbatim; or a council concern's normalised text. */
  key: string;
  /** "closed" | "partially_closed" | "superseded" | "still_open". */
  status: string;
  findingIds: string[];
  /** Council concerns only: the agent that raised it and its position in that agent's
      list — a handle besides the text. */
  agent: string | null;
  index: number | null;
};

export type V3GapReconciliation = {
  counts: Record<string, number>;
  v2MissingInformation: V2ItemLabel[];
  v2CouncilConcerns: V2ItemLabel[];
};

const isRecord = (v: unknown): v is Record<string, unknown> =>
  typeof v === "object" && v !== null && !Array.isArray(v);

const str = (v: unknown): string | null =>
  typeof v === "string" && v.trim() ? v.trim() : null;

const num = (v: unknown): number | null =>
  typeof v === "number" && Number.isFinite(v) ? v : null;

const bool = (v: unknown): boolean | null =>
  typeof v === "boolean" ? v : null;

const strings = (v: unknown): string[] =>
  Array.isArray(v) ? v.map(str).filter((s): s is string => s !== null) : [];

const records = (v: unknown): Record<string, unknown>[] =>
  Array.isArray(v) ? v.filter(isRecord) : [];

/** A `{name: count}` map, keeping only the entries that really are counts. */
function counts(v: unknown): Record<string, number> {
  if (!isRecord(v)) return {};
  const out: Record<string, number> = {};
  for (const [k, raw] of Object.entries(v)) {
    const n = num(raw);
    if (n !== null) out[k] = n;
  }
  return out;
}

function readFinding(r: Record<string, unknown>): V3Finding | null {
  const statement = str(r.statement);
  if (!statement) return null;
  return {
    findingId: str(r.finding_id),
    statement,
    mechanism: str(r.mechanism),
    direction: str(r.direction),
    confidence: str(r.confidence),
    evidenceIds: strings(r.evidence_ids),
    calculationIds: strings(r.calculation_ids),
    periodKey: str(r.period_key),
    scopeKey: str(r.scope_key),
    originatingRole: str(r.originating_role),
    verificationStatus: str(r.verification_status),
  };
}

function readGap(r: Record<string, unknown>): V3Gap | null {
  const description = str(r.description);
  if (!description) return null;
  return {
    gapId: str(r.gap_id),
    gapType: str(r.gap_type),
    description,
    whyItMatters: str(r.why_it_matters),
    status: str(r.status),
    closable: bool(r.closable),
  };
}

function readLead(r: Record<string, unknown>): ExternalLead | null {
  const claim = str(r.claim);
  if (!claim) return null;
  const evidenceId = str(r.evidence_id);
  return {
    claim,
    status: str(r.status),
    rejectionReason: str(r.rejection_reason),
    // The producer's key is `detail`; `rejection_detail` is accepted because an
    // older payload may carry it and a stored report is never rewritten.
    rejectionDetail: str(r.detail) ?? str(r.rejection_detail),
    claimedValue: str(r.claimed_value),
    claimedPeriod: str(r.claimed_period),
    claimedScope: str(r.claimed_scope),
    periodVerified: bool(r.period_verified),
    scopeVerified: bool(r.scope_verified),
    host: str(r.host),
    fetchedUrl: str(r.fetched_url),
    contentHash: str(r.content_hash),
    evidenceId,
    // The backend states this explicitly; the id alone is the fallback. Neither is
    // inferred from `status` — a lead could be marked verified by a future path that
    // did not mint evidence, and this flag must mean "InvestingBuddy holds the bytes".
    isEvidence: bool(r.is_canonical_evidence) ?? evidenceId !== null,
    sourceTier: str(r.source_tier),
    corroboratingOnly: bool(r.corroborating_only) ?? false,
  };
}

function readExternal(v: unknown): V3ExternalResearch | null {
  if (!isRecord(v) || Object.keys(v).length === 0) return null;
  const leads = records(v.leads)
    .map(readLead)
    .filter((l): l is ExternalLead => l !== null);
  const discovered = num(v.leads_discovered) ?? leads.length;
  if (discovered === 0 && leads.length === 0) return null;
  return {
    leadsDiscovered: discovered,
    leadsByStatus: counts(v.leads_by_status),
    rejectedByReason: counts(v.leads_rejected_by_reason),
    sourcesRetrieved: num(v.sources_retrieved_by_investingbuddy) ?? 0,
    evidencePromoted: num(v.evidence_promoted) ?? 0,
    leads,
    note: str(v.note),
  };
}

function readChair(v: unknown): V3Chair | null {
  if (!isRecord(v)) return null;
  const label = str(v.label);
  const synthesis = str(v.synthesis);
  if (!label && !synthesis) return null;
  return {
    label,
    fundamentalSetup: str(v.fundamental_setup),
    synthesis,
    keyPoints: records(v.key_points)
      .map((p) => ({
        text: str(p.text) ?? "",
        findingId: str(p.finding_id),
        evidenceIds: strings(p.evidence_ids),
      }))
      .filter((p) => p.text !== ""),
    openQuestions: strings(v.open_questions),
    unresolvedDisagreementIds: strings(v.unresolved_disagreement_ids),
    deterministicFallback: bool(v.deterministic_fallback) ?? false,
    fallbackReason: str(v.fallback_reason),
  };
}

function readCouncil(v: unknown): V3Council | null {
  if (!isRecord(v)) return null;
  const convened = bool(v.convened);
  if (convened === null) return null;
  return {
    convened,
    refusalReason: str(v.refusal_reason),
    refusalDetail: str(v.refusal_detail),
    findingCount: num(v.finding_count),
    verifiedFindingCount: num(v.verified_finding_count),
    primarySourceFindingCount: num(v.primary_source_finding_count),
    gapCount: num(v.gap_count),
    disagreementCount: num(v.disagreement_count),
    unresolvedDisagreementCount: num(v.unresolved_disagreement_count),
  };
}

function readChallenges(v: unknown): V3Challenges | null {
  if (!isRecord(v)) return null;
  const challenges = num(v.challenges);
  if (challenges === null) return null;
  return {
    challenges,
    resolved: num(v.resolved) ?? 0,
    partiallyResolved: num(v.partially_resolved) ?? 0,
    unresolved: num(v.unresolved) ?? 0,
    withdrawnFindings: num(v.withdrawn_findings) ?? 0,
    confidenceLowered: num(v.confidence_lowered) ?? 0,
    disagreementsCreated: num(v.disagreements_created) ?? 0,
    discardedUnknownTargets: num(v.discarded_unknown_targets) ?? 0,
    riskEvidence: readRiskEvidenceSummary(v),
    skippedUnchallengeable: records(v.skipped_unchallengeable).map((s) => ({
      findingId: str(s.finding_id),
      reason: str(s.reason),
    })),
  };
}

function readConsumption(v: unknown): V3Consumption | null {
  if (!isRecord(v) || Object.keys(v).length === 0) return null;
  const model = isRecord(v.model) ? v.model : {};
  const byVendorRaw = isRecord(v.model_by_vendor) ? v.model_by_vendor : {};
  return {
    toolCalls: num(v.tool_calls),
    tasksRun: num(v.tasks_run),
    rounds: num(v.rounds),
    webSearchCalls: num(v.web_search_calls),
    urlFetchCalls: num(v.url_fetch_calls),
    documentsFetched: num(v.documents_fetched),
    providerModelCalls: num(v.provider_model_calls),
    providerInputTokens: num(v.provider_input_tokens),
    providerOutputTokens: num(v.provider_output_tokens),
    providerCachedTokens: num(v.provider_cached_tokens),
    modelInputTokens: num(model.model_input_tokens),
    modelOutputTokens: num(model.model_output_tokens),
    modelCalls: num(model.model_calls),
    findingsTotal: num(v.findings_total),
    findingsWithdrawn: num(v.findings_withdrawn_by_red_team),
    verifiedUsefulFindings: num(v.useful_findings) ?? num(v.verified_useful_findings),
    gapsOpen: num(v.gaps_open),
    estimatedCostUsd: num(v.estimated_cost_usd),
    costPerVerifiedUsefulFinding:
      num(v.cost_per_useful_finding) ?? num(v.cost_per_verified_useful_finding),
    costUnknownBecause: str(v.cost_is_unknown_because),
    byVendor: Object.entries(byVendorRaw)
      .map(([vendor, raw]) => {
        const b = isRecord(raw) ? raw : {};
        return {
          vendor,
          calls: num(b.calls) ?? 0,
          input: num(b.input) ?? 0,
          output: num(b.output) ?? 0,
        };
      })
      .sort((a, b) => b.input - a.input),
  };
}

function readDelta(v: unknown): V3Delta | null {
  if (!isRecord(v)) return null;
  const c = isRecord(v.counts) ? v.counts : {};
  return {
    isFirstRun: bool(v.is_first_run) ?? false,
    unchangedCoreThesis: bool(v.unchanged_core_thesis),
    newEvidence: num(c.new_evidence) ?? 0,
    changedFacts: num(c.changed_facts) ?? 0,
    resolvedQuestions: num(c.resolved_questions) ?? 0,
    newGaps: num(c.new_gaps) ?? 0,
    closedGaps: num(c.closed_gaps) ?? 0,
    invalidatedFindings: num(c.invalidated_findings) ?? 0,
  };
}

/**
 * Read the V3 block off a report's `source_summary_json`.
 *
 * Returns `null` when there is no V3 run to show — no payload, or a payload recording a
 * run that never started. A run that FAILED is not null: the failure is the most
 * important thing on the page, and hiding it would leave the reader believing the
 * research simply had nothing to add.
 */
function readClassification(raw: unknown): V3Classification | null {
  if (!isRecord(raw)) return null;
  const sector = str(raw.sector);
  const industry = str(raw.industry);
  const industryRaw = str(raw.industry_raw);
  // A payload with nothing in it is absence, not an unclassified company: reports
  // written before this field existed must render exactly as they did.
  if (!sector && !industry && !industryRaw && !str(raw.sic_code)) return null;
  return {
    sector,
    industry,
    industryRaw,
    sicCode: str(raw.sic_code),
    tier: str(raw.tier),
    source: str(raw.source),
    isInferred: bool(raw.is_inferred),
  };
}

const SECTION_STATUSES: readonly ProfessionalSectionStatus[] = [
  "evidenced",
  "partially_evidenced",
  "not_established",
  "no_thesis",
];

function sectionStatus(v: unknown): ProfessionalSectionStatus | null {
  const s = str(v);
  return SECTION_STATUSES.find((known) => known === s) ?? null;
}

function readSentence(v: unknown): LabelledSentence | null {
  if (!isRecord(v)) return null;
  const text = str(v.text);
  return text ? { text, labels: strings(v.labels) } : null;
}

function readProfessionalFinding(r: Record<string, unknown>): ProfessionalFinding | null {
  const statement = str(r.statement);
  if (!statement) return null;
  return {
    label: str(r.label),
    findingId: str(r.finding_id),
    statement,
    questionKey: str(r.question_key),
    domain: str(r.domain),
    domainLabel: str(r.domain_label),
    evidenceIds: strings(r.evidence_ids),
    calculationIds: strings(r.calculation_ids),
    sourceKinds: strings(r.source_kinds),
    // The producer writes a float (0–1); a string is tolerated for older payloads.
    confidence:
      num(r.confidence) !== null ? String(num(r.confidence)) : str(r.confidence),
    direction: str(r.direction),
    periodKey: str(r.period_key),
    references: strings(r.references),
    sourcePublishedAt: str(r.source_published_at),
    guidanceStatus:
      r.guidance_status === "current" || r.guidance_status === "prior"
        ? r.guidance_status
        : null,
    supersededByLabel: str(r.superseded_by_label),
    supersededOn: str(r.superseded_on),
    supersededFields: strings(r.superseded_fields),
    supersedes: records(r.supersedes).map((x) => ({
      label: str(x.label),
      sourcePublishedAt: str(x.source_published_at),
    })),
    contextLabel: r.context_only === true ? str(r.context_label) : null,
  };
}

function readOpenQuestion(r: Record<string, unknown>): ProfessionalOpenQuestion | null {
  const questionKey = str(r.question_key);
  const text = str(r.text);
  if (!questionKey && !text) return null;
  return {
    questionKey,
    text,
    whyItMatters: str(r.why_it_matters),
    contractStatus: str(r.contract_status),
    unresolvedReason: str(r.unresolved_reason),
    missing: strings(r.missing),
  };
}

function readThesis(v: unknown): ProfessionalThesis | null {
  if (!isRecord(v)) return null;
  const thesis: ProfessionalThesis = {
    text: str(v.thesis_text),
    dimensions: strings(v.dimensions),
    themes: strings(v.themes),
    matchedTheme: str(v.matched_theme),
    relevanceReason: str(v.relevance_reason),
    councilRationale: str(v.council_rationale),
  };
  return thesis.text || thesis.dimensions.length > 0 || thesis.themes.length > 0
    ? thesis
    : null;
}

function readSizeFit(v: unknown): SizeFit | null {
  if (!isRecord(v)) return null;
  return {
    requested: strings(v.requested),
    marketCapUsd: num(v.market_cap_usd),
    fits: bool(v.fits),
    note: str(v.note),
  };
}

function readCommodityRow(r: Record<string, unknown>): CommodityRow | null {
  const commodity = str(r.commodity);
  const displayName = str(r.display_name);
  if (!commodity && !displayName) return null;
  return {
    commodity,
    displayName,
    latestPeriod: str(r.latest_period),
    latestValue: num(r.latest_value),
    unit: str(r.unit),
    change12mPct: num(r.change_12m_pct),
    change36mPct: num(r.change_36m_pct),
    sourceTier: str(r.source_tier),
    evidenceId: str(r.evidence_id),
  };
}

function readPeerRow(r: Record<string, unknown>): PeerRow | null {
  const ticker = str(r.ticker);
  if (!ticker) return null;
  return {
    ticker,
    isSubject: bool(r.is_subject) ?? false,
    period: str(r.period),
    revenueUsdM: num(r.revenue_usd_m),
    operatingMarginPct: num(r.operating_margin_pct),
    netMarginPct: num(r.net_margin_pct),
    cashConversion: num(r.cash_conversion),
    capexToOcfPct: num(r.capex_to_ocf_pct),
    netDebtUsdM: num(r.net_debt_usd_m),
  };
}

function readDomainSection(
  head: SectionHead,
  r: Record<string, unknown>,
): DomainSection {
  return {
    ...head,
    kind: "domain",
    status: sectionStatus(r.status),
    findings: records(r.findings)
      .map(readProfessionalFinding)
      .filter((f): f is ProfessionalFinding => f !== null),
    findingsOmitted: num(r.findings_omitted) ?? 0,
    openQuestions: records(r.open_questions)
      .map(readOpenQuestion)
      .filter((q): q is ProfessionalOpenQuestion => q !== null),
    questionsAsked: num(r.questions_asked),
    note: str(r.note),
    thesis: readThesis(r.thesis),
    dimensions: records(r.dimensions)
      .map((d) => {
        const dimension = str(d.dimension);
        return dimension
          ? {
              questionKey: str(d.question_key),
              dimension,
              status: sectionStatus(d.status),
              findingLabels: strings(d.finding_labels),
              note: str(d.note),
            }
          : null;
      })
      .filter((d): d is ThesisDimension => d !== null),
    sizeFit: readSizeFit(r.size_fit),
    commodityTable: records(r.commodity_table)
      .map(readCommodityRow)
      .filter((row): row is CommodityRow => row !== null),
    industryContext: readIndustryContextBlock(r.industry_context),
    peerTable: records(r.peer_table)
      .map(readPeerRow)
      .filter((row): row is PeerRow => row !== null),
    peerSelectionNote: isRecord(r.peer_selection) ? str(r.peer_selection.note) : null,
    metricsNote: str(r.metrics_note),
    webEvidence: readWebEvidenceBlock(r.web_evidence),
    relationships: readRelationshipBlock(r.relationships),
    demandTriangulation: readDemandTriangulationBlock(r.demand_triangulation),
    passiveOwnership: readPassiveOwnershipBlock(r.passive_ownership),
    earningsTrackRecord: readEarningsTrackRecordBlock(r.earnings_track_record),
    electricityLayers: readElectricityLayersBlock(r.electricity_layers),
    realAsset: readRealAssetBlock(r.real_asset),
    qualificationEvidence: readQualificationEvidenceBlock(r.qualification_evidence),
    obscurity: readObscurityBlock(r.obscurity),
    changeEvents: readChangeEventsBlock(r.change_events),
    tradePressMentions: readTradePressMentionsBlock(r.trade_press_mentions),
    enterpriseValue: readEnterpriseValueBlock(r.enterprise_value),
    layerPeers: readLayerPeersBlock(r.layer_peers),
    precedentTransactions: readPrecedentTransactionsBlock(r.precedent_transactions),
    marketImplied: readMarketImpliedBlock(r.market_implied),
    financialDepth: readFinancialDepthBlock(r.financial_depth),
    latestPeriod: readLatestPeriodBlock(r.latest_period),
  };
}

function readEvidenceSection(
  head: SectionHead,
  r: Record<string, unknown>,
): EvidenceSection {
  const diversity = isRecord(r.source_diversity) ? r.source_diversity : null;
  return {
    ...head,
    kind: "evidence",
    sourceDiversity: diversity
      ? {
          acquiredBySourceKind: counts(diversity.acquired_distinct_sources_by_kind),
          acquiredDistinctSources: num(diversity.acquired_distinct_sources),
          findingsCitingKind: counts(diversity.findings_citing_kind),
          explanation: str(diversity.explanation),
        }
      : null,
    questionsByContractStatus: counts(r.questions_by_contract_status),
    unresolvedByReason: counts(r.unresolved_by_reason),
    platformEvidenceGaps: records(r.platform_evidence_gaps)
      .map((g) => {
        const description = str(g.description);
        return description
          ? {
              description,
              questionKey: str(g.question_key),
              knowledgeState: str(g.knowledge_state),
              reconciliationStatus: str(g.reconciliation_status),
              partiallyAddressedBy: strings(g.partially_addressed_by),
              gapStatus: str(g.gap_status),
              resolution: readGapResolution(g.resolution),
            }
          : null;
      })
      .filter((g): g is PlatformEvidenceGap => g !== null),
    businessRiskLabels: strings(r.business_risk_labels),
    explanation: str(r.explanation),
    domainCost: Object.entries(isRecord(r.domain_cost) ? r.domain_cost : {})
      .map(([domain, raw]) => ({ domain, counts: counts(raw) }))
      .filter((d) => Object.keys(d.counts).length > 0),
    webResearch: readWebResearchQuality(r.web_research),
    independentResearch: readIndependentResearchBlock(r.independent_research),
  };
}

function readProfessionalSection(r: Record<string, unknown>): ProfessionalSection | null {
  const key = str(r.key);
  const title = str(r.title);
  if (!key || !title) return null;
  const head: SectionHead = { key, title, lead: readSentence(r.lead) };
  // The three sections no single domain owns are recognised by key; every other key is
  // a domain section, so a section the producer adds later still renders its findings.
  if (key === "executive_synthesis") {
    return {
      ...head,
      kind: "synthesis",
      sentences: (Array.isArray(r.sentences) ? r.sentences : [])
        .map(readSentence)
        .filter((s): s is LabelledSentence => s !== null),
      author: str(r.author),
    };
  }
  if (key === "what_would_change_the_thesis") {
    return {
      ...head,
      kind: "change",
      counterThesisLabels: strings(r.counter_thesis_labels),
      catalystLabels: strings(r.catalyst_labels),
      unestablishedThesisDimensions: strings(r.unestablished_thesis_dimensions),
      evidenceToSettle: records(r.evidence_that_would_settle_open_questions)
        .map((q) => ({ questionKey: str(q.question_key) ?? "", missing: strings(q.missing) }))
        .filter((q) => q.questionKey !== "" && q.missing.length > 0),
    };
  }
  if (key === "evidence_quality_and_gaps") return readEvidenceSection(head, r);
  return readDomainSection(head, r);
}

/**
 * Read `professional_research` off the raw `v3_research` payload.
 *
 * `null` unless there is at least one readable section: an empty report is absence, and
 * the page then renders exactly as it did before this report existed. Never throws — a
 * field of the wrong type is dropped, not trusted.
 */
export function readProfessionalResearch(v3Payload: unknown): ProfessionalResearch | null {
  if (!isRecord(v3Payload)) return null;
  const raw = v3Payload.professional_research;
  if (!isRecord(raw) || !Array.isArray(raw.sections) || raw.sections.length === 0) {
    return null;
  }
  const read = records(raw.sections)
    .map(readProfessionalSection)
    .filter((s): s is ProfessionalSection => s !== null);
  if (read.length === 0) return null;
  // ADR-095 — the web stage's search counts come from the one search-status block
  // (`canonical_state.searches.web_stage_total`) whenever the report carries it.
  const stage = canonicalWebStageSearches(v3Payload.canonical_state);
  const sections = stage
    ? read.map((section): ProfessionalSection =>
        section.kind === "evidence" && section.webResearch
          ? {
              ...section,
              webResearch: {
                ...section.webResearch,
                searchesRun: stage.executed,
                searchesPlanned: stage.planned,
                searchesSucceeded: stage.succeeded,
                searchesFailed: stage.failed,
              },
            }
          : section,
      )
    : read;

  const subject = isRecord(raw.subject)
    ? {
        ticker: str(raw.subject.ticker),
        name: str(raw.subject.name),
        // Only when the backend stated one, so every other subject is unchanged.
        ...(str(raw.subject.stage) ? { stage: str(raw.subject.stage) } : {}),
      }
    : null;
  const editor = isRecord(raw.editor)
    ? {
        used: bool(raw.editor.used),
        reason: str(raw.editor.reason),
        synthesisSentencesKept: num(raw.editor.synthesis_sentences_kept),
        leadsKept: num(raw.editor.leads_kept),
        rejectedByReason: counts(raw.editor.rejected_by_reason),
        fallback: bool(raw.editor.fallback),
      }
    : null;
  const findingLabels: Record<string, string> = {};
  if (isRecord(raw.finding_labels)) {
    for (const [findingId, label] of Object.entries(raw.finding_labels)) {
      const s = str(label);
      if (s) findingLabels[findingId] = s;
    }
  }

  const findingCount = sections.reduce(
    (total, section) => total + ("findings" in section ? section.findings.length : 0),
    0,
  );

  return {
    version: num(raw.version),
    subject: subject && (subject.ticker || subject.name) ? subject : null,
    sections,
    findingCount,
    findingLabels,
    councilConvened: bool(raw.council_convened),
    editor,
    disclaimer: str(raw.disclaimer),
    verdict: readResearchVerdictBlock(raw.verdict),
    valuation: readValuationRangeBlock(raw.valuation),
    selfCritique: readSelfCritiqueBlock(raw.self_critique),
    translatedCitations: readTranslatedCitations(raw.translated_citations),
    investorBrief: readInvestorBriefBlock(raw.investor_brief),
  };
}

export function readV3Research(sourceSummary: unknown): V3Research | null {
  if (!isRecord(sourceSummary)) return null;
  const raw = sourceSummary.v3_research;
  if (!isRecord(raw)) return null;

  const runId = str(raw.research_run_id);
  const error = str(raw.error);
  const degraded = strings(raw.degraded);
  const professionalResearch = readProfessionalResearch(raw);
  if (!runId && !error && degraded.length === 0 && !professionalResearch) return null;

  const loop = isRecord(raw.loop) ? raw.loop : {};

  return {
    runId,
    mode: str(raw.mode),
    stoppedBy: str(loop.stopped_by),
    stoppedByALimit: bool(loop.stopped_by_a_limit),
    isCompleteAnalysis: bool(loop.is_complete_analysis),
    councilMayConvene: bool(loop.council_may_convene),
    rounds: num(loop.rounds),
    tasksRun: num(loop.tasks_run),
    toolCalls: num(loop.tool_calls),
    fabricatedCitationsDiscarded: num(loop.fabricated_citations_discarded),
    blockingOpenQuestions: strings(loop.blocking_open_question_keys),
    elapsedSeconds: num(raw.elapsed_seconds),
    degraded,
    error,
    findings: records(raw.findings)
      .map(readFinding)
      .filter((f): f is V3Finding => f !== null),
    gaps: records(raw.gaps)
      .map(readGap)
      .filter((g): g is V3Gap => g !== null),
    council: readCouncil(raw.council),
    challenges: readChallenges(raw.challenges),
    chair: readChair(raw.chair),
    external: readExternal(raw.external_research),
    consumption: readConsumption(raw.consumption),
    delta: readDelta(raw.delta),
    classification: readClassification(raw.classification),
    routing: Object.entries(
      isRecord(raw.routing) && isRecord(raw.routing.slots) ? raw.routing.slots : {},
    ).map(([slot, raw2]) => {
      const s = isRecord(raw2) ? raw2 : {};
      return {
        slot,
        vendor: str(s.vendor),
        reason: str(s.reason),
      };
    }),
    professionalResearch,
    gapReconciliation: readGapReconciliation(raw.gap_reconciliation),
    financialStatements: readStatementsPayload(
      raw.financial_statements_state,
      raw.canonical_state,
    ),
    webContext: readWebContext(raw.web_context),
    canonicalState: readCanonicalState(raw.canonical_state, raw.state_invariants),
    legacyCouncil: readLegacyCouncil(raw.legacy_council),
  };
}

export function readCanonicalState(
  v: unknown,
  invariants: unknown = null,
): V3CanonicalState | null {
  if (!isRecord(v)) return null;
  const version = num(v.version);
  if (version === null) return null;
  const findings = isRecord(v.findings) ? v.findings : {};
  const gaps = isRecord(v.gaps) ? v.gaps : {};
  const disagreements = isRecord(v.disagreements) ? v.disagreements : {};
  const status = canonicalStatus(v);
  const council = isRecord(v.council) ? v.council : {};
  const chair = isRecord(v.chair) ? v.chair : {};
  const checks = isRecord(invariants) ? invariants : {};
  return {
    version,
    findingTotal: num(findings.total),
    verifiedFindingCount: num(findings.verified),
    primarySourceFindingCount: num(findings.primary_source),
    openGapCount: num(gaps.open),
    unresolvedDisagreementCount: num(disagreements.unresolved),
    councilStatusText: str(council.status_text),
    councilDegraded: bool(council.degraded) ?? false,
    chairReasonText: str(chair.reason_text),
    invariantViolations: num(checks.violations_total) ?? 0,
    webSearchesTotal: status.webSearchesTotal,
    webSearchesPlanned: status.webSearchesPlanned,
    webSearchesSucceeded: status.webSearchesSucceeded,
    webSearchesFailed: status.webSearchesFailed,
    webSearchesOutcomeUnknown: status.webSearchesOutcomeUnknown,
    webSearchesFromCache: status.webSearchesFromCache,
    webStageSearches: status.webStageSearches,
    investigatorSearches: status.investigatorSearches,
    unresolvedChallengeCount: isRecord(v.challenges) ? num(v.challenges.unresolved) : null,
    unresolvedChallenges: readUnresolvedChallenges(v.challenges),
    documentsRead: status.documentsRead,
    gapsListed: status.gapsListed,
    gapQueue: readGapQueue(v.gap_resolution),
  };
}

function readGapQueue(v: unknown): V3GapQueueCounts | null {
  if (!isRecord(v) || !isRecord(v.counts)) return null;
  const c = v.counts;
  return {
    created: num(c.gaps_created),
    mappedExisting: num(c.gaps_mapped_existing),
    reread: num(c.gaps_reread),
    found: num(c.gaps_found),
    locatedUnverified: num(c.gaps_located_unverified),
    failed: num(c.gaps_failed),
    notRun: num(c.gaps_not_run),
    rereadQueries: num(c.reread_queries),
  };
}

function readGapResolution(v: unknown): GapResolutionView | null {
  if (!isRecord(v)) return null;
  const result = str(v.result);
  if (!result) return null;
  return {
    result,
    route: str(v.route),
    words: str(v.words),
    maySayNotFound: bool(v.may_say_not_found) ?? false,
    foundIn: strings(v.found_in),
  };
}

function readLegacyCouncil(v: unknown): V3LegacyCouncil | null {
  if (!isRecord(v) || !bool(v.legacy)) return null;
  return { label: str(v.label), statusText: str(v.status_text) };
}

const STATEMENT_STATE_KINDS: readonly StatementStateKind[] = [
  "facts_extracted",
  "report_acquired_facts_not_extracted",
  "not_acquired",
  "not_reported_by_issuer",
];

function readStatementState(v: unknown): StatementState | null {
  if (!isRecord(v)) return null;
  const state = str(v.state);
  const label = str(v.label);
  if (!state || !label) return null;
  if (!(STATEMENT_STATE_KINDS as readonly string[]).includes(state)) return null;
  return {
    state: state as StatementStateKind,
    period: str(v.period),
    label,
    reason: str(v.reason),
  };
}

function readStatementsPayload(
  v: unknown,
  canonical: unknown = null,
): V3FinancialStatements | null {
  if (!isRecord(v) || Object.keys(v).length === 0) return null;
  const periods = isRecord(v.reporting_periods) ? v.reporting_periods : {};
  return {
    annual: readStatementState(v.annual),
    currentPeriod: readStatementState(v.current_period),
    reportingPeriods: {
      latestAnnual: str(periods.latest_annual),
      latestInterim: str(periods.latest_interim),
      latestQuarter: str(periods.latest_quarter),
      latestCurrent: str(periods.latest_current_period),
    },
    slots: isRecord(v.slots) ? v.slots : {},
    derived: records(v.derived)
      .map((d): DerivedMetric | null => {
        const key = str(d.definition_key);
        if (!key) return null;
        return {
          key,
          label: str(d.label) ?? key,
          basis: str(d.basis),
          computed: d.status === "computed",
          value: num(d.value),
          periodKey: str(d.period_key),
          refusalDetail: str(d.detail),
          interpretation: str(d.interpretation),
          liquidityNote: isRecord(d.liquidity) ? str(d.liquidity.note) : null,
        };
      })
      .filter((d): d is DerivedMetric => d !== null),
    conflictCount: records(v.conflicts).length,
    revenueStatus:
      isRecord(v.revenue_status) &&
      v.revenue_status.state === "pre_revenue" &&
      str(v.revenue_status.label)
        ? {
            label: str(v.revenue_status.label) as string,
            note: str(v.revenue_status.note),
          }
        : null,
    canonicalLatestInterim: canonicalStatus(canonical).latestInterim,
  };
}

/** ADR-095 — the company web stage's searches (with its follow-up rounds), from the one
 *  search-status block; null on reports written before it. */
export function canonicalWebStageSearches(canonical: unknown): {
  planned: number;
  executed: number;
  succeeded: number;
  failed: number;
} | null {
  if (!isRecord(canonical) || !isRecord(canonical.searches)) return null;
  const stage = canonical.searches.web_stage_total;
  if (!isRecord(stage)) return null;
  const planned = num(stage.planned);
  const executed = num(stage.executed);
  const succeeded = num(stage.succeeded);
  const failed = num(stage.failed);
  if (planned === null || executed === null || succeeded === null || failed === null) {
    return null;
  }
  return { planned, executed, succeeded, failed };
}

/** ADR-091 — the canonical status lines (`canonical_state.status`), each null when the
    report predates them. */
export function canonicalStatus(canonical: unknown): {
  latestInterim: string | null;
  webSearchesTotal: number | null;
  webSearchesPlanned: number | null;
  webSearchesSucceeded: number | null;
  webSearchesFailed: number | null;
  webSearchesOutcomeUnknown: number | null;
  webSearchesFromCache: number | null;
  webStageSearches: number | null;
  investigatorSearches: number | null;
  documentsRead: number | null;
  gapsListed: number | null;
} {
  const status = isRecord(canonical) && isRecord(canonical.status) ? canonical.status : {};
  const interim = isRecord(status.latest_interim) ? status.latest_interim : {};
  const searches = isRecord(status.web_searches) ? status.web_searches : {};
  const gaps = isRecord(status.gaps) ? status.gaps : {};
  return {
    latestInterim: str(interim.label),
    webSearchesTotal: num(searches.total),
    webSearchesPlanned: num(searches.planned),
    webSearchesSucceeded: num(searches.succeeded),
    webSearchesFailed: num(searches.failed),
    webSearchesOutcomeUnknown: num(searches.outcome_unknown),
    webSearchesFromCache: num(searches.from_cache),
    webStageSearches: num(searches.web_stage),
    investigatorSearches: num(searches.investigators),
    documentsRead: num(status.documents_read),
    gapsListed: num(gaps.listed),
  };
}

/**
 * The issuer statements block alone, straight off `source_summary_json`. The library
 * reads it for every row; building the whole V3 view there would be wasted work.
 */
export function readFinancialStatements(
  sourceSummary: unknown,
): V3FinancialStatements | null {
  if (!isRecord(sourceSummary) || !isRecord(sourceSummary.v3_research)) return null;
  return readStatementsPayload(
    sourceSummary.v3_research.financial_statements_state,
    sourceSummary.v3_research.canonical_state,
  );
}

function readV2Labels(v: unknown, keyField: "field" | "key"): V2ItemLabel[] {
  return records(v)
    .map((r) => {
      const key = str(r[keyField]);
      const status = str(r.status);
      return key && status
        ? {
            key,
            status,
            findingIds: strings(r.finding_ids),
            agent: str(r.agent),
            index: num(r.index),
          }
        : null;
    })
    .filter((x): x is V2ItemLabel => x !== null);
}

function readGapReconciliation(v: unknown): V3GapReconciliation | null {
  if (!isRecord(v) || Object.keys(v).length === 0) return null;
  const v2 = isRecord(v.v2) ? v.v2 : {};
  return {
    counts: counts(v.counts),
    v2MissingInformation: readV2Labels(v2.missing_information, "field"),
    v2CouncilConcerns: readV2Labels(v2.council_concerns, "key"),
  };
}

/**
 * The hint under the findings count. "0 verified" was on every report, because nothing
 * in the pipeline verifies a finding yet — so it said "none of this is checked" about
 * findings that all cite evidence. What IS known is how many cite the issuer's own
 * documents; a verified count is shown only once something actually verifies.
 */
export function findingsHint(
  council: V3Council | null,
  canonical: V3CanonicalState | null = null,
): string | undefined {
  if (!council && !canonical) return undefined;
  // ADR-082: the canonical (ledger) counts win; a refused council's own block once
  // said "0 from issuer documents" over 17 that did.
  const primary =
    canonical?.primarySourceFindingCount ?? council?.primarySourceFindingCount ?? null;
  const verified = canonical?.verifiedFindingCount ?? council?.verifiedFindingCount ?? null;
  const parts: string[] = [];
  if (primary !== null) {
    parts.push(`${primary} from issuer documents`);
  }
  if (verified !== null && verified > 0) {
    parts.push(`${verified} verified`);
  }
  return parts.length > 0 ? parts.join(" · ") : undefined;
}

/** ADR-082 — the number of findings a status line states: the ledger's. */
export function findingTotal(v3: V3Research): number {
  return (
    v3.canonicalState?.findingTotal ?? v3.council?.findingCount ?? v3.findings.length
  );
}
