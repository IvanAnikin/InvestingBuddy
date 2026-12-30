// TypeScript types matching backend Pydantic schemas.
// Source of truth: apps/api/app/schemas/

export interface Company {
  id: string;
  ticker: string;
  exchange: string;
  name: string;
  country: string | null;
  region: string | null;
  sector: string | null;
  industry: string | null;
  market_cap: number | null;
  currency: string | null;
  website: string | null;
  description: string | null;
  status: string;
  created_at: string;
  updated_at: string;
}

export interface CompanyCreate {
  ticker: string;
  exchange: string;
  name: string;
  country?: string;
  region?: string;
  sector?: string;
  industry?: string;
  market_cap?: number;
  currency?: string;
  website?: string;
  description?: string;
}

export interface CompanyList {
  items: Company[];
  total: number;
}

export interface Report {
  id: string;
  title: string;
  slug: string;
  report_type: string;
  period_start: string | null;
  period_end: string | null;
  status: string;
  summary: string | null;
  content_markdown: string | null;
  content_html: string | null;
  created_by_agent_run_id: string | null;
  published_at: string | null;
  created_at: string;
  updated_at: string;
  // Phase 11 review workflow fields
  review_status: string;
  reviewed_at: string | null;
  reviewer_note: string | null;
  review_decision_reason: string | null;
  human_review_required: boolean;
  approved_by: string | null;
  rejected_by: string | null;
  // Phase 16 final report metadata fields
  final_report_version: string | null;
  safety_validation_json: Record<string, unknown> | null;
  schema_validation_json: Record<string, unknown> | null;
  source_summary_json: Record<string, unknown> | null;
  scorecard_id: string | null;
  // Phase 32A hotfix (migration 012) — the company this report is about. The
  // API has always returned it; the type omitted it, which is why the UI could
  // only ever reason about a report in isolation and never about which of a
  // company's reports is the CURRENT one.
  company_id: string | null;
}

export interface ReportList {
  items: Report[];
  total: number;
}

// Phase 28A — single-company LLM analysis council metadata. Persisted inside
// Report.source_summary_json.llm_council (no schema migration). All fields are
// honest: llm_used is never fabricated. Raw prompts / completions / evidence
// excerpts are never sent to the client — only bounded, safety-scanned output.
export interface LlmCouncilKeyPoint {
  claim: string;
  citation_ids: string[];
  confidence?: string;
  data_quality?: string;
}

export interface LlmCouncilRiskGap {
  item: string;
  citation_ids: string[];
  severity?: string;
}

/**
 * What the cited evidence MEANS for the business — the council's actual
 * analysis, as opposed to the facts it rests on.
 *
 * Absent on reports generated before the field existed, which readers treat as
 * "no interpretation recorded" rather than as an error.
 */
export interface LlmCouncilImplication {
  statement: string;
  mechanism?: string;
  /** supportive | pressuring | mixed | neutral. */
  direction?: string;
  citation_ids?: string[];
  confidence?: string;
}

/** The chair's investment-facing synthesis. committee_chair only. */
export interface LlmCommitteeSynthesis {
  /** constructive | mixed | cautious | insufficient_evidence. */
  fundamental_setup?: string;
  strongest_positive_evidence?: string[];
  strongest_negative_evidence?: string[];
  resilience_factors?: string[];
  fragility_factors?: string[];
  key_debate?: string;
  what_would_strengthen?: string[];
  what_would_weaken?: string[];
  what_to_watch?: string[];
}

export interface LlmCouncilAgent {
  agent_name: string;
  status: string;
  summary: string;
  key_points: LlmCouncilKeyPoint[];
  implications?: LlmCouncilImplication[];
  risks_or_gaps: LlmCouncilRiskGap[];
  unsupported_claims: string[];
  safety_notes: string[];
  committee_label?: string | null;
  synthesis?: LlmCommitteeSynthesis | null;
}

// Phase 29B.2 — compact, secret-free summary of any bounded primary-document
// (annual report) evidence the connector layer extracted. Carries counts /
// domain / tier / warnings only — never raw document text.
export interface PrimaryDocumentSummary {
  title: string;
  domain?: string | null;
  tier?: string | null;
  excerpt_count: number;
  fact_count: number;
  requires_translation?: boolean;
  warnings?: string[];
}

// Phase 32A Slice 5B.3 — admin-only, bounded provenance view of what the
// primary-document/OCR ingestion pipeline (Slice 5/5A/5B.1/5B.2) actually
// did for one report's generating run. Mirrors
// apps/api/app/schemas/primary_document.py. Never a raw document body, raw
// OCR output, or provider exception — every field already went through the
// existing bounded/sanitized persistence layer. Diagnostic/provenance only —
// never a recommendation.
export interface PrimaryDocumentFact {
  id: string;
  label: string;
  value_numeric: number | null;
  value_text: string | null;
  unit: string | null;
  currency: string | null;
  // Scale ("million"/"billion"/"thousand"). Required by backend money
  // validation; a table-derived fact's own value_text is the bare cell
  // ("32,549"), so the scale is the only thing separating DKK 32,549 from
  // DKK 32,549 million.
  scale: string | null;
  period: string | null;
  // Persisted entity/segment scope (migration 018). `group` | `segment` |
  // null. A null scope means the document stated none — it does NOT mean
  // "this is the Group figure", and the UI must not imply that it does.
  scope_type: string | null;
  scope_name: string | null;
  page_number: number | null;
  table_location: string | null;
  extraction_method: string;
  confidence: number;
  validation_status: string;
  needs_human_review: boolean;
}

export interface PrimaryDocumentExcerpt {
  text: string;
  page_number?: number | null;
  section?: string | null;
  heading?: string | null;
  table_location?: string | null;
  extraction_method?: string | null;
  confidence?: number | null;
}

export interface PrimaryDocument {
  attempt_id: string;
  canonical_url: string;
  title: string | null;
  source_type: string;
  source_tier: string;
  doc_kind: string | null;
  discovery_strategy: string | null;
  attempted_at: string;
  // Closed ingestion_status vocabulary (see
  // apps/api/app/services/sources/ingestion_status.py ALL_ATTEMPT_STATUSES).
  status: string;
  failure_code: string | null;
  mime_type: string | null;
  extraction_method: string | null;
  page_count: number | null;
  fetch_ms: number | null;
  extraction_ms: number | null;
  total_ms: number | null;
  pinned: boolean | null;
  content_hash: string | null;
  reused: boolean;
  excerpts: PrimaryDocumentExcerpt[];
  facts: PrimaryDocumentFact[];
  // Manual-QA: the count NAMES its population. The research memo shows a
  // per-document count too, and for the same document the two can read 4 and
  // 24 — both correct, one counting cited-evidence items and one persisted
  // rows. Neither may be rendered as an unqualified "fact count".
  persisted_validated_fact_count: number;
  fact_count_scope: string;
  fact_count_label: string;
}

// Named distinctly from `PrimaryDocumentSummary` above (Phase 29B.2's
// per-document council-metadata summary) to avoid a symbol collision — this
// is the run-level ingestion COUNTS summary from the new provenance endpoint.
export interface PrimaryDocumentIngestionSummary {
  discovered_count: number;
  attempted_count: number;
  extracted_count: number;
  metadata_only_count: number;
  failed_count: number;
  native_count: number;
  ocr_count: number;
  validated_fact_count: number;
  fact_count_scope: string;
  fact_count_label: string;
  fact_count_scope_definitions: Record<string, string>;
  reused_count: number;
  evidence_reference_count: number;
}

export interface ReportPrimaryDocumentsResponse {
  report_id: string;
  company_id: string | null;
  agent_run_id: string | null;
  summary: PrimaryDocumentIngestionSummary;
  documents: PrimaryDocument[];
}

export interface LlmCouncilMetadata {
  llm_used: boolean;
  council_version?: string | null;
  provider?: string | null;
  model?: string | null;
  evidence_pack_version?: string | null;
  evidence_item_count?: number;
  agents_completed?: number;
  agents_failed?: number;
  agents_skipped?: number;
  committee_label?: string | null;
  // Phase 32A TPM slice (ADR-020) — WHO produced the committee synthesis:
  // "llm_chair" = evidence-based judgement (possibly after bounded retries);
  // "deterministic_fallback" = the chair never completed and the label is a
  // failure default, NOT a judgement. chair_error_type carries the provider
  // error class name (e.g. "LLMRateLimitError") on failure.
  committee_label_basis?: string | null;
  chair_attempts?: number;
  chair_error_type?: string | null;
  chair_fallback_used?: boolean;
  token_usage?: Record<string, unknown> | null;
  agents?: LlmCouncilAgent[];
  primary_documents?: PrimaryDocumentSummary[];
}

// Phase 28A.1 — compact metadata about the report a discovery candidate is
// linked to. `report_kind` distinguishes a modern final-report-generator draft
// ("final") from a legacy deterministic "Phase 9" Analysis Council draft
// ("legacy"). Internal research metadata only — never a recommendation.
export interface ReportLinkSummary {
  report_id: string;
  report_kind: "final" | "legacy";
  title?: string | null;
  llm_used: boolean;
  llm_provider?: string | null;
  llm_model?: string | null;
  council_version?: string | null;
  agents_completed?: number | null;
  agents_failed?: number | null;
  evidence_item_count?: number | null;
  schema_valid?: boolean | null;
  safety_valid?: boolean | null;
  final_report_version?: string | null;
  generated_at?: string | null;
}

// Phase 11: Review action request/response
export interface ReviewActionRequest {
  note?: string;
  actor_label?: string;
  acknowledge_warnings?: boolean;
}

export interface ReviewActionResponse {
  report_id: string;
  action: string;
  from_status: string | null;
  to_status: string;
  note: string | null;
  actor_label: string | null;
  message: string;
}

// Phase 11: Review event (immutable audit log entry)
export interface ReviewEvent {
  id: string;
  report_id: string;
  action: string;
  from_status: string | null;
  to_status: string;
  note: string | null;
  actor_label: string | null;
  created_at: string;
}

export interface ReviewEventList {
  items: ReviewEvent[];
  total: number;
}

export interface FinalReportResponse {
  report_id: string;
  status: string;
  review_status: string;
  schema_valid: boolean;
  safety_valid: boolean;
  human_review_required: boolean;
  // Phase 26 — structural completeness is not research completeness.
  research_complete: boolean;
  publication_ready: boolean;
  internal_status: string | null;
  sections_generated: string[];
  missing_sections: string[];
  safety_validation: Record<string, unknown> | null;
  schema_validation_errors: string[];
  schema_validation_warnings: string[];
  validation_warnings: string[];
  scorecard_id: string | null;
  source_count: number;
  citation_count: number;
  human_review_checklist: Array<Record<string, unknown>>;
  disclaimer: string;
}

export interface FinalReportValidateResponse {
  report_id: string;
  schema_valid: boolean;
  safety_valid: boolean;
  human_review_required: boolean;
  // Phase 26 — orthogonal validation dimensions.
  research_complete: boolean;
  publication_ready: boolean;
  safety_validation: Record<string, unknown> | null;
  schema_validation_errors: string[];
  schema_validation_warnings: string[];
  validation_warnings: string[];
  sections_present: string[];
  missing_sections: string[];
  disclaimer: string;
}

export interface FinalReportRegenerateSectionResponse {
  report_id: string;
  section_name: string;
  regenerated: boolean;
  safety_valid: boolean;
  warnings: string[];
  disclaimer: string;
}

export interface WorkflowRunRequest {
  company_id?: string;
  ticker?: string;
  exchange?: string;
  provider_name?: string;
  require_schema_valid?: boolean;
  use_llm?: boolean;
  llm_provider?: string;
}

export interface QualityGateStatus {
  source_quality_ok: boolean;
  citation_status_ok: boolean;
  schema_valid: boolean;
  valuation_ready: boolean;
  research_complete: boolean;
}

export interface BullCaseSummary {
  confidence_level: string;
  positive_thesis_points_count: number;
  potential_tailwinds_count: number;
  missing_evidence_count: number;
  warnings_count: number;
}

export interface BearCaseSummary {
  confidence_level: string;
  negative_thesis_points_count: number;
  key_unknowns_count: number;
  warnings_count: number;
}

export interface RiskSummary {
  risk_summary: string;
  business_risks_count: number;
  financial_risks_count: number;
  market_risks_count: number;
  data_quality_risks_count: number;
  source_quality_risks_count: number;
  warnings_count: number;
}

export interface ValuationGuardSummary {
  valuation_readiness: string;
  blockers_count: number;
  available_inputs_count: number;
  missing_inputs_count: number;
  warnings_count: number;
}

export interface CommitteeChairSummary {
  committee_summary: string;
  bull_bear_balance: string;
  provisional_internal_status: string;
  human_review_required: boolean;
  open_questions_count: number;
  research_next_steps_count: number;
  warnings_count: number;
}

export interface WorkflowRunResponse {
  agent_run_id: string;
  draft_report_id: string | null;
  status: string;
  summary: string;
  workflow_name: string;
  company_name: string | null;
  ticker: string | null;
  provider_name: string | null;
  is_mock: boolean | null;
  schema_valid: boolean | null;
  validation_errors: string[];
  validation_warnings: string[];
  missing_fields: string[];
  llm_provider: string | null;
  llm_used: boolean | null;
  financial_data_summary: Record<string, unknown> | null;
  source_quality_summary: Record<string, unknown> | null;
  research_completeness_summary: Record<string, unknown> | null;
  citation_validation_summary: Record<string, unknown> | null;
  research_team_warnings: string[];
  bull_case_summary: BullCaseSummary | null;
  bear_case_summary: BearCaseSummary | null;
  risk_summary: RiskSummary | null;
  valuation_guard_summary: ValuationGuardSummary | null;
  committee_chair_summary: CommitteeChairSummary | null;
  analysis_council_warnings: string[];
  quality_gate_status: QualityGateStatus | null;
  provisional_internal_status: string | null;
  human_review_required: boolean | null;
}

export interface HealthResponse {
  status: string;
  environment: string;
  version: string;
}

export interface ApiError {
  detail: string;
}

// ---------------------------------------------------------------------------
// Phase 22: Backtesting types
// ---------------------------------------------------------------------------

export interface BacktestRunCreate {
  name: string;
  description?: string;
  horizon_days?: number;
  benchmark_symbol?: string;
  provider_name?: string;
  parameters?: Record<string, unknown>;
}

export interface BacktestRunResponse {
  id: string;
  name: string;
  description: string | null;
  status: string;
  horizon_days: number | null;
  benchmark_symbol: string | null;
  provider_name: string;
  parameters_json: Record<string, unknown> | null;
  summary_json: Record<string, unknown> | null;
  created_at: string;
  started_at: string | null;
  completed_at: string | null;
  error_message: string | null;
  disclaimer: string;
}

export interface BacktestRunListResponse {
  runs: BacktestRunResponse[];
  total: number;
  disclaimer: string;
}

export interface BacktestResultResponse {
  id: string;
  backtest_run_id: string;
  report_id: string | null;
  company_id: string | null;
  scorecard_id: string | null;
  ticker: string | null;
  exchange: string | null;
  evaluation_start_date: string | null;
  evaluation_end_date: string | null;
  horizon_days: number | null;
  benchmark_symbol: string | null;
  outcome_json: Record<string, unknown> | null;
  judge_evaluation_json: Record<string, unknown> | null;
  warnings_json: string[] | null;
  missing_data_json: string[] | null;
  status: string;
  created_at: string;
  disclaimer: string;
}

export interface BacktestResultListResponse {
  results: BacktestResultResponse[];
  total: number;
  disclaimer: string;
}

export interface BacktestRunSummary {
  backtest_run_id: string;
  name: string;
  status: string;
  total_results: number;
  completed_results: number;
  failed_results: number;
  avg_judge_score: number | null;
  status_breakdown: Record<string, number>;
  warnings: string[];
  disclaimer: string;
}

// ---------------------------------------------------------------------------
// Phase 25: Market Candidate Discovery types (internal only — no recommendations)
// ---------------------------------------------------------------------------

export interface DiscoveryRunCreate {
  provider_name?: string;
  universe_source: "curated_seed" | "manual_tickers";
  tickers?: string[];
  exchange?: string;
  lookback_days?: number;
  created_by?: string;
  notes?: string;
}

// Phase 27 — structured thesis parse returned on a thesis run.
export interface ParsedThesis {
  normalized_text: string;
  themes: string[];
  sectors: string[];
  industries: string[];
  regions: string[];
  countries: string[];
  keywords: string[];
  exclusion_keywords: string[];
  size_hints: string[];
  source_intent_hints: string[];
  catalyst_hints: string[];
  risk_hints: string[];
  unmatched_terms: string[];
  warnings: string[];
  confidence: number;
  needs_narrowing: boolean;
  // Phase 27.1C — canonical single-value detections for selector auto-fill.
  region?: string | null;
  country?: string | null;
  sector?: string | null;
  industry?: string | null;
  theme?: string | null;
  extraction_source?: string;
  // V3.19.2 — stored beside the legacy parse on every thesis run.
  discovery_intent?: DiscoveryIntent | null;
}

// Phase 27.1C — prompt-derived autofill preview (no run created).
export interface ParseThesisResponse {
  themes: string[];
  region: string | null;
  country: string | null;
  sector: string | null;
  industry: string | null;
  theme: string | null;
  confidence: number;
  extraction_source: string;
  needs_narrowing: boolean;
  warnings: string[];
  // V3.19.2 — the structured Discovery Intent; V3.19.6 — whether open discovery runs.
  discovery_intent?: DiscoveryIntent | null;
  dynamic_discovery_enabled?: boolean;
  /** Sources beyond the registries a run would use: `web_search:<provider>`, `model_recall`. */
  open_discovery_sources?: string[];
  /**
   * V3.21.1 — the free-form segment (no fixed theme matched): sanitised terms, the hard
   * industry filter. The preview never calls the model, so synonyms are empty here.
   */
  segment_terms?: string[];
  segment_synonyms?: string[];
  disclaimer?: string;
}

// Phase 27.1C — controlled selector options loaded from the backend.
export interface FilterOption {
  value: string;
  label: string;
}
export interface CountryFilterOption extends FilterOption {
  region?: string | null;
}
export interface IndustryFilterOption extends FilterOption {
  sector?: string | null;
}
export interface SupportedFiltersResponse {
  regions: FilterOption[];
  countries: CountryFilterOption[];
  sectors: FilterOption[];
  industries: IndustryFilterOption[];
  disclaimer?: string;
}

// Phase 27 — one generated universe candidate (pre-scan).
export interface UniverseItem {
  ticker: string;
  company_name: string | null;
  exchange: string;
  country: string | null;
  region: string | null;
  sector: string | null;
  industry: string | null;
  theme: string | null;
  matched_keywords: string[];
  relevance_reason: string;
  universe_source: string;
  source_tier: string;
  relevance_score_pre_scan: number;
  metadata_not_sourced: boolean;
  warnings: string[];
  /** V3.19.4 — the candidate record of a dynamic-discovery item (absent on curated runs). */
  v319?: DiscoveryCandidateRecord | null;
}

export interface GeneratedUniverse {
  items: UniverseItem[];
  excluded: { ticker: string; company_name: string | null; reason: string }[];
  source_summary: Record<string, unknown>;
  warnings: string[];
  needs_narrowing: boolean;
  requested_max: number;
  // V3.19.4 — the dynamic discovery stage (absent on curated-only runs).
  dynamic?: DiscoveryDynamicStage | null;
}

// ─── V3.19 — Discovery Intent, constraint verification, freshness ───────────
// A user's words are a FILTER HYPOTHESIS. They become a company attribute only
// in `verified_attributes`, from evidence. These types mirror
// apps/api/app/services/discovery/{intent,constraints,pipeline,freshness}.py.

export type ConstraintHardness = "hard" | "soft";

export interface DiscoveryIntentConstraint {
  key: "listing" | "geography" | "industry" | "size" | "growth" | "profitability" | string;
  requested: string[];
  excluded?: string[];
  hardness: ConstraintHardness;
  hardness_basis: string;
  phrase: string;
  verification_required: boolean;
  /** V3.20 — the numeric size mandate, USD (size constraint only). */
  max_usd?: number | null;
  min_usd?: number | null;
  /** V3.21.1 — the size WORDS the thesis used, shown when a ceiling decides the bands. */
  words?: string[];
}

export interface DiscoveryIntent {
  schema: "discovery_intent/1";
  text: string;
  themes: string[];
  sectors: string[];
  industries: string[];
  regions: string[];
  countries: string[];
  materials: string[];
  materials_role?: "product" | "input" | null;
  end_markets: string[];
  catalysts: string[];
  horizon_years: [number, number] | null;
  constraints: DiscoveryIntentConstraint[];
  exclusions: string[];
  unmatched_terms: string[];
  warnings: string[];
  needs_narrowing: boolean;
  /** V3.21.1 — the free-form segment terms and their (model-proposed, sanitised) synonyms. */
  segment_terms?: string[];
  segment_synonyms?: string[];
}

export type ConstraintStatus = "pass" | "fail" | "unknown" | "not_requested";

export interface ConstraintSource {
  url?: string | null;
  tier?: string | null;
  as_of?: string | null;
  period?: string | null;
  registry?: string | null;
}

export interface ConstraintResult {
  key: string;
  requested: string[];
  hardness: ConstraintHardness;
  status: ConstraintStatus;
  value: Record<string, unknown> | null;
  basis: string;
  sources: ConstraintSource[];
  borderline: boolean;
}

export type EligibilityStatus =
  | "eligible"
  | "included_with_mismatch"
  | "eligible_unverified"
  | "excluded";

export interface CandidateEligibility {
  status: EligibilityStatus;
  reasons: string[];
  hard_passes: number;
  soft_passes: number;
  unknown_hard: string[];
  failed_soft: string[];
}

export interface VerifiedAttributes {
  size_bucket?: string;
  market_cap_usd?: number;
  market_cap?: { amount?: number; currency?: string; as_of?: string; as_of_basis?: string };
  size_borderline?: boolean;
  /** `exchange_directory` | `admitted_shares_x_price` | `public_float_floor` | … */
  market_cap_method?: string | null;
  growth_status?: "established" | "declining" | "mixed" | "not_established";
  growth_basis?: string;
  geography?: Record<string, unknown>;
  industry_exposure?: { matched?: string[]; exposure?: string; statement?: string };
}

// Open-web W6b — A1–A4 admission of a candidate (apps/api discovery/admission.py).
// `labelled`: a curated / held / model-recall lead, not gated by A1 and shown with its
// true source. `also_surfaced`: eligible_unverified(theme) — identity verified, no fetched
// passage ties it to the theme; shown separately, never filling the shortlist.
export type DiscoveryAdmissionState =
  | "admitted"
  | "also_surfaced"
  | "rejected"
  | "labelled"
  | (string & {});

export interface DiscoveryAdmission {
  version?: string;
  state: DiscoveryAdmissionState;
  rules?: Record<string, { passed?: boolean; code?: string; applies?: boolean; reason?: string | null }>;
  codes?: string[];
  evidence_ids?: string[];
  detail?: string | null;
  source_label?: string | null;
  eligibility?: string;
  /** `web_search_results` ids that surfaced a corroborated recall lead. */
  surfaced_by?: string[];
  /**
   * What the lead's theme passages establish, kept apart from whether anything INDEPENDENT
   * of the company supports them. `verified_issuer`: the company's own page on a domain the
   * platform independently established as its own; never independent corroboration.
   */
  theme_evidence?: {
    status?: "verified_issuer" | "independent" | "multiple" | "insufficient" | (string & {});
    corroboration?:
      | "issuer_only"
      | "independently_corroborated"
      | "unavailable"
      | (string & {});
    issuer_passages?: number;
    independent_passages?: number;
    independent_domains?: string[];
  } | null;
  corroboration?: string | null;
}

// One fetched passage that names a company (apps/api candidate_extract / discovery_stage
// `_mention_entry`). `passage` is THIRD-PARTY text: shown only as a text node, clipped.
export interface DiscoveryWebMention {
  evidence_id?: string | null;
  passage_ref?: string | null;
  kind?: string | null;
  method?: string | null;
  source_class?: string | null;
  url?: string | null;
  domain?: string | null;
  hosts?: string[];
  /** Which of theme_relevance | catalysts | principal_downside this passage speaks to. */
  dimensions?: string[];
  theme_terms?: string[];
  catalyst_terms?: string[];
  risk_terms?: string[];
  passage?: string | null;
  injection_suspect?: boolean;
  /** The company's OWN words (a page on a domain the platform verified as the company's). */
  issuer_origin?: boolean;
  query_id?: string | null;
  /** Not written by the producer today; read when present. */
  published_at?: string | null;
}

export interface DiscoveryWebSighting {
  query_id?: string | null;
  result_id?: string | null;
  fetch_attempt_id?: string | null;
  provider?: string | null;
  family?: string;
  query_key?: string | null;
  query_origin?: string | null;
  template_version?: string | null;
  rank?: number | null;
  url?: string;
  domain?: string;
  source_class?: string | null;
  document_version_id?: string | null;
  published_at?: string | null;
}

export interface DiscoveryWebBlock {
  schema?: string;
  discovery_mode?: string | null;
  admission?: DiscoveryAdmission | null;
  novel?: boolean;
  families?: string[];
  query_ids?: string[];
  domains?: string[];
  sightings?: DiscoveryWebSighting[];
  mentions?: DiscoveryWebMention[];
  // A curated / held / recalled company that a search ALSO surfaced.
  corroborated_by_search?: {
    sightings?: DiscoveryWebSighting[];
    mentions?: DiscoveryWebMention[];
  } | null;
}

export interface DiscoveryWebSummary {
  version?: number;
  /** ok | web_search_degraded | web_search_unavailable | web_stage_failed | web_plan_empty */
  state: string;
  /** The banner text for a run whose live search did not fully run. */
  label?: string | null;
  depth?: string;
  provider?: string | null;
  results?: { seen?: number; selected?: number };
  queries?: {
    planned: number;
    executed: number;
    failed?: number;
    followups?: number;
    locales?: string[];
    by_family?: Record<string, number>;
  };
  admission?: {
    by_state?: Record<string, number>;
    rejected_codes?: Record<string, number>;
    novel_candidates?: number;
  };
}

/** ADR-061 — the legal entity, kept apart from any one listed security of it. */
export interface DiscoveryIssuer {
  legal_name: string | null;
  domicile_country: string | null;
  domicile_basis?: string | null;
  // Where the regulator's record says the business is run (NIO: Cayman-incorporated, China).
  hq_country?: string | null;
  linked_by?: string | null;
}

/** One listed security of an issuer, verified on its OWN venue. */
export interface DiscoverySecurity {
  ticker: string;
  exchange: string | null;
  isin?: string | null;
  listing_country?: string | null;
  status: "verified" | "not_verified";
  role?: "primary" | "secondary" | "unlinked";
  security_form?: "ordinary" | "foreign_listing" | "unknown";
  surfaced?: boolean;
  reason?: string | null;
}

export interface DiscoveryCandidateRecord {
  schema: "discovery_candidate/1";
  identity: {
    identity_status: "verified" | "platform_registry" | "rejected";
    ticker: string | null;
    exchange: string | null;
    name: string | null;
    listing_country?: string | null;
    listing_source?: { url?: string | null; tier?: string | null; basis?: string } | null;
    // ADR-061 — the issuer behind the listing, and every listed security of it the run saw
    // or found. Absent for a single listing with no issuer evidence.
    issuer?: DiscoveryIssuer | null;
    securities?: DiscoverySecurity[];
  };
  provenance: {
    discovery_source: "external_search" | "curated_registry" | "platform_registry" | string;
    // W6b — how the lead was produced: `search` (a real search + a fetched page) or
    // `model_recall` (a model's suggestion, verified on the exchange's list); absent for a
    // curated or held company.
    discovery_mode?: "search" | "model_recall" | null;
    discovery_query?: string | null;
    source_url?: string | null;
    why?: string | null;
    verified_identity_source?: string | null;
  };
  constraint_results: ConstraintResult[];
  verified_attributes: VerifiedAttributes;
  unknown_constraints: string[];
  failed_constraints: string[];
  eligibility: CandidateEligibility;
  screening: { status: string; business_description?: string | null };
  v3_web?: DiscoveryWebBlock | null;
}

export interface DiscoveryRejectedLead {
  name?: string | null;
  ticker?: string | null;
  exchange?: string | null;
  exchange_raw?: string | null;
  source?: string | null;
  rejection_reason?: string | null;
  detail?: string | null;
  discovery_mode?: string | null;
  /** `web_search` | `model_recall` | `curated_registry` | `platform_registry` */
  origin?: string | null;
  admission?: DiscoveryAdmission | null;
}

export interface DiscoveryLeadSources {
  web_search?: {
    state: string;
    provider?: string | null;
    queries_executed?: number;
    results_seen?: number;
    companies_named?: number;
  };
  model_recall?: { state: "ran" | "unavailable"; companies_named?: number };
  registry?: { companies_named?: number };
  screening_investigation?: { state: "ran" | "not_needed" | "unavailable"; investigated?: number };
}

export interface DiscoveryDynamicStage {
  schema?: string;
  status: "running" | "completed" | "failed";
  external_discovery?: "available" | "unavailable";
  funnel?: Record<string, number>;
  excluded?: DiscoveryCandidateRecord[];
  rejected_leads?: DiscoveryRejectedLead[];
  /** What each lead source did on this run (web-search runs since the provenance corrective). */
  lead_sources?: DiscoveryLeadSources | null;
  warnings?: string[];
  error?: string;
  // W6b — present only for a run that used live web search.
  web?: DiscoveryWebSummary | null;
  also_surfaced?: DiscoveryCandidateRecord[];
  /** V3.20 — under a numeric size mandate, names whose size could not be verified. */
  size_unverified?: DiscoveryCandidateRecord[];
  /** V3.20 — present only when the novelty gate or the diversity quota acted. */
  anti_convergence?: {
    novelty_held?: DiscoveryHeldRecord[];
  } | null;
}

/** A name held back because it was researched recently and nothing changed since. */
export type DiscoveryHeldRecord = DiscoveryCandidateRecord & {
  novelty?: {
    state?: string;
    last_researched_at?: string | null;
    rule?: string | null;
    /** The company's current report (ADR-121; absent on older runs). */
    report_id?: string | null;
  } | null;
};

export interface ResearchFreshness {
  status: "legacy" | "v3_current" | "v3_stale";
  research_engine_version: string;
  research_depth: string;
  report_id: string | null;
  researched_at: string | null;
  evidence_as_of: string | null;
  age_days: number | null;
  reason: string;
}

// Phase 27.1B — a research theme the thesis parser can match, offered in the
// admin UI as a starting point. Never a recommendation; describes a search.
export interface SupportedTheme {
  id: string;
  label: string;
  keywords: string[];
  sectors: string[];
  industries: string[];
  examples: string[];
  regions: string[];
  countries: string[];
  universe_company_count: number;
}

export interface SupportedSectorAlias {
  sector: string;
  aliases: string[];
  industries: string[];
}

export interface SupportedThemesResponse {
  themes: SupportedTheme[];
  sectors: SupportedSectorAlias[];
  examples: string[];
  coverage_note: string;
  disclaimer?: string;
}

// Phase 27 — request payload for a thesis / market-segment discovery run.
export interface ThesisDiscoveryRunCreate {
  thesis_text: string;
  region?: string;
  country?: string;
  exchange?: string;
  sector?: string;
  industry?: string;
  industry_keywords?: string[];
  market_cap_bucket?: string;
  /**
   * V3.20 size mandate (USD). Omit = the platform default (USD 2bn, applied only when the
   * thesis names no size); a number = an explicit ceiling; null = no ceiling.
   */
  max_market_cap_usd?: number | null;
  max_universe_size?: number;
  max_candidates?: number;
  provider_name?: string;
  lookback_days?: number;
  created_by?: string;
  notes?: string;
  /**
   * V3.21.3 — omit/null follows the server flag (V3_DISCOVERY_AUTO_REPORT_ENABLED);
   * false opts this run out of the automatic report on its best eligible candidate.
   */
  auto_report?: boolean | null;
}

/**
 * Phase C — canonical, deduplicated, severity-classified run warnings.
 *
 * The backend has emitted these since Phase C (`DiscoveryRunRead` derives them
 * from the raw list on every read, so historical runs have them too). The admin
 * UI kept rendering `warnings` — the RAW list, ~200 near-duplicate strings on a
 * European run — because this type never declared the grouped field.
 */
export interface DiscoveryWarningGroup {
  code: string;
  severity: "info" | "warning" | "blocking" | string;
  scope: "run" | "candidate" | string;
  message: string;
  count: number;
  subjects: string[];
  samples: string[];
}

export interface DiscoveryRun {
  id: string;
  status: string;
  // Phase 27 — "ticker" (manual/curated) | "thesis" (segment-generated).
  mode?: string;
  provider_name: string;
  universe_source: string;
  universe_count: number;
  requested_tickers: string[] | null;
  // Phase 27 — thesis inputs + generated universe (null for ticker runs).
  thesis_text?: string | null;
  parsed_thesis_json?: ParsedThesis | null;
  universe_json?: GeneratedUniverse | null;
  processed_count: number;
  candidate_count: number;
  error_count: number;
  lookback_days: number;
  // RAW instances, retained for diagnostics. Human surfaces render
  // `warning_groups`; the raw list stays reachable behind an explicit toggle.
  warnings: string[] | null;
  warning_groups?: DiscoveryWarningGroup[];
  warning_raw_count?: number;
  config_json: Record<string, unknown> | null;
  safety_notes: Record<string, unknown> | null;
  created_by: string | null;
  human_review_required: boolean;
  started_at: string | null;
  completed_at: string | null;
  created_at: string;
  updated_at: string;
  // Phase 25.1 — async execution metadata (background processing + polling).
  is_async?: boolean;
  message?: string | null;
  progress_pct?: number;
  // W6a — the durable job running this scan (null on the BackgroundTasks path).
  // The run's own `status` stays the one the page acts on.
  job?: DiscoveryRunJob | null;
  // W6b — additive; null/absent for a run that never tried live web search.
  web_search_state?: string | null;
  web_search_label?: string | null;
  // V3.21.3 — the automatic report on the best eligible candidate (thesis runs only;
  // null for ticker runs, older runs and with the server flag off).
  auto_report_json?: DiscoveryAutoReport | null;
  disclaimer: string;
}

// V3.21.3 (ADR-110) — what the automatic report did for one run. `state` is a
// workflow state, never an investment action.
export type DiscoveryAutoReportState = "queued" | "skipped" | "linked" | "failed";

export interface DiscoveryAutoReport {
  state: DiscoveryAutoReportState | string;
  reason?: string | null;
  idempotency_key?: string | null;
  candidate_id?: string | null;
  ticker?: string | null;
  exchange?: string | null;
  rank?: number | null;
  company_id?: string | null;
  job_id?: string | null;
  report_id?: string | null;
  research_mode?: string | null;
  daily_cap?: number | null;
  note?: string | null;
  at?: string | null;
}

export interface DiscoveryRunJob {
  job_id: string;
  job_status: string;
  attempt: number;
  max_attempts: number;
  // W8b — the stage the durable job last reported (`discovery_web_search`, …). The
  // backend records it on the job row but does not serialise it on `DiscoveryRunRead.job`
  // yet; the page maps it to a plain progress word when it is present.
  stage?: string | null;
}

export interface DiscoveryRunListResponse {
  runs: DiscoveryRun[];
  total: number;
  disclaimer: string;
}

export interface DiscoveryCandidate {
  id: string;
  discovery_run_id: string;
  ticker: string;
  exchange: string;
  company_name: string | null;
  sector: string | null;
  industry: string | null;
  country: string | null;
  candidate_score: number | null;
  candidate_score_grade: string | null;
  rank: number | null;
  // Phase 27 — thesis relevance + blended internal score (null for ticker runs).
  thesis_relevance_score?: number | null;
  combined_internal_score?: number | null;
  // Phase 27 thesis match; V3.19.4 adds `v319` — identity, provenance, constraint
  // results, verified attributes, eligibility.
  thesis_match_json?: ({ v319?: DiscoveryCandidateRecord | null } & Record<string, unknown>) | null;
  // V3.19.6 — freshness of this company's prior research (absent: none exists).
  research_freshness?: ResearchFreshness | null;
  // W6b — how the lead was produced and its A1–A4 admission (additive).
  discovery_mode?: string | null;
  admission?: DiscoveryAdmission | null;
  momentum_score: number | null;
  fundamentals_score: number | null;
  catalyst_score: number | null;
  source_quality_score: number | null;
  data_completeness_score: number | null;
  risk_penalty_score: number | null;
  labels_json: string[] | null;
  score_explanation: string | null;
  momentum_label: string | null;
  catalyst_coverage_status: string | null;
  latest_catalyst_date: string | null;
  positive_catalyst_count: number;
  high_strength_catalyst_count: number;
  press_release_event_count: number;
  news_event_count: number;
  filing_event_count: number;
  primary_or_regulator_event_count: number;
  aggregator_only_event_count: number;
  source_quality: string | null;
  missing_info_count: number | null;
  blocking_gap_count: number | null;
  analysis_report_id: string | null;
  agent_run_id: string | null;
  human_review_required: boolean;
  is_public: boolean;
  safety_valid: boolean | null;
  schema_valid: boolean | null;
  created_at: string;
  disclaimer: string;
}

export interface DiscoveryCandidateDetail extends DiscoveryCandidate {
  legal_name: string | null;
  lei: string | null;
  website: string | null;
  return_1m: number | null;
  return_3m: number | null;
  return_6m: number | null;
  pct_above_ma50: number | null;
  pct_above_ma200: number | null;
  latest_close: number | null;
  market_cap_mln: number | null;
  enterprise_value_mln: number | null;
  pe_ratio: number | null;
  revenue_mln: number | null;
  revenue_growth_yoy_pct: number | null;
  net_income_mln: number | null;
  free_cash_flow_mln: number | null;
  total_debt_mln: number | null;
  cash_mln: number | null;
  latest_annual_fy: string | null;
  source_tiers_json: Record<string, number> | null;
  warnings_json: string[] | null;
  missing_sources_json: string[] | null;
  missing_fields_json: string[] | null;
  raw_signal_json: Record<string, unknown> | null;
  // Phase 28A.1 — the report this candidate links to (if any). Drives the
  // "View Latest Final Report" vs "View Legacy Draft" label.
  latest_report?: ReportLinkSummary | null;
}

export interface DiscoveryCandidateListResponse {
  candidates: DiscoveryCandidate[];
  total: number;
  run_id: string;
  disclaimer: string;
}

// Product readiness — the "Run Full Analysis" POST is an ASYNC job start
// (HTTP 202 + status "pending"). It used to run the whole pipeline inline and
// blew the ~230s Azure gateway ceiling, so the browser saw HTTP 504 while the
// backend quietly finished. The UI polls GET
// /market-discovery/candidates/{id}/analysis-job until a terminal state.
// `status` is the JOB lifecycle state — never an investment action.
export type AnalysisJobStatus =
  | "pending"
  | "running"
  | "completed"
  | "completed_with_warnings"
  | "failed";

export interface RunCandidateAnalysisResponse {
  candidate_id: string;
  ticker: string;
  status: AnalysisJobStatus | string;
  started_at?: string | null;
  completed_at?: string | null;
  workflow_status?: string | null;
  error?: string | null;
  analysis_report_id: string | null;
  agent_run_id: string | null;
  provider_name: string;
  message: string;
  human_review_required: boolean;
  // Phase 28A.1 — metadata about the (final) report the run produced/linked.
  report?: ReportLinkSummary | null;
  legacy_draft_report_id?: string | null;
  warnings?: string[];
  disclaimer: string;
}

// The product front door's ASYNC company-research job.
//
// `/research/company` used to run the whole pipeline inside the browser's
// request and blew the ~230s Azure gateway ceiling on live data — a 502 at
// ~206s or a 504 at ~240s after minutes of real work. The submit now creates a
// durable job and returns; this is what the UI polls.
//
// `status` is a WORKFLOW lifecycle state and `stage` is which part of the
// pipeline is running. Neither is ever an investment action.
//
// `dead_letter` and `cancelled` exist only on the V3 durable path (server flag
// `V3_DURABLE_JOBS_ENABLED`, off by default). They are NOT folded into `failed`:
// a dead-lettered run hit transient errors on every attempt and may well succeed
// later, a failed one hit a permanent error and will not, and collapsing them
// would erase the distinction that decides whether re-running is worth it.
export type CompanyResearchJobStatus =
  | "pending"
  | "running"
  | "interrupted"
  | "completed"
  | "completed_with_warnings"
  | "failed"
  | "dead_letter"
  | "cancelled";

export interface CompanyResearchStage {
  key: string;
  label: string;
  complete: boolean;
  current: boolean;
}

export interface CompanyResearchJobCompany {
  id: string;
  ticker: string;
  exchange: string;
  name?: string | null;
}

export interface CompanyResearchJobCreate {
  company_id?: string;
  ticker?: string;
  exchange?: string;
  provider_name?: string;
  use_llm?: boolean;
  llm_provider?: string | null;
  require_schema_valid?: boolean;
}

export interface CompanyResearchJob {
  job_id: string;
  status: CompanyResearchJobStatus | string;
  stage: string;
  stage_label: string;
  stages: CompanyResearchStage[];
  company?: CompanyResearchJobCompany | null;
  provider_name: string;
  started_at?: string | null;
  completed_at?: string | null;
  workflow_status?: string | null;
  error?: string | null;
  /** Set on an `interrupted` job: its worker is gone and re-running is safe. */
  recoverable?: boolean | null;
  interrupted_reason?: string | null;
  /** Set on a `dead_letter` job: why every attempt was given up on. */
  dead_letter_reason?: string | null;
  /** Which attempt is in flight, out of how many. Null on the V2 path. */
  attempt?: number | null;
  max_attempts?: number | null;
  /** The STRUCTURED final report. Null until the assembly step succeeds. */
  analysis_report_id?: string | null;
  agent_run_id?: string | null;
  legacy_draft_report_id?: string | null;
  report?: ReportLinkSummary | null;
  warnings?: string[];
  message: string;
  human_review_required: boolean;
  disclaimer: string;
}

// Phase 28B — run-level LLM discovery council review. Persisted inside
// DiscoveryRun.config_json.discovery_council (no schema migration). Internal
// research PRIORITY only — allowed per-candidate actions are research_next /
// monitor_for_evidence / insufficient_data / reject_for_now. Never a
// recommendation, price target, fair value, or upside/downside. Raw prompts /
// completions are never sent to the client — only bounded, safety-scanned output.
export interface DiscoveryCouncilCandidateEntry {
  candidate_ref?: string | null;
  candidate_id?: string | null;
  ticker?: string | null;
  exchange?: string | null;
  rationale?: string | null;
  confidence?: string | null;
  // The BUSINESS comparison. Absent on reviews produced before these existed,
  // which the UI treats as "not assessed" rather than as an error.
  upside_drivers?: string[];
  downside_drivers?: string[];
  resilience?: string | null;
  key_financial_signal?: string | null;
  strongest_dimension?: string | null;
  // V3.19.11 — requested constraints still unverified for this candidate, and the
  // platform's reason when it moved the candidate out of the council's own placement.
  unverified_constraints?: string[];
  placement_note?: string | null;
  council_placement?: string | null;
  // Open-web W6b — per-dimension assessments of a web-discovered candidate, each with its
  // OWN evidence_confidence. Empty / absent for a candidate without a web block.
  dimensions?: DiscoveryCouncilDimension[];
}

export interface DiscoveryCouncilDimension {
  /** theme_relevance | growth_drivers | profitability_cash | business_quality | catalysts | resilience | principal_downside. */
  dimension?: string | null;
  /** About the BUSINESS on that dimension; empty when the pack could not speak to it. */
  assessment?: string | null;
  /** high | medium | low | not_established — how well-sourced the view is. */
  evidence_confidence?: string | null;
  citation_ids?: string[];
}

// One discovery-council agent's PERSISTED output, as stored under
// `DiscoveryCouncilReview.agent_outputs[agent_name]`. Mirrors the backend's
// `DiscoveryCouncilAgentOutput` (app/services/llm/discovery_schemas.py). The
// payload has always been sent; it was typed as `unknown`, so every consumer
// could read only `summary` and the rest of each agent's reasoning — its
// per-candidate notes and its cited run-level claims — stayed invisible.
export interface DiscoveryCouncilAgentCandidateNote {
  candidate_ref?: string | null;
  ticker?: string | null;
  exchange?: string | null;
  /** research_next | monitor_for_evidence | insufficient_data | reject_for_now. */
  internal_action?: string | null;
  rationale?: string | null;
  citation_ids?: string[];
  confidence?: string | null;
  upside_drivers?: string[];
  downside_drivers?: string[];
  resilience?: string | null;
  key_financial_signal?: string | null;
  strongest_dimension?: string | null;
}

export interface DiscoveryCouncilAgentRunNote {
  claim: string;
  citation_ids?: string[];
  confidence?: string | null;
}

export interface DiscoveryCouncilAgentOutput {
  agent_name: string;
  status?: string;
  summary?: string;
  candidate_notes?: DiscoveryCouncilAgentCandidateNote[];
  run_notes?: DiscoveryCouncilAgentRunNote[];
  evidence_gaps?: string[];
  unsupported_claims?: string[];
  safety_notes?: string[];
  next_source_tasks?: string[];
  /** discovery_chair only: strong | adequate | thin | failed. */
  run_quality?: string | null;
}

// Phase 28B.2 — the council review is produced by an asynchronous job. The
// response doubles as the job-status envelope: `status` drives the UI
// (pending/running while the background job works, completed/…/failed when
// terminal, disabled when the feature is off and no review exists) and
// `review_available` is true only once a usable completed review is attached.
export type DiscoveryCouncilStatus =
  | "pending"
  | "running"
  | "completed"
  | "completed_with_warnings"
  | "failed"
  | "disabled";

export interface DiscoveryCouncilReview {
  run_id: string;
  status?: DiscoveryCouncilStatus | null;
  review_available?: boolean;
  message?: string | null;
  started_at?: string | null;
  completed_at?: string | null;
  error?: string | null;
  llm_used: boolean;
  council_version?: string | null;
  provider?: string | null;
  model?: string | null;
  evidence_pack_version?: string | null;
  evidence_item_count?: number;
  candidate_count?: number;
  agents_completed?: number;
  agents_failed?: number;
  agents_skipped?: number;
  run_quality?: string | null;
  candidates_to_research_next?: DiscoveryCouncilCandidateEntry[];
  candidates_to_monitor?: DiscoveryCouncilCandidateEntry[];
  candidates_to_reject?: DiscoveryCouncilCandidateEntry[];
  candidates_insufficient_data?: DiscoveryCouncilCandidateEntry[];
  evidence_gaps?: string[];
  next_source_tasks?: string[];
  agent_outputs?: Record<string, DiscoveryCouncilAgentOutput>;
  warnings?: string[];
  safety_valid?: boolean;
  human_review_required?: boolean;
  publication_ready?: boolean;
  created_at?: string | null;
  disclaimer: string;
  // Phase 32A Slice 6A: true only when the LLM discovery chair did not
  // complete and a deterministic, non-consensus discovery-chair summary was
  // attached instead — lets the admin UI show a partial/failed council
  // degraded gracefully rather than silently.
  chair_fallback_used?: boolean;
  deterministic_discovery_chair?: DiscoveryCouncilAgentOutput | null;
  // Phase 32A TPM slice (ADR-020): failure-vs-judgement semantics + bounded
  // token accounting (counts only).
  chair_synthesis_basis?: string | null;
  chair_attempts?: number;
  chair_error_type?: string | null;
  token_usage?: Record<string, unknown> | null;
}

// ── Deep Field Review (Phase 32A Slice 6D) ─────────────────────────────────
// A THIRD, SEPARATE council. NOT the Discovery Council above (which triages a
// candidate LIST before any analysis exists) and NOT the single-company council.
// A Deep Field Review compares the ALREADY-COMPLETED, already-persisted deep
// analyses of 2+ candidates from ONE discovery run and produces an internal
// RESEARCH-PRIORITY shortlist. Nothing is re-analysed or re-fetched.
//
// The only per-company placements are the three internal research buckets. Never
// a recommendation, rating, price target, fair value, or return projection. Raw
// prompts / completions are never sent to the client. Mirrors
// apps/api/app/schemas/field_review.py.
export type FieldReviewStatus =
  | "pending"
  | "running"
  | "completed"
  | "completed_with_warnings"
  | "failed"
  | "insufficient_candidates"
  | "disabled";

export type FieldReviewPriorityTier =
  | "strongest_candidates"
  | "second_tier"
  | "blocked_insufficient_evidence";

export interface FieldPriorityEntry {
  company_ref?: string | null;
  discovery_candidate_id?: string | null;
  report_id?: string | null;
  ticker?: string | null;
  exchange?: string | null;
  rationale?: string | null;
  citation_ids?: string[];
  confidence?: string | null;
  caveats?: string[];
}

// One candidate CONSIDERED by the review — included or excluded. An excluded
// candidate is never silently dropped: it carries an honest exclusion_reason.
export interface FieldReviewCandidateRow {
  citation_ref: string;
  discovery_candidate_id?: string | null;
  report_id?: string | null;
  ticker?: string | null;
  exchange?: string | null;
  included: boolean;
  exclusion_reason?: string | null;
  data_provenance?: string | null;
  priority_tier?: FieldReviewPriorityTier | null;
}

export interface FieldReview {
  discovery_run_id: string;
  field_review_run_id?: string | null;
  status?: FieldReviewStatus | null;
  review_available?: boolean;
  message?: string | null;
  started_at?: string | null;
  completed_at?: string | null;
  error?: string | null;
  llm_used: boolean;
  council_version?: string | null;
  provider?: string | null;
  model?: string | null;
  pack_version?: string | null;
  item_count?: number;
  company_count?: number;
  included_candidate_count?: number;
  missing_candidate_count?: number;
  agents_completed?: number;
  agents_failed?: number;
  agents_skipped?: number;
  field_quality?: string | null;
  strongest_candidates?: FieldPriorityEntry[];
  second_tier?: FieldPriorityEntry[];
  blocked_insufficient_evidence?: FieldPriorityEntry[];
  field_uncertainties?: string[];
  evidence_gaps?: string[];
  next_research_tasks?: string[];
  agent_outputs?: Record<string, unknown>;
  warnings?: string[];
  // Set when the LLM field chair did not complete and a deterministic,
  // non-consensus synthesis was attached instead. The failed field_chair entry
  // is still present in `agent_outputs`.
  chair_fallback_used?: boolean;
  deterministic_field_chair?: Record<string, unknown> | null;
  // Phase 32A TPM slice (ADR-020): failure-vs-judgement semantics + bounded
  // token accounting (counts only).
  chair_synthesis_basis?: string | null;
  chair_attempts?: number;
  chair_error_type?: string | null;
  token_usage?: Record<string, unknown> | null;
  candidates?: FieldReviewCandidateRow[];
  safety_valid?: boolean;
  human_review_required?: boolean;
  publication_ready?: boolean;
  created_at?: string | null;
  disclaimer: string;
}

// Why a candidate cannot be compared by a Deep Field Review. Closed vocabulary,
// mirrors the resolver in apps/api/app/services/field_review_service.py.
export type FieldReviewExclusionReason =
  | "no_analysis_run"
  | "report_deleted"
  | "draft_only"
  | "not_schema_valid"
  | "over_company_cap";

export interface FieldReviewEligibilityCandidate {
  candidate_id: string;
  ticker?: string | null;
  exchange?: string | null;
  company_name?: string | null;
  // Internal candidate-score grade — a prioritization signal only.
  tier?: string | null;
  has_analysis: boolean;
  has_full_analysis: boolean;
  included: boolean;
  exclusion_reason?: FieldReviewExclusionReason | null;
}

// Which of a run's candidates a Deep Field Review could compare RIGHT NOW.
// Computed by the backend from the review's own candidate resolver — the client
// must never re-derive this, or the button will advertise an eligibility the
// backend rejects with a 422.
export interface FieldReviewEligibility {
  discovery_run_id: string;
  candidate_count: number;
  with_full_analysis_count: number;
  included_count: number;
  not_comparable_count: number;
  not_yet_analyzed_count: number;
  required_candidate_count: number;
  max_companies: number;
  candidates: FieldReviewEligibilityCandidate[];
}

// ── Source Registry + Connector Framework (Phase 29A) ──────────────────────
// Read-only, secret-free views of the unified source registry. Mirrors
// apps/api/app/schemas/source_registry.py.

export type SourceStatus =
  | "enabled"
  | "scaffolded"
  | "planned"
  | "disabled"
  | "error";

export interface SourceTierInfo {
  code: string;
  rank: number;
  label: string;
  description: string;
}

export interface RegisteredSource {
  source_id: string;
  name: string;
  provider_type: string;
  tier: string;
  status: SourceStatus;
  enabled: boolean;
  jurisdiction?: string | null;
  region?: string | null;
  language: string;
  cost_model: string;
  access_mode: string;
  connector_key?: string | null;
  connector_implemented: boolean;
  planned_phase?: string | null;
  capabilities: string[];
  rate_limit?: string | null;
  reliability_note?: string | null;
}

export interface SourceGap {
  source_id?: string | null;
  connector_key?: string | null;
  gap_type: string;
  severity: string;
  message: string;
  suggested_followup_phase?: string | null;
  blocks_research_complete: boolean;
}

export interface SourceRegistryResponse {
  generated_at: string;
  summary: Record<string, number>;
  tiers: SourceTierInfo[];
  sources: RegisteredSource[];
  gaps: SourceGap[];
  disclaimer: string;
}

export interface ConnectorHealth {
  connector_key: string;
  status: string;
  enabled: boolean;
  last_checked_at: string;
  detail?: string | null;
  latency_ms?: number | null;
}

export interface SourceHealthResponse {
  generated_at: string;
  connectors: ConnectorHealth[];
}

// ── Source Evidence Preview (Phase 29B) ────────────────────────────────────
// Read-only, admin/internal. Identity-only request — never a URL. Mirrors
// apps/api/app/schemas/source_evidence_preview.py.

export interface EvidencePreviewRequest {
  ticker?: string | null;
  exchange?: string | null;
  company_name?: string | null;
  country?: string | null;
  source_ids?: string[] | null;
  // Phase 29B.2 — opt into bounded annual-report document extraction (still
  // identity-only; the document URL comes from the verified-issuer registry).
  include_document_text?: boolean;
  max_items?: number;
  max_excerpts?: number;
}

export interface EvidencePreviewItem {
  id: string;
  source_id: string;
  source_name?: string | null;
  provider_transport?: string | null;
  provider_transport_tier?: string | null;
  content_source?: string | null;
  content_source_tier: string;
  source_type?: string | null;
  title?: string | null;
  url?: string | null;
  date?: string | null;
  excerpt?: string | null;
  data_quality?: string | null;
  requires_translation?: boolean;
  warnings?: string[];
}

export interface EvidencePreviewResponse {
  generated_at: string;
  ticker?: string | null;
  exchange?: string | null;
  connector_layer_enabled: boolean;
  live_fetch_performed: boolean;
  document_extraction_performed?: boolean;
  evidence_items: EvidencePreviewItem[];
  source_gaps: SourceGap[];
  warnings: string[];
  disclaimer: string;
}

// --- V3.17.5: the research-escalation queue -------------------------------
//
// These mirror `app/schemas/research_decision.py`. The evidence delta is READ from the
// backend, never recomputed here: two implementations of the same arithmetic drift, and
// the one on screen is the one a human acts on.

export interface EvidenceDelta {
  /**
   * V3.17.8. READ THIS BEFORE THE NUMBERS. `false` means no pre-round snapshot existed,
   * so no delta was computed and every count below is a default rather than a
   * measurement. The backend writes no numeric dimensions at all in that case, so that
   * a zero on screen is always a measured zero.
   */
  measurable: boolean;
  indexed_chunks_added: number;
  searchable_documents_added: number;
  /** Non-negative. Gaps that CLOSED during the round. */
  closable_gaps_closed: number;
  /**
   * Non-negative. Gaps the round newly DISCOVERED — reported, never counted against
   * improvement. Two counts rather than one signed number: "-14 gaps closed" is not a
   * statement anything can render honestly, and production carried four of them.
   */
  closable_gaps_opened: number;
  facts_added: number;
  /** Secondary telemetry. Shown, never used to decide anything. */
  verified_findings_added: number;
  improved: boolean;
  reasons: string[];
}

export interface ResearchDecision {
  id: string;
  company_id: string | null;
  ticker: string | null;
  exchange: string | null;
  company_name: string | null;
  discovery_run_id: string | null;
  discovery_candidate_id: string | null;
  source: string;
  decision: string;
  status: string;
  reason: string;
  priority: number;
  escalation_round: number;
  max_rounds: number;
  last_job_id: string | null;
  job_status: string | null;
  job_attempt: number | null;
  job_max_attempts: number | null;
  evidence_before: Record<string, number> | null;
  evidence_after: Record<string, number> | null;
  improvement: EvidenceDelta | null;
  terminal_reason: string | null;
  /**
   * `null` means UNKNOWN and must render as "unknown" — never as 0. Production reports
   * cost as null because no price book is configured, and a 0 on screen would tell an
   * operator the work was free.
   */
  cost_usd_total: number | null;
  /**
   * V3.17.9. WHY `cost_usd_total` is what it is, and what IS known instead.
   *
   * A single null column cannot distinguish "the spend was never linked to a job"
   * (a defect) from "it was measured and nothing prices it" (an honest gap). Those
   * need opposite fixes, so the backend names which one applies.
   *
   * Optional: a list read carries the record written when the round closed, and a
   * decision whose first round has not closed yet has none.
   */
  spend?: DecisionSpend | null;
  created_at: string;
  updated_at: string;
}

/** What one decision's durable jobs consumed. See `ResearchDecision.spend`. */
export interface DecisionSpend {
  /** Every durable `research_jobs.id` attributed to this decision. */
  job_ids: string[];
  job_count: number;
  consumption_rows: number;
  priced_rows: number;
  unpriced_rows: number;
  /**
   * The sum over PRICED rows only. NEVER render this as the total — a subtotal shown
   * as a total tells an operator the work cost less than it did.
   */
  priced_subtotal_usd: number | null;
  cost_usd_total: number | null;
  basis:
    | "no_jobs"
    | "no_consumption_recorded"
    | "unpriced_consumption"
    | "attributed_from_priced_consumption"
    | string;
  model_calls: number;
  model_tokens: number;
  tool_calls: number;
  research_runs: number;
  tool_call_model_calls: number;
  tool_call_model_tokens: number;
  detail: string;
}

export interface ResearchDecisionList {
  decisions: ResearchDecision[];
  total: number;
  disclaimer: string;
}

export interface EscalateResponse {
  run_id: string;
  candidates_considered: number;
  created: string[];
  created_count: number;
  refusals: Array<{
    candidate_id?: string;
    company_id?: string;
    clause: string | null;
    reason: string;
  }>;
  refused_count: number;
  blocked_reason: string | null;
  blocked_detail: string | null;
}

// --- Open-web W1/W8a: the web research audit (admin only) -----------------
//
// Mirrors apps/api/app/schemas/web_research.py (`WebResearchAuditRead`). Titles,
// snippets, query text and URLs are UNTRUSTED third-party text: render them as
// plain text only, never as HTML or markdown, and never as evidence.

export type WebResearchAuditScope = "research_job" | "discovery_run";

export interface WebSearchResultRead {
  id: string;
  rank: number;
  url: string;
  canonical_url?: string | null;
  domain?: string | null;
  /** Untrusted. */
  title?: string | null;
  /** Untrusted. */
  snippet?: string | null;
  published_hint?: string | null;
  language_hint?: string | null;
  provider_score?: number | null;
  disposition: string;
  disposition_reason?: string | null;
}

/** Who enforced each requested search filter (`client` / `provider` / ...). */
export interface WebSearchQueryFilters {
  requested?: Record<string, unknown> | null;
  enforced_by?: Record<string, string> | null;
  client_filtered_count?: number | null;
  date_unchecked_count?: number | null;
  [key: string]: unknown;
}

export interface WebSearchQueryRead {
  id: string;
  created_at?: string | null;
  stage?: string | null;
  family: string;
  origin: string;
  template_version?: string | null;
  /** `[withheld: <code>]` when the query was refused for carrying private data. */
  query_text: string;
  request_hash: string;
  /** Absent (null) for a withheld query. */
  filters?: WebSearchQueryFilters | null;
  provider: string;
  executed: boolean;
  provider_request_id?: string | null;
  http_status?: number | null;
  network_call_count: number;
  latency_ms?: number | null;
  result_count: number;
  from_cache: boolean;
  /** The row whose network call this one re-serves (cache or in-batch duplicate). */
  served_from_query_id?: string | null;
  cost_units: Record<string, unknown>;
  error_code?: string | null;
  results: WebSearchResultRead[];
}

/** One redirect hop. The LAST hop may carry `meta` (validators, canonical, TDM...). */
export interface WebRedirectHop {
  url?: string;
  status?: number;
  meta?: Record<string, unknown>;
  [key: string]: unknown;
}

export interface WebFetchAttemptRead {
  id: string;
  created_at?: string | null;
  web_search_result_id?: string | null;
  parent_attempt_id?: string | null;
  origin: string;
  requested_url: string;
  final_url?: string | null;
  canonical_url?: string | null;
  redirect_chain: WebRedirectHop[];
  policy_decision?: string | null;
  robots_decision?: string | null;
  tdm_decision?: string | null;
  http_status?: number | null;
  mime_served?: string | null;
  mime_sniffed?: string | null;
  bytes?: number | null;
  truncated?: boolean | null;
  content_hash?: string | null;
  fetch_ms?: number | null;
  status: string;
  failure_code?: string | null;
}

/** Spec §22.1 fetch metrics. Rates are over `attempts`; 0.0 when there were none. */
export interface WebFetchMetrics {
  attempts: number;
  fetched: number;
  partial: number;
  success_rate: number;
  http_403: number;
  http_403_rate: number;
  paywall: number;
  paywall_rate: number;
  captcha: number;
  robots: number;
  robots_rate: number;
  tdm_reserved: number;
  tdm_rate: number;
  policy_denied: number;
  policy_deny_rate: number;
  negative_cached: number;
  budget_refused: number;
  policy_file_requests: number;
  retries: number;
  redirects: number;
  bytes: number;
  js_required: number;
  js_required_rate: number;
  mime_mismatch: number;
  by_status: Record<string, number>;
  by_failure_code: Record<string, number>;
}

export interface WebResearchTotals {
  queries: number;
  executed: number;
  from_cache: number;
  not_executed: number;
  network_call_count: number;
  results: number;
  fetch_attempts: number;
  errors_by_code: Record<string, number>;
  /**
   * Summed per unit over executed network calls. A unit absent here was not
   * reported by any call — absent is NOT zero, and this never prices anything.
   */
  cost_units: Record<string, number>;
  fetch_metrics: WebFetchMetrics;
}

export interface WebResearchAudit {
  scope: WebResearchAuditScope | string;
  scope_id: string;
  queries: WebSearchQueryRead[];
  fetch_attempts: WebFetchAttemptRead[];
  totals: WebResearchTotals;
  /** True when the page stopped at its row limit; totals count only what is shown. */
  queries_truncated: boolean;
  fetch_attempts_truncated: boolean;
  notice: string;
}

// V3.21 PDF export — GET /api/v1/reports/{id}/market-data: chart data for the investor
// PDF. Prices are end-of-day from an aggregator; financials as filed in 10-Ks. A block
// that could not be read is `unavailable` with a reason, never zero-filled.
export interface ReportMarketDataPrice {
  state: "ok" | "unavailable" | string;
  reason?: string | null;
  currency?: string | null;
  source?: string | null;
  source_url?: string | null;
  source_tier?: string | null;
  points: { d: string; c: number }[];
  first_date?: string | null;
  last_date?: string | null;
  last_close?: number | null;
  change_pct?: number | null;
  /** True when the series is split- and dividend-adjusted; last_close is the traded close. */
  adjusted?: boolean;
  /** ADR-132: what the closes are adjusted for; Massive's are split-adjusted only. */
  adjustment?: "splits_and_dividends" | "splits" | "none" | string;
}

export interface ReportMarketDataFinancialRow {
  fiscal_year_end: string;
  revenue: number | null;
  net_income: number | null;
  operating_income: number | null;
  form?: string | null;
  filed?: string | null;
  source_urls?: string[];
}

// V3.24 (ADR-134): historical price-risk measures over the same closes. Losses (VaR,
// expected shortfall) are positive percentages; drawdowns are negative. Not a forecast.
export interface ReportMarketDataRiskWindow {
  key: "1y" | "3y" | "full" | string;
  label: string;
  start_date: string;
  end_date: string;
  observations: number;
  total_return_pct: number | null;
  cagr_pct: number | null;
  volatility_pct: number | null;
  downside_deviation_pct: number | null;
  max_drawdown: {
    pct: number | null;
    peak_date: string | null;
    peak_close: number | null;
    trough_date: string | null;
    trough_close: number | null;
    recovery_date: string | null;
    days_peak_to_trough: number | null;
    days_to_recover: number | null;
    recovered: boolean;
  } | null;
  current_drawdown_pct: number | null;
  var_95_1d_pct: number | null;
  var_99_1d_pct: number | null;
  es_95_1d_pct: number | null;
  es_99_1d_pct: number | null;
  var_95_10d_pct: number | null;
  worst_day: { date: string; pct: number | null } | null;
  best_day: { date: string; pct: number | null } | null;
  up_days_pct: number | null;
  calmar: number | null;
}

export interface ReportMarketDataRisk {
  state: "ok" | "unavailable" | string;
  reason?: "no_prices" | "too_short" | string | null;
  currency?: string | null;
  adjustment?: string | null;
  source?: string | null;
  source_url?: string | null;
  method?: string | null;
  windows: ReportMarketDataRiskWindow[];
}

export interface ReportMarketData {
  report_id: string;
  subject: { name?: string | null; ticker?: string | null; exchange?: string | null; cik?: string | null };
  retrieved_at: string;
  price: ReportMarketDataPrice;
  financials: {
    state: "ok" | "unavailable" | string;
    reason?: string | null;
    currency?: string | null;
    source?: string | null;
    source_tier?: string | null;
    rows: ReportMarketDataFinancialRow[];
  };
  /** Absent from an older API; null-safe everywhere. */
  risk?: ReportMarketDataRisk | null;
  disclaimer?: string | null;
}
