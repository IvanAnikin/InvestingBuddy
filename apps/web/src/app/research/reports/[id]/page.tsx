import Link from "next/link";
import { ReportPdfButton } from "@/components/pdf/PdfDownloadButtons";
import { notFound } from "next/navigation";
import Surface from "@/components/product/Surface";
import MarkdownReportPreview from "@/components/reports/MarkdownReportPreview";
import BusinessQuality from "@/components/research/report/BusinessQuality";
import ChairSynthesis from "@/components/research/report/ChairSynthesis";
import EvidenceDisclosure from "@/components/research/report/EvidenceDisclosure";
import InvestmentSummary from "@/components/research/report/InvestmentSummary";
import KeyFinancials from "@/components/research/report/KeyFinancials";
import OpenQuestions from "@/components/research/report/OpenQuestions";
import ProfessionalResearchReport from "@/components/research/report/ProfessionalResearchReport";
import PriceHistoryChart from "@/components/research/report/PriceHistoryChart";
import RecentDevelopments from "@/components/research/report/RecentDevelopments";
import RedTeam from "@/components/research/report/RedTeam";
import ResilienceExposure from "@/components/research/report/ResilienceExposure";
import ResearchConfidence from "@/components/research/report/ResearchConfidence";
import ResearchCouncil from "@/components/research/report/ResearchCouncil";
import V3ResearchPanel from "@/components/research/report/V3ResearchPanel";
import NarrativeSection from "@/components/research/NarrativeSection";
import ReportHeader from "@/components/research/ReportHeader";
import ResearchStatusBadge, {
  evidenceWord,
} from "@/components/research/ResearchStatusBadge";
import TrendChart from "@/components/research/TrendChart";
import {
  buildResearchReportView,
  readCouncilMetadata,
  relabelPreRevenue,
} from "@/components/research/reportView";
import {
  buildInvestmentCases,
  buildInvestorReportView,
  buildResearchConfidence,
  findAgent,
  metricDirections,
  reconcileCouncilNumbers,
} from "@/components/research/reportSections";
import { readServerVerification } from "@/components/research/numericConsistency";
import { readV3Research } from "@/components/research/v3Research";
import { collectWebSources } from "@/components/research/webEvidence";
import {
  reconcileConcernTexts,
  reconcileMissingItems,
  reconcileOpenQuestions,
} from "@/components/research/gapReconciliation";
import {
  buildResearchLinkState,
  NO_RESEARCH_LINK,
  type ResearchLinkState,
} from "@/components/research/reportResolution";
import { fetchReportPrimaryDocuments } from "@/lib/api";
import { getServerSession } from "@/lib/auth/server";
import type { AdminSession } from "@/lib/auth/session";
import { listReadableReports, readableReport } from "@/lib/researchAccess";
import type { Report, ReportPrimaryDocumentsResponse } from "@/types/api";
import AddToListButtons from "@/components/watchlists/AddToListButtons";
import SimulatePurchaseButton from "@/components/portfolio/SimulatePurchaseButton";

export const dynamic = "force-dynamic";

export const metadata = {
  title: "Research report — InvestingBuddy",
};

// A report with no ingestion activity returns an honest all-zero response, so a
// thrown error here means the fetch itself failed. Degrade to null rather than
// breaking the page — the evidence panel then simply has no document list.
async function getPrimaryDocuments(
  id: string,
): Promise<ReportPrimaryDocumentsResponse | null> {
  try {
    return await fetchReportPrimaryDocuments(id);
  } catch {
    return null;
  }
}

/**
 * Where this report sits among its company's other reports.
 *
 * A reader who opens a legacy or superseded artefact must not be stranded in
 * it. Resolving that needs the company's own report list — a scoped read, not
 * the global newest report, and not a guess from the title.
 */
async function getResearchLink(
  viewer: AdminSession | null,
  report: Report,
): Promise<ResearchLinkState> {
  if (!report.company_id) {
    return buildResearchLinkState(report, [report]);
  }
  try {
    const cohort = await listReadableReports(viewer, 50, {
      companyId: report.company_id,
    });
    return buildResearchLinkState(report, cohort.items);
  } catch {
    // Without the cohort nothing can be claimed about supersession, so nothing
    // is: the report renders as itself with no "current research" offer.
    return NO_RESEARCH_LINK;
  }
}

/**
 * Where a case came from, said plainly.
 *
 * A reader is entitled to know whether the argument in front of them is the
 * council's or the deterministic layer's — they are not the same kind of
 * claim, and a report that presents the second as the first is overstating
 * what was actually reasoned about.
 */
function caseFootnote(
  basis: "council" | "legacy" | "none",
  statedConfidence: string | null,
): string | undefined {
  const confidence = statedConfidence
    ? `Stated confidence: ${statedConfidence}.`
    : null;
  if (basis === "legacy") {
    return [
      "Assembled from the deterministic research layer — this report predates the council's structured case fields. The unedited original is on the technical report page.",
      confidence,
    ]
      .filter(Boolean)
      .join(" ");
  }
  return confidence ?? undefined;
}

export default async function ResearchReportPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  const session = await getServerSession();
  const member = session?.role === "member";
  const report = await readableReport(session, id);
  if (!report) notFound();

  const [primaryDocuments, link] = await Promise.all([
    getPrimaryDocuments(id),
    getResearchLink(session, report),
  ]);

  const council = readCouncilMetadata(report.source_summary_json);
  // The V3 research layer, when it ran. `null` for every report written before V3 and
  // every report written with the pipeline flag off — which is what keeps the existing
  // report rendering byte-for-byte unchanged.
  const v3 = readV3Research(report.source_summary_json);
  // The report assembled from the V3 ledger (V3.18.8). When it exists it IS the
  // research on this page and the V1 council's narrative sections are not rendered
  // beside it — two accounts of one company, built from different evidence, would
  // contradict each other. Absent (every earlier report), the page is unchanged.
  // A report with NO findings (the ledger had nothing to say) does not replace the V1
  // narrative: thirteen "not established" sections are not a better account than one.
  const professional =
    v3?.professionalResearch && v3.professionalResearch.findingCount > 0
      ? v3.professionalResearch
      : null;
  const view = buildResearchReportView(report, council);
  // Council prose and the canonical figures are two representations of the
  // same facts. Where they disagree the sentence is withheld and said to
  // conflict — never silently resolved in favour of one of them.
  // The server's verdict is canonical (V3.0 Slice 4): it is computed at report
  // assembly from the typed facts and persisted into the record an admin
  // approves. The browser guard below it stays as defence in depth — every
  // report generated before this existed has no server section, and report
  // content is persisted, so those can never gain one.
  // Passed as it IS — a markdown string — not cast to an object it never was. The cast
  // compiled and silently returned "no conflicts" for every report.
  const serverNumeric = readServerVerification(report.content_markdown);
  const reconciledInvestor = reconcileCouncilNumbers(
    buildInvestorReportView(report.content_markdown, council),
    view.snapshot,
    view.trends.series,
    serverNumeric,
  );
  // The V2 report was assembled before the V3 research ran. A council concern a V3
  // finding speaks to is ANNOTATED with that finding — never removed; a missing-
  // information field name a finding fully states is not listed as missing. The backend
  // decides; the page only applies its labels.
  const findingLabels = v3?.professionalResearch?.findingLabels ?? {};
  const investor = {
    ...reconciledInvestor,
    openQuestions: reconcileOpenQuestions(
      reconciledInvestor.openQuestions,
      v3?.gapReconciliation ?? null,
      findingLabels,
    ),
    routedLimitations: reconcileConcernTexts(
      reconciledInvestor.routedLimitations,
      v3?.gapReconciliation ?? null,
      findingLabels,
    ),
    recordGaps: reconcileConcernTexts(
      reconciledInvestor.recordGaps,
      v3?.gapReconciliation ?? null,
      findingLabels,
    ),
  };
  // Open-web W5/W8b: dated events the company web search stored, and every web source a
  // finding or event rests on. Both are empty for any report written before open-web
  // research, which is what keeps those reports rendering exactly as they did.
  const webDevelopments = investor.catalysts.webEvidence;
  const webSources = collectWebSources(
    (professional?.sections ?? []).flatMap((s) => (s.kind === "domain" ? [s] : [])),
    webDevelopments,
  );
  const reconciledMissing = reconcileMissingItems(
    view.missing.items,
    view.missing.total,
    v3?.gapReconciliation ?? null,
    findingLabels,
  );
  const missing = {
    ...reconciledMissing,
    items: relabelPreRevenue(reconciledMissing.items, view.snapshot.revenueStatus),
  };
  // The two cases, argued by the COUNCIL rather than lifted verbatim from the
  // deterministic layer. Built from the RECONCILED reading, so a numeric claim
  // the guard withheld cannot reappear here. A report whose council predates
  // the structured fields falls back to the deterministic narrative — routed
  // and translated, never raw.
  const cases = buildInvestmentCases(
    investor.reading,
    investor.agents,
    view.bull,
    view.bear,
  );
  const confidence = buildResearchConfidence(
    investor.risks,
    missing.total,
    investor.agents,
    // Record-completeness entries lifted out of the bear case and the chair's
    // open-question list. They are reported here, where they describe what
    // they actually describe, rather than as investment arguments.
    [...investor.recordGaps, ...view.narrativeRecordGaps, ...cases.recordGaps],
    [...investor.routedLimitations, ...cases.routedLimitations],
  );
  const isFinal = Boolean(report.final_report_version);

  // A newer structured report exists for this company and this is not it.
  const supersededBy =
    link.currentReportId && link.currentReportId !== report.id
      ? link.currentReportId
      : null;

  // ADR-082: the canonical research state's council status, when the run has one.
  const canonicalCouncilStatus =
    v3?.canonicalState?.councilStatusText ?? v3?.legacyCouncil?.statusText ?? null;
  const councilLine = canonicalCouncilStatus
    ? canonicalCouncilStatus
    : view.council.used
      ? `${view.council.completed} council agent${view.council.completed === 1 ? "" : "s"}`
      : "council did not run";

  const statusStrip = (
    <ResearchStatusBadge
      evidence={view.evidence.overall}
      humanReviewRequired={view.humanReviewRequired}
      extra={
        member ? undefined : <Link
          href={`/admin/reports/${report.id}`}
          className="text-xs text-[color:var(--ib-ink-3)] underline decoration-dotted underline-offset-4 hover:text-[color:var(--ib-ink-2)]"
        >
          Research diagnostics
        </Link>
      }
    />
  );

  return (
    <div className="ib-fade-up space-y-5">
      <nav aria-label="Breadcrumb">
        <Link
          href="/research/reports"
          className="text-sm text-[color:var(--ib-ink-3)] hover:text-[color:var(--ib-ink-2)]"
        >
          ← Research library
        </Link>
      </nav>

      <ReportHeader
        identity={view.identity}
        periods={view.snapshot.periods}
        annualState={view.snapshot.annualState}
        currentState={view.snapshot.currentState}
        council={view.council}
        evidenceWordLabel={
          view.evidence.overall ? evidenceWord(view.evidence.overall) : null
        }
        updatedAt={view.updatedAt}
        reportId={report.id}
        isFinal={isFinal}
        supersededBy={supersededBy}
        councilStatus={canonicalCouncilStatus}
      />

      {statusStrip}

      {report.company_id && (
        <div className="flex flex-wrap items-center gap-2">
          {!member && (
            <AddToListButtons
              companyId={report.company_id}
              source="report"
              note={`Report ${report.id}`}
              testIdPrefix="report-add"
            />
          )}
          <SimulatePurchaseButton
            companyId={report.company_id}
            origin="report"
            originReportId={report.id}
          />
        </div>
      )}

      {professional && (
        <div className="flex flex-wrap items-start gap-3 text-sm" data-testid="report-print-links">
          {!member && <ReportPdfButton reportId={id} />}
          <Link
            href={`/research/reports/${encodeURIComponent(id)}/print`}
            className="inline-flex items-center gap-2 rounded-lg border border-[color:var(--ib-line-strong)] px-3.5 py-2 text-sm text-[color:var(--ib-ink)] transition hover:bg-[color:var(--ib-surface-raised)]"
          >
            Print full report
          </Link>
        </div>
      )}

      {/* A report the pipeline never wrote structured content for cannot be
          rendered as structured research. It keeps its own honest view rather
          than being forced through a renderer that would show empty sections. */}
      {!view.structured ? (
        <>
          {professional && <ProfessionalResearchReport report={professional} webDevelopments={webDevelopments} />}
          {professional && !member && <PriceHistoryChart reportId={id} />}
          <Surface className="p-6">
            <p className="text-sm leading-relaxed text-[color:var(--ib-ink-2)]">
              {professional
                ? "The report generator wrote no structured content for this report. Its own text is shown below as stored, and the full record is in the technical view."
                : "This report has no structured research content — it predates the structured report format. Its original text is shown below, and the full record is in the technical view."}
            </p>
            <p className="mt-3">
              <Link
                href={`/admin/reports/${report.id}`}
                className="text-sm text-[color:var(--ib-ink-3)] underline underline-offset-4 hover:text-[color:var(--ib-ink-2)]"
              >
                Open the technical report
              </Link>
            </p>
          </Surface>
          {report.content_markdown && (
            <MarkdownReportPreview
              content={report.content_markdown}
              title="Report content"
            />
          )}
          {/* A V3 run attaches to the report regardless of whether the V2 generator
              produced structured content, so it must be reachable from this branch
              too — otherwise the research would exist and be unreadable. */}
          <V3ResearchPanel v3={v3} />
        </>
      ) : (
        <>
          {/* Evidence too thin for a full analysis: say so once, at the top,
              and let the sections below show what IS known. It speaks of the V1
              analysis sections, so it is not shown when those are not rendered. */}
          {view.thin && !professional && (
            <Surface
              className="border-amber-400/25 p-5"
              testId="thin-evidence-notice"
            >
              <p className="text-sm font-medium text-amber-200">
                Evidence is insufficient for a full company analysis
              </p>
              <p className="mt-2 max-w-3xl text-sm leading-relaxed text-[color:var(--ib-ink-2)]">
                What was found is shown below, together with what is missing.
                The analysis sections are omitted rather than presented empty —
                an argument built on evidence that does not exist is worse than
                no argument.
              </p>
            </Surface>
          )}

          {/* 1. The research itself, first. */}
          {professional ? (
            <ProfessionalResearchReport report={professional} webDevelopments={webDevelopments} />
          ) : (
            <InvestmentSummary
              chair={investor.chair}
              reading={investor.reading}
              summary={view.summary}
              evidenceWordLabel={
                view.evidence.overall ? evidenceWord(view.evidence.overall) : null
              }
              councilLine={councilLine}
            />
          )}

          {/* The share price over a period the reader picks (market data is admin-only). */}
          {professional && !member && <PriceHistoryChart reportId={id} />}

          {/* 2. The numbers. */}
          <KeyFinancials
            snapshot={view.snapshot}
            directions={metricDirections(view.trends.series)}
          />

          {/* 3. What changed over time. */}
          {view.trends.series.length > 0 && (
            <Surface
              as="section"
              className="p-6 sm:p-7"
              testId="historical-trends"
              id="trends"
            >
              <h2 className="text-lg font-semibold tracking-tight text-[color:var(--ib-ink)]">
                Historical performance
              </h2>
              <p className="mt-2 max-w-2xl text-sm leading-relaxed text-[color:var(--ib-ink-3)]">
                Reconstructed from the issuer&apos;s own multi-period tables.
                Historical only — nothing here is projected.
              </p>
              <ul className="mt-5 space-y-3">
                {view.trends.series.map((series, i) => (
                  <TrendChart
                    key={`${series.metric}-${series.scope}-${i}`}
                    series={series}
                  />
                ))}
              </ul>
              {view.trends.note && (
                <p className="ib-breakable mt-4 border-t border-[color:var(--ib-line)] pt-3 text-xs leading-relaxed text-[color:var(--ib-ink-3)]">
                  {view.trends.note}
                </p>
              )}
            </Surface>
          )}

          {/* 4–8. The V1 council's narrative — only when there is no professional
                 report, which covers the same ground from the V3 ledger. */}
          {!professional && (
            <>
              {/* 4. The business. */}
              {!view.thin && <BusinessQuality business={investor.businessQuality} />}

              {/* 5. What has happened lately. */}
              {!view.thin && (
                <RecentDevelopments
                  catalysts={investor.catalysts}
                  disclosures={view.disclosures}
                />
              )}

              {/* 6. The two cases. */}
              {!view.thin && (
                <div className="grid gap-5 lg:grid-cols-2">
                  <NarrativeSection
                    title="Bull case"
                    accent="positive"
                    groups={cases.bull.groups}
                    testId="bull-case"
                    emptyMessage="No bull-case argument was produced from the evidence available."
                    footnote={caseFootnote(cases.bull.basis, view.bullConfidence)}
                  />
                  <NarrativeSection
                    title="Bear case"
                    accent="negative"
                    groups={cases.bear.groups}
                    testId="bear-case"
                    emptyMessage="No bear-case argument was produced from the evidence available."
                    footnote={caseFootnote(cases.bear.basis, view.bearConfidence)}
                  />
                </div>
              )}

              {!view.thin && <ResilienceExposure reading={investor.reading} />}

              {/* 7. Risks to the BUSINESS. Research limitations are further down,
                     under research confidence, where they belong. */}
              {!view.thin && (
                <NarrativeSection
                  title="Key risks"
                  groups={investor.risks.company}
                  testId="risk-analysis"
                  id="risks"
                  emptyMessage="No risk to the business was recorded against the evidence in this report. That is an absence of analysis, not an absence of risk."
                  footnote={investor.risks.summary ?? undefined}
                />
              )}

              {/* 8. Who looked at it, and what each of them concluded. */}
              <ResearchCouncil
                council={view.council}
                agents={investor.agents}
                reportId={report.id}
                legacyLabel={v3?.legacyCouncil?.label ?? null}
              />

              {view.council.used && (
                <RedTeam redTeam={findAgent(investor.agents, "red_team")} />
              )}

              <ChairSynthesis
                chair={investor.chair}
                chairAgent={findAgent(investor.agents, "committee_chair")}
                reading={investor.reading}
              />

              <OpenQuestions questions={investor.openQuestions} />
            </>
          )}

          {/* 8b. The V3 research layer, when it ran. Placed after the V2 council and
                 before the confidence section because it IS research state, not a
                 conclusion. With a professional report above, it is that report's
                 technical record. */}
          <V3ResearchPanel v3={v3} />

          {/* 9. How far the evidence goes. */}
          <ResearchConfidence
            dimensions={view.evidence.dimensions}
            confidence={confidence}
            missingItems={missing.items}
            numericConflicts={investor.numericConflicts}
            reportId={report.id}
          />

          {/* 10. Source transparency, kept complete and kept collapsed. */}
          <EvidenceDisclosure
            primaryDocuments={primaryDocuments}
            disclosures={view.disclosures}
            appendix={view.appendix}
            channels={view.channels}
            reportId={report.id}
            webSources={webSources}
            documentsRead={v3?.canonicalState?.documentsRead ?? null}
            sourceNotes={[
              view.snapshot.currentPeriodNote,
              view.snapshot.statementsNote,
              view.snapshot.periods?.note ?? null,
            ].filter((n): n is string => Boolean(n))}
          />

          {/* Deterministic research memo next steps, when the backend flag that
              produces them is on. */}
          {view.nextSteps.length > 0 && (
            <Surface as="section" className="p-6 sm:p-7" testId="next-steps">
              <h2 className="text-lg font-semibold tracking-tight text-[color:var(--ib-ink)]">
                Research next steps
              </h2>
              <ul className="mt-4 space-y-2">
                {view.nextSteps.map((step, i) => (
                  <li
                    key={i}
                    className="flex gap-3 text-sm leading-relaxed text-[color:var(--ib-ink-2)]"
                  >
                    <span
                      aria-hidden="true"
                      className="mt-2.5 h-px w-3 shrink-0 bg-[color:var(--ib-line-strong)]"
                    />
                    <span className="ib-breakable">{step}</span>
                  </li>
                ))}
              </ul>
            </Surface>
          )}
        </>
      )}

      <p className="pt-2 text-xs leading-relaxed text-[color:var(--ib-ink-3)]">
        Internal research requiring human review.
        {!member && (<>{" "}The full technical record —
        raw report JSON, per-document excerpts, per-fact page and table
        location, validation flags and the review timeline — is on the{" "}
        <Link
          href={`/admin/reports/${report.id}`}
          className="underline underline-offset-4 hover:text-[color:var(--ib-ink-2)]"
        >
          technical report page
        </Link>
        .</>)}
      </p>
    </div>
  );
}
