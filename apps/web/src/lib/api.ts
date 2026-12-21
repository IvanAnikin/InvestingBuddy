import type {
  BacktestResultListResponse,
  BacktestRunCreate,
  BacktestRunListResponse,
  BacktestRunResponse,
  BacktestRunSummary,
  Company,
  CompanyCreate,
  DiscoveryCandidateDetail,
  DiscoveryCandidateListResponse,
  DiscoveryCouncilReview,
  DiscoveryRun,
  DiscoveryRunCreate,
  DiscoveryRunListResponse,
  ParseThesisResponse,
  SupportedFiltersResponse,
  ThesisDiscoveryRunCreate,
  FinalReportRegenerateSectionResponse,
  FinalReportResponse,
  FinalReportValidateResponse,
  CompanyList,
  CompanyResearchJob,
  CompanyResearchJobCreate,
  HealthResponse,
  Report,
  ReportMarketData,
  ReportList,
  ReportPrimaryDocumentsResponse,
  ReviewActionRequest,
  ReviewActionResponse,
  ReviewEventList,
  RunCandidateAnalysisResponse,
  EvidencePreviewRequest,
  EvidencePreviewResponse,
  FieldReview,
  FieldReviewEligibility,
  SourceHealthResponse,
  SourceRegistryResponse,
  SupportedThemesResponse,
  WorkflowRunRequest,
  WorkflowRunResponse,
  EscalateResponse,
  ResearchDecision,
  ResearchDecisionList,
  WebResearchAudit,
} from "@/types/api";

// All protected API calls are routed through the Next.js server-side proxy so
// that credentials never appear in browser JS, network payloads, or JS bundles.
//
// Server components (SSR) call the backend directly using server-only env vars
// and add the Authorization header on the Node.js side.
//
// Client components (browser) call the same-origin proxy at /api/admin/proxy/…
// which adds the Authorization header before forwarding to the backend.

const PROXY_PREFIX = "/api/admin/proxy";
const SERVER_BASE =
  process.env.BACKEND_API_BASE_URL ?? "http://localhost:8000";
const BACKEND_BASIC_AUTH = process.env.BACKEND_BASIC_AUTH ?? "";

function buildUrl(path: string): string {
  if (typeof window === "undefined") {
    return `${SERVER_BASE}${path}`;
  }
  return `${PROXY_PREFIX}${path}`;
}

function serverAuthHeaders(): Record<string, string> {
  if (typeof window === "undefined" && BACKEND_BASIC_AUTH) {
    return { Authorization: `Basic ${btoa(BACKEND_BASIC_AUTH)}` };
  }
  return {};
}

// Turn an error body into a message a human can act on.
//
// FastAPI's `detail` is not always a string: a structured 422 (e.g. the Deep
// Field Review's "not enough completed analyses" body) sends an OBJECT, and a
// request-validation error sends an ARRAY. `String(detail)` on those yields
// "[object Object]", so the admin used to see that — or a bare "HTTP 422" —
// instead of the reason the backend actually gave. Falls back to the status
// code only when there is genuinely nothing better.
function errorMessage(status: number, body: unknown): string {
  const detail = (body as { detail?: unknown } | null)?.detail;

  if (typeof detail === "string" && detail.trim()) return detail.trim();

  if (Array.isArray(detail)) {
    const parts = detail
      .map((entry) => (entry as { msg?: unknown })?.msg)
      .filter((msg): msg is string => typeof msg === "string" && !!msg.trim());
    if (parts.length) return parts.join("; ");
  } else if (detail && typeof detail === "object") {
    const message = (detail as { message?: unknown }).message;
    if (typeof message === "string" && message.trim()) return message.trim();
  }

  const topLevel = (body as { message?: unknown } | null)?.message;
  if (typeof topLevel === "string" && topLevel.trim()) return topLevel.trim();

  return `HTTP ${status}`;
}

/**
 * A failed API call, carrying the HTTP status.
 *
 * Callers have to distinguish "this resource does not exist yet" from "the
 * request failed" — a discovery run with no council review answers 404, and
 * that is a normal state, not an error to show a reader. Sniffing the message
 * for the word "not found" worked until the backend phrased it differently, so
 * the status travels instead.
 */
export class ApiError extends Error {
  readonly status: number;

  constructor(status: number, message: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

export function isNotFound(error: unknown): boolean {
  return error instanceof ApiError && error.status === 404;
}

async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(buildUrl(path), {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...serverAuthHeaders(),
      ...init?.headers,
    },
  });

  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    try {
      detail = errorMessage(res.status, await res.json());
    } catch {
      // Non-JSON error body — keep the status-code fallback.
    }
    throw new ApiError(res.status, detail);
  }

  return res.json() as Promise<T>;
}

export async function fetchHealth(): Promise<HealthResponse> {
  return apiFetch<HealthResponse>("/health");
}

export async function fetchCompanies(
  limit = 50,
  offset = 0,
): Promise<CompanyList> {
  return apiFetch<CompanyList>(
    `/api/v1/companies?limit=${limit}&offset=${offset}`,
  );
}

export async function fetchCompany(id: string): Promise<Company> {
  return apiFetch<Company>(`/api/v1/companies/${id}`);
}

export async function createCompany(data: CompanyCreate): Promise<Company> {
  return apiFetch<Company>("/api/v1/companies", {
    method: "POST",
    body: JSON.stringify(data),
  });
}

export async function runAnalysis(
  data: WorkflowRunRequest,
): Promise<WorkflowRunResponse> {
  return apiFetch<WorkflowRunResponse>(
    "/api/v1/workflows/company-analysis/run",
    {
      method: "POST",
      body: JSON.stringify(data),
    },
  );
}

// `companyId` scopes the listing to ONE company (a read-only filter on the
// reports.company_id FK). It is what makes "this company's current research
// report" an exact question instead of a guess made from whatever fits on the
// first page of the global list.
export async function fetchReports(
  limit = 50,
  offset = 0,
  options?: { companyId?: string | null; reviewStatus?: string | null },
): Promise<ReportList> {
  const params = new URLSearchParams({
    limit: String(limit),
    offset: String(offset),
  });
  if (options?.companyId) params.set("company_id", options.companyId);
  if (options?.reviewStatus) params.set("review_status", options.reviewStatus);
  return apiFetch<ReportList>(`/api/v1/reports?${params.toString()}`);
}

export async function fetchReport(id: string): Promise<Report> {
  return apiFetch<Report>(`/api/v1/reports/${id}`);
}

/** V3.21 PDF export — chart data (price series, annual filed figures) for one report. */
export async function fetchReportMarketData(id: string): Promise<ReportMarketData> {
  return apiFetch<ReportMarketData>(`/api/v1/reports/${encodeURIComponent(id)}/market-data`);
}

const marketDataRequests = new Map<string, Promise<ReportMarketData>>();

/**
 * The report's market data, fetched once per page load (ADR-131): the price chart on the
 * report page and the PDF button share one request. A failed request is forgotten, so
 * the next caller retries it.
 */
export function loadReportMarketData(id: string): Promise<ReportMarketData> {
  let request = marketDataRequests.get(id);
  if (!request) {
    request = fetchReportMarketData(id);
    marketDataRequests.set(id, request);
    request.catch(() => marketDataRequests.delete(id));
  }
  return request;
}

// Phase 32A Slice 5B.3 — primary-document/OCR ingestion provenance for one
// report (admin-only diagnostic view; a report with no ingestion activity
// returns an honest all-zero summary, not an error).
export async function fetchReportPrimaryDocuments(
  id: string,
): Promise<ReportPrimaryDocumentsResponse> {
  return apiFetch<ReportPrimaryDocumentsResponse>(
    `/api/v1/reports/${id}/primary-documents`,
  );
}

// ---------------------------------------------------------------------------
// Phase 11: Review workflow API functions
// ---------------------------------------------------------------------------

export async function markUnderReview(
  reportId: string,
  request: ReviewActionRequest,
): Promise<ReviewActionResponse> {
  return apiFetch<ReviewActionResponse>(
    `/api/v1/admin/reports/${reportId}/mark-under-review`,
    { method: "POST", body: JSON.stringify(request) },
  );
}

export async function approveReport(
  reportId: string,
  request: ReviewActionRequest,
): Promise<ReviewActionResponse> {
  return apiFetch<ReviewActionResponse>(
    `/api/v1/admin/reports/${reportId}/approve`,
    { method: "POST", body: JSON.stringify(request) },
  );
}

export async function rejectReport(
  reportId: string,
  request: ReviewActionRequest,
): Promise<ReviewActionResponse> {
  return apiFetch<ReviewActionResponse>(
    `/api/v1/admin/reports/${reportId}/reject`,
    { method: "POST", body: JSON.stringify(request) },
  );
}

export async function requestRevision(
  reportId: string,
  request: ReviewActionRequest,
): Promise<ReviewActionResponse> {
  return apiFetch<ReviewActionResponse>(
    `/api/v1/admin/reports/${reportId}/needs-revision`,
    { method: "POST", body: JSON.stringify(request) },
  );
}

// V3.23 (ADR-133): rebuild the report's investor-brief block (company profile,
// competitors, relative valuation, paragraphs) without rerunning the research. Admin
// only; the backend answers 202 and builds it in the background.
export type RebuildBriefResponse = { state: string; report_id: string };

export async function rebuildInvestorBrief(reportId: string): Promise<RebuildBriefResponse> {
  return apiFetch<RebuildBriefResponse>(
    `/api/v1/admin/reports/${reportId}/rebuild-brief`,
    { method: "POST" },
  );
}

export async function fetchReviewEvents(
  reportId: string,
): Promise<ReviewEventList> {
  return apiFetch<ReviewEventList>(
    `/api/v1/admin/reports/${reportId}/review-events`,
  );
}

export async function generateFinalReportFromReport(
  reportId: string,
): Promise<FinalReportResponse> {
  return apiFetch<FinalReportResponse>(
    `/api/v1/final-reports/from-report/${reportId}`,
    { method: "POST" },
  );
}

export async function validateFinalReport(
  reportId: string,
): Promise<FinalReportValidateResponse> {
  return apiFetch<FinalReportValidateResponse>(
    `/api/v1/final-reports/${reportId}/validate`,
    { method: "POST" },
  );
}

export async function regenerateFinalReportSection(
  reportId: string,
  sectionName: string,
): Promise<FinalReportRegenerateSectionResponse> {
  return apiFetch<FinalReportRegenerateSectionResponse>(
    `/api/v1/final-reports/${reportId}/regenerate-section`,
    {
      method: "POST",
      body: JSON.stringify({ section_name: sectionName }),
    },
  );
}

// ---------------------------------------------------------------------------
// Phase 22: Backtesting API helpers
// ---------------------------------------------------------------------------

export async function listBacktestRuns(): Promise<BacktestRunListResponse> {
  return apiFetch<BacktestRunListResponse>("/api/v1/backtesting/runs");
}

export async function createBacktestRun(
  payload: BacktestRunCreate,
): Promise<BacktestRunResponse> {
  return apiFetch<BacktestRunResponse>("/api/v1/backtesting/runs", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function getBacktestRun(id: string): Promise<BacktestRunResponse> {
  return apiFetch<BacktestRunResponse>(`/api/v1/backtesting/runs/${id}`);
}

export async function evaluateBacktestRun(
  id: string,
): Promise<BacktestRunResponse> {
  return apiFetch<BacktestRunResponse>(
    `/api/v1/backtesting/runs/${id}/evaluate`,
    { method: "POST" },
  );
}

export async function listBacktestResults(
  id: string,
): Promise<BacktestResultListResponse> {
  return apiFetch<BacktestResultListResponse>(
    `/api/v1/backtesting/runs/${id}/results`,
  );
}

export async function getBacktestSummary(
  id: string,
): Promise<BacktestRunSummary> {
  return apiFetch<BacktestRunSummary>(
    `/api/v1/backtesting/runs/${id}/summary`,
  );
}

// ---------------------------------------------------------------------------
// Phase 25: Market Candidate Discovery API helpers (internal only)
// ---------------------------------------------------------------------------

export async function listDiscoveryRuns(): Promise<DiscoveryRunListResponse> {
  return apiFetch<DiscoveryRunListResponse>("/api/v1/market-discovery/runs");
}

export async function createDiscoveryRun(
  payload: DiscoveryRunCreate,
): Promise<DiscoveryRun> {
  return apiFetch<DiscoveryRun>("/api/v1/market-discovery/runs", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function getDiscoveryRun(id: string): Promise<DiscoveryRun> {
  return apiFetch<DiscoveryRun>(`/api/v1/market-discovery/runs/${id}`);
}

// Phase 27 — thesis / market-segment discovery. Creates a run from a
// natural-language thesis; the backend generates a bounded universe and scans
// it in the background (poll getDiscoveryRun for progress). Internal only.
export async function createThesisDiscoveryRun(
  payload: ThesisDiscoveryRunCreate,
): Promise<DiscoveryRun> {
  return apiFetch<DiscoveryRun>("/api/v1/market-discovery/thesis-runs", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

// Phase 27.1B — themes/sectors the thesis parser supports, plus example
// queries. Backed by the parser + curated registry so the UI can never offer a
// theme that yields an empty universe.
export async function listSupportedThemes(): Promise<SupportedThemesResponse> {
  return apiFetch<SupportedThemesResponse>(
    "/api/v1/market-discovery/supported-themes",
  );
}

// Phase 27.1C — canonical Region/Country/Sector/Industry selector options. The
// admin UI renders these as searchable selects; values outside them are rejected.
export async function listSupportedFilters(): Promise<SupportedFiltersResponse> {
  return apiFetch<SupportedFiltersResponse>(
    "/api/v1/market-discovery/supported-filters",
  );
}

// Phase 27.1C — parse a thesis for selector auto-fill. Does NOT create a run;
// pure preview/autofill of the detected Region/Country/Sector.
export async function parseThesis(
  thesis: string,
  industryKeywords?: string[],
): Promise<ParseThesisResponse> {
  // V3.21.1 — the "Segment keywords" are previewed exactly as a run reads them.
  const body =
    industryKeywords && industryKeywords.length
      ? { thesis, industry_keywords: industryKeywords }
      : { thesis };
  return apiFetch<ParseThesisResponse>(
    "/api/v1/market-discovery/parse-thesis",
    { method: "POST", body: JSON.stringify(body) },
  );
}

export async function listDiscoveryCandidates(
  runId: string,
  params: Record<string, string> = {},
): Promise<DiscoveryCandidateListResponse> {
  const search = new URLSearchParams(params).toString();
  const suffix = search ? `?${search}` : "";
  return apiFetch<DiscoveryCandidateListResponse>(
    `/api/v1/market-discovery/runs/${runId}/candidates${suffix}`,
  );
}

export async function getDiscoveryCandidate(
  candidateId: string,
): Promise<DiscoveryCandidateDetail> {
  return apiFetch<DiscoveryCandidateDetail>(
    `/api/v1/market-discovery/candidates/${candidateId}`,
  );
}

// Starts the ASYNC full-analysis job. Returns immediately (HTTP 202) with a
// job envelope in "pending" — it does NOT wait for the LLM council. Poll
// getCandidateAnalysisJob() for progress and the final report link.
export async function runCandidateAnalysis(
  candidateId: string,
  options?: { force?: boolean },
): Promise<RunCandidateAnalysisResponse> {
  const query = options?.force ? "?force=true" : "";
  return apiFetch<RunCandidateAnalysisResponse>(
    `/api/v1/market-discovery/candidates/${candidateId}/run-analysis${query}`,
    { method: "POST" },
  );
}

// Current full-analysis job state for ONE candidate. Strictly candidate-scoped
// — never a global-latest or cross-candidate report lookup.
export async function getCandidateAnalysisJob(
  candidateId: string,
): Promise<RunCandidateAnalysisResponse> {
  return apiFetch<RunCandidateAnalysisResponse>(
    `/api/v1/market-discovery/candidates/${candidateId}/analysis-job`,
  );
}

// ---------------------------------------------------------------------------
// Async company research — the product front door
// ---------------------------------------------------------------------------
//
// Starts the research job and returns immediately (HTTP 202) with the job
// envelope in "pending". It does NOT wait for the pipeline: that is the whole
// point, because waiting is what produced the live 502/504. Poll
// getCompanyResearchJob() for the stage and the final report link.
export async function startCompanyResearchJob(
  payload: CompanyResearchJobCreate,
): Promise<CompanyResearchJob> {
  return apiFetch<CompanyResearchJob>("/api/v1/company-research/jobs", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function getCompanyResearchJob(
  jobId: string,
): Promise<CompanyResearchJob> {
  return apiFetch<CompanyResearchJob>(
    `/api/v1/company-research/jobs/${jobId}`,
  );
}

// The most recent research job for ONE company. This is how a refreshed page
// finds a run it started — the job id is not only in the browser. Company-
// scoped: never a global-latest lookup. Answers 404 when there is none, which
// is a normal state.
export async function getLatestCompanyResearchJob(
  companyId: string,
): Promise<CompanyResearchJob> {
  return apiFetch<CompanyResearchJob>(
    `/api/v1/company-research/jobs?company_id=${encodeURIComponent(companyId)}`,
  );
}

// Phase 28B — run-level LLM discovery council review (manual admin-triggered).
export async function runDiscoveryCouncilReview(
  runId: string,
): Promise<DiscoveryCouncilReview> {
  return apiFetch<DiscoveryCouncilReview>(
    `/api/v1/market-discovery/runs/${runId}/council-review`,
    { method: "POST" },
  );
}

export async function getDiscoveryCouncilReview(
  runId: string,
): Promise<DiscoveryCouncilReview> {
  return apiFetch<DiscoveryCouncilReview>(
    `/api/v1/market-discovery/runs/${runId}/council-review`,
  );
}

// Phase 32A Slice 6D — Deep Field Review (manual admin-triggered, async).
// A SEPARATE council from the discovery council above: it compares the
// ALREADY-COMPLETED analyses of this run's candidates and produces an internal
// research-priority shortlist. Never a recommendation.
export async function runFieldReview(runId: string): Promise<FieldReview> {
  return apiFetch<FieldReview>(
    `/api/v1/discovery-runs/${runId}/field-review`,
    { method: "POST" },
  );
}

export async function getFieldReview(runId: string): Promise<FieldReview> {
  return apiFetch<FieldReview>(`/api/v1/discovery-runs/${runId}/field-review`);
}

// The SINGLE authoritative answer to "which candidates could be compared now?".
// The client must never re-derive this from the candidate list: a non-NULL
// analysis_report_id is not enough (the linked report must also exist, be FINAL
// and be schema-valid), and guessing is what made the admin stats disagree with
// the backend.
export async function getFieldReviewEligibility(
  runId: string,
): Promise<FieldReviewEligibility> {
  return apiFetch<FieldReviewEligibility>(
    `/api/v1/discovery-runs/${runId}/field-review-eligibility`,
  );
}

// ── Source Registry + Connector Framework (Phase 29A) ──────────────────────

export async function fetchSourceRegistry(): Promise<SourceRegistryResponse> {
  return apiFetch<SourceRegistryResponse>("/api/v1/sources/registry");
}

export async function fetchSourceHealth(): Promise<SourceHealthResponse> {
  return apiFetch<SourceHealthResponse>("/api/v1/sources/health");
}

// ── Source Evidence Preview (Phase 29B) ────────────────────────────────────

export async function previewSourceEvidence(
  data: EvidencePreviewRequest,
): Promise<EvidencePreviewResponse> {
  return apiFetch<EvidencePreviewResponse>("/api/v1/sources/evidence-preview", {
    method: "POST",
    body: JSON.stringify(data),
  });
}

// --- V3.17.5: the research-escalation queue -------------------------------

export async function fetchResearchDecisions(params?: {
  status?: string;
  open?: boolean;
  companyId?: string;
  limit?: number;
}): Promise<ResearchDecisionList> {
  const q = new URLSearchParams();
  if (params?.status) q.set("status", params.status);
  if (params?.open) q.set("open", "true");
  if (params?.companyId) q.set("company_id", params.companyId);
  q.set("limit", String(params?.limit ?? 50));
  return apiFetch<ResearchDecisionList>(`/api/v1/research-decisions?${q}`);
}

export async function fetchResearchDecision(
  id: string,
): Promise<ResearchDecision> {
  return apiFetch<ResearchDecision>(`/api/v1/research-decisions/${id}`);
}

export async function cancelResearchDecision(
  id: string,
): Promise<ResearchDecision> {
  return apiFetch<ResearchDecision>(
    `/api/v1/research-decisions/${id}/cancel`,
    { method: "POST" },
  );
}

export async function escalateDiscoveryRun(
  runId: string,
): Promise<EscalateResponse> {
  return apiFetch<EscalateResponse>(
    `/api/v1/market-discovery/runs/${runId}/escalate`,
    { method: "POST" },
  );
}

// --- Open-web W8a: the web research audit (admin read-only) ----------------

/** The two audit scopes as URL segments, matching the backend routes. */
export const WEB_RESEARCH_AUDIT_SCOPES = ["jobs", "discovery-runs"] as const;
export type WebResearchAuditPathScope =
  (typeof WEB_RESEARCH_AUDIT_SCOPES)[number];

export function isWebResearchAuditPathScope(
  value: string,
): value is WebResearchAuditPathScope {
  return (WEB_RESEARCH_AUDIT_SCOPES as readonly string[]).includes(value);
}

/**
 * Every query, result and fetch attempt for one research job or discovery run.
 * Throws `ApiError` with 404 (no such job/run) or 503 (migration 042 missing
 * here — a schema state, not "no searches").
 */
export async function fetchWebResearchAudit(
  scope: WebResearchAuditPathScope,
  id: string,
): Promise<WebResearchAudit> {
  return apiFetch<WebResearchAudit>(
    `/api/v1/admin/web-research/${scope}/${encodeURIComponent(id)}`,
  );
}
