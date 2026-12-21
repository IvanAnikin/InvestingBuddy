import fs from "node:fs";
import { expect, test as base } from "@playwright/test";
import { adminTest as test } from "../support/auth";
import producerPayload from "../fixtures/professional-research-payload.json";
import briefBlock from "../fixtures/investor-brief-block.json";
import { readV3Research } from "../../src/components/research/v3Research";
import {
  investorBriefFromSourceSummary,
  isFactLabel,
  multipleText,
  readInvestorBriefBlock,
  scatterPoints,
  stripLabels,
  valuationComputed,
} from "../../src/components/research/investorBriefBlock";
import {
  buildInvestorBrief,
  buildKpis,
  cleanSummarySentence,
  companyQuestions,
  dedupeByFigures,
  isReportedResult,
  rankRisks,
  readerText,
  selectCatalysts,
} from "../../src/components/pdf/investorBrief";
import type { Report, ReportMarketData } from "../../src/types/api";

/**
 * V3.23 (ADR-133) — the investor brief for an analyst reader.
 *
 * The analyst's feedback (docs/v3.23-investor-brief-spec.md §1): catalysts and risks as
 * connected paragraphs, a plain description of the company and its competitors, a
 * relative valuation, and no finding labels in the PDF. The pure parts are tested on
 * their own; the page and the PDF button are tested against the mock backend.
 */

const BRIEF_REPORT_ID = "00000000-0000-0000-0000-000000023b01";
const PRO_REPORT_ID = "00000000-0000-0000-0000-0000000000f8";

/* ── The texts of the two briefs Michal read (TCMD 9443130f, RPD ac49bedb) ────────── */

const TCMD_F33 =
  "Tactile's FY2026 guidance is total revenue of $360M-$366M (~9-11% growth vs $329.5M in 2025) and Adjusted EBITDA of $50M-$52M, raised from $49M-$51M; the guidance period ends December 31, 2026.";
const TCMD_F35 =
  "At September 30, 2026, $12.5M of the company's $25.0M share repurchase program remained available; the program expires November 3, 2027.";
const TCMD_F36 =
  "Tactile Systems guided FY2026 total revenue of $360-366 million, ~9%-11% growth year-over-year, versus total revenue of $329.5 million in 2025.";
const TCMD_F37 =
  "Company now expects FY2026 Adjusted EBITDA of $50-52 million versus $44.8 million in 2025; prior 2026 guidance was $49-51 million.";
const RPD_F16 = "Rapid7's Q3 2026 results release reported ARR of $820 million and total revenue of $212 million.";
const RPD_F17 = "Same release: product subscriptions revenue $206 million; operating cash flow $30.1 million; free cash flow $26.5 million.";
const RPD_F18 =
  "Inducement PSUs tied to managed MDR and SIEM ARR goals have two measurement and vesting dates through March 31, 2029.";
const RPD_F19 = "Rapid7 lists a restructuring plan and development of an AI-first service model and Autonomous SOC as forward-looking items.";

const LABEL_RE = /[[(]\s*F\d/;

base.describe("investor brief — pure parts", () => {
  base("platform facts (F901+) are read apart from findings; competitor rows keep the SEC name", () => {
    const block = readInvestorBriefBlock(briefBlock)!;
    expect(block.facts.map((f) => f.label)).toEqual(["F901", "F902"]);
    expect(block.facts[0].sourceUrl).toMatch(/^https:\/\/data\.sec\.gov\//);
    expect(block.facts[1].sourceUrl).toBeNull();
    expect(block.narratives.competition?.sentences[0].labels).toEqual(["F3", "F901", "F902"]);
    expect(block.narratives.competition?.text).not.toMatch(LABEL_RE);
    expect(isFactLabel("F901", block.facts)).toBe(true);
    expect(isFactLabel("F955", [])).toBe(true);
    expect(isFactLabel("F3", block.facts)).toBe(false);
    expect(block.competitors.rows[0]).toMatchObject({ name: "Freeport-McMoRan Inc", secName: "FREEPORT-MCMORAN INC" });
    expect(block.competitors.rows.find((r) => r.ticker === "TECK")?.valuationNote).toContain("unreadable");
    // A fact with a non-https URL keeps its text but no link; junk facts are dropped.
    const odd = readInvestorBriefBlock({ facts: [{ label: "F901", text: "x", source_url: "javascript:alert(1)" }, { label: 3 }, "x"] })!;
    expect(odd.facts).toEqual([{ label: "F901", text: "x", sourceUrl: null, kind: null }]);
  });

  base("a relative valuation without the subject's market cap shows its note, not a table", () => {
    const rvRaw = {
      state: "no_subject_market_cap",
      note: "No market capitalisation for the company: no close or no share count was found.",
      subject: { name: "Southern Copper Corp", ticker: "SCCO", role: "subject" },
      peers: [],
    };
    const block = readInvestorBriefBlock({ ...briefBlock, relative_valuation: rvRaw })!;
    expect(block.relativeValuation?.state).toBe("no_subject_market_cap");
    expect(valuationComputed(block.relativeValuation)).toBe(false);
    expect(valuationComputed(readInvestorBriefBlock(briefBlock)!.relativeValuation)).toBe(true);
    // The API marks a built table "computed" (staging, 2026-12-21): the table and KPIs must show.
    const computed = readInvestorBriefBlock({ ...briefBlock, relative_valuation: { ...briefBlock.relative_valuation, state: "computed" } })!;
    expect(valuationComputed(computed.relativeValuation)).toBe(true);
    const payload = structuredClone(producerPayload) as Record<string, unknown>;
    payload.investor_brief = { ...structuredClone(briefBlock), relative_valuation: rvRaw, narratives: { ...briefBlock.narratives, valuation: null } };
    const sourceSummary = { v3_research: { research_run_id: "r1", professional_research: payload } };
    const research = readV3Research(sourceSummary)!.professionalResearch!;
    const report = { id: "r", created_at: "2026-12-01T10:00:00Z", source_summary_json: sourceSummary } as unknown as Report;
    const brief = buildInvestorBrief(report, research, null, null);
    expect(brief.valuation.table).toBeNull();
    expect(brief.valuation.scatter).toEqual([]);
    expect(brief.valuation.text).toBe(rvRaw.note);
    expect(brief.kpis[2]).toMatchObject({ label: "EV/Sales (TTM)", value: "—" });
  });

  base("stripLabels removes every label group the producer writes", () => {
    const text =
      "Legal risks from prior qui tam lawsuits were resolved with dismissal of claims against the company. [F86, F87, F88, F89, F25, F74] Financially it holds net cash (F46; F48) and [F5].";
    const out = stripLabels(text);
    expect(out).not.toMatch(LABEL_RE);
    expect(out).toBe(
      "Legal risks from prior qui tam lawsuits were resolved with dismissal of claims against the company. Financially it holds net cash and.",
    );
  });

  base("internal notes and pointers to a table the PDF lacks are removed", () => {
    expect(
      readerText(
        "[figures for FY2025; the issuer's newer 10-Q of 2026-11-04 is held] Financially, the company carries long-term debt. [F24, F25]",
      ),
    ).toBe("Financially, the company carries long-term debt.");
    expect(
      cleanSummarySentence(
        "In the newest reported quarter revenue rose, operating profit fell and net income fell against the same quarter a year earlier; the figures are in the newest-period table. [F5, F11]",
      ),
    ).toBe(
      "In the newest reported quarter revenue rose, operating profit fell and net income fell against the same quarter a year earlier.",
    );
    expect(cleanSummarySentence("Thesis tested: US small-cap cybersecurity software")).toBeNull();
    expect(cleanSummarySentence("Within the size band and the size mandate.")).toBeNull();
  });

  base("the same guidance stated twice is printed once (TCMD F33 / F36)", () => {
    const items = [TCMD_F33, TCMD_F35, TCMD_F36, TCMD_F37].map((statement, i) => ({ statement, label: `F${[33, 35, 36, 37][i]}` }));
    const kept = dedupeByFigures(items).map((f) => f.label);
    expect(kept).toEqual(["F33", "F35", "F37"]);
  });

  base("reported results are not catalysts (RPD F16 / F17)", () => {
    expect(isReportedResult(RPD_F16)).toBe(true);
    expect(isReportedResult(RPD_F17)).toBe(true);
    expect(isReportedResult(RPD_F18)).toBe(false);
    expect(isReportedResult(TCMD_F33)).toBe(false);
    const kept = selectCatalysts([RPD_F18, RPD_F19, RPD_F16, RPD_F17].map((statement) => ({ statement })));
    expect(kept.map((k) => k.statement)).toEqual([RPD_F18, RPD_F19]);
  });

  base("a risk that only lists headings goes last", () => {
    const heading = "FY2025 10-K groups its risks under government regulation, compliance and legal, and financial condition headings.";
    const real = "Rapid7 lists integration of acquired Kenzo Security and failure to realise expected synergies as risks to its results.";
    const sized = "A $40.0m revolver matures on 31 July 2028.";
    expect(rankRisks([{ statement: heading }, { statement: real }, { statement: sized }]).map((r) => r.statement)).toEqual([sized, real, heading]);
  });

  base("only open questions about the company are printed", () => {
    const qs = [
      "What variables set revenue and margins across this industry (prices, volumes, input costs, capacity)?",
      "Does Rapid7 disclose net revenue retention for its cloud customers?",
      "What does RPD pay for its Kenzo acquisition?",
    ];
    expect(companyQuestions(qs, "Rapid7, Inc.", "RPD")).toEqual([qs[1], qs[2]]);
    expect(companyQuestions([qs[0]], "Tactile Systems Technology Inc", "TCMD")).toEqual([]);
  });

  base("the block parser reads the producer's shape and never throws", () => {
    const block = readInvestorBriefBlock(briefBlock);
    expect(block).not.toBeNull();
    expect(block!.profile?.city).toBe("Phoenix");
    expect(block!.narratives.company?.text).not.toMatch(LABEL_RE);
    expect(block!.narratives.risks?.sentences[0].labels).toEqual(["F4", "F5"]);
    expect(block!.narratives.risks?.sentences[0].text).not.toMatch(LABEL_RE);
    expect(block!.competitors.rows).toHaveLength(4);
    expect(block!.competitors.excluded[0].name).toBe("Codelco");
    const rv = block!.relativeValuation!;
    expect(rv.subject.role).toBe("subject");
    expect(rv.peers).toHaveLength(3);
    expect(multipleText(rv.subject, "ev_sales")).toBe("9.1x");
    expect(multipleText(rv.peers[2], "ev_fcf")).toBe("n/m");
    expect(rv.mediansN.ev_fcf).toBe(2);
    expect(scatterPoints(rv)).toHaveLength(4);
    // Wrong types are dropped, not trusted.
    for (const junk of [null, 3, "x", [], { relative_valuation: { subject: 5 } }, { narratives: { company: { text: 7 } } }]) {
      expect(() => readInvestorBriefBlock(junk)).not.toThrow();
    }
    expect(readInvestorBriefBlock({ relative_valuation: { subject: 5 } })?.relativeValuation).toBeNull();
    expect(investorBriefFromSourceSummary({ v3_research: { professional_research: { investor_brief: briefBlock } } })).not.toBeNull();
    expect(investorBriefFromSourceSummary({})).toBeNull();
  });
});

function researchWith(block: unknown | null) {
  const payload = structuredClone(producerPayload) as Record<string, unknown>;
  if (block) payload.investor_brief = structuredClone(block);
  const sourceSummary = { v3_research: { research_run_id: "r1", professional_research: payload } };
  const research = readV3Research(sourceSummary)!.professionalResearch!;
  const report = {
    id: "9443130f-4058-475a-8a89-faffdef2f552",
    title: "Fixture",
    created_at: "2026-12-01T10:00:00Z",
    review_status: "draft",
    source_summary_json: sourceSummary,
  } as unknown as Report;
  return { report, research };
}

const MARKET = {
  report_id: "x",
  subject: { name: "Southern Copper Corp", ticker: "SCCO", exchange: "US", cik: "1" },
  retrieved_at: "2026-12-21T10:00:00Z",
  price: {
    state: "ok", reason: null, currency: "USD", source: "EODHD end-of-day prices", source_url: "https://eodhd.com/api/eod/SCCO.US",
    source_tier: "T5_api_aggregator",
    points: [{ d: "2025-12-22", c: 100 }, { d: "2026-12-18", c: 120.5 }],
    first_date: "2025-12-22", last_date: "2026-12-18", last_close: 120.5, change_pct: 20.5, adjusted: true,
  },
  financials: { state: "ok", reason: null, currency: "USD", source: "SEC", source_tier: "T1", rows: [] },
  disclaimer: "",
} as unknown as ReportMarketData;

function everyString(v: unknown, out: string[] = []): string[] {
  if (typeof v === "string") out.push(v);
  else if (Array.isArray(v)) v.forEach((x) => everyString(x, out));
  else if (v && typeof v === "object") Object.values(v).forEach((x) => everyString(x, out));
  return out;
}

base.describe("investor brief — the view model the PDF prints", () => {
  base("with the block: profile, paragraphs, the valuation table, the fixed KPI set, no labels", () => {
    const { report, research } = researchWith(briefBlock);
    const brief = buildInvestorBrief(report, research, MARKET, "https://ib.example");
    expect(brief.location).toBe("Phoenix, AZ, United States");
    expect(brief.sector).toBe("Metal Mining (SIC 1000)");
    expect(brief.company).toContain("mines and smelts copper");
    expect(brief.competition.names).toContain("Freeport-McMoRan Inc (FCX)");
    expect(brief.catalysts.text).toContain("plans to raise copper output");
    expect(brief.risks.text).toContain("permits in Peru");
    expect(brief.kpis.map((k) => k.label)).toEqual([
      "Market cap", "Enterprise value", "EV/Sales (TTM)", "EV/EBITDA (TTM)", "Revenue (TTM)", "Last close",
    ]);
    expect(brief.kpis[0].value).toBe("USD 95.80bn");
    expect(brief.kpis[2].value).toBe("9.1x");
    expect(brief.kpis[2].sub).toBe("peer median 2.1x");
    const table = brief.valuation.table!;
    expect(table.rows.map((r) => r.kind)).toEqual(["subject", "peer", "peer", "peer", "median", "vs"]);
    expect(table.rows[3].marks).toContain("†");
    expect(table.rows[3].cells[5]).toBe("n/m");
    expect(table.footnotes.join(" ")).toContain("No debt tagged in filings; EV = market cap − cash.");
    expect(brief.valuation.scatter).toHaveLength(4);
    expect(brief.reportUrl).toBe(`https://ib.example/research/reports/${report.id}`);
    expect(brief.footnote).toContain("cited, finding by finding, in the online report");
    // P1/P2: nothing the PDF prints carries a label, a raw XBRL URL or the report UUID.
    const printed = everyString({ ...brief, reportId: "", reportUrl: "", footnote: brief.footnote.replace(brief.reportUrl, "") });
    for (const t of printed) {
      expect(t).not.toMatch(LABEL_RE);
      expect(t).not.toContain("data.sec.gov/api/xbrl");
      expect(t).not.toContain(report.id);
    }
  });

  base("without the block: the old report still prints, cleaned", () => {
    const { report, research } = researchWith(null);
    const brief = buildInvestorBrief(report, research, MARKET, null);
    expect(brief.company).toBeNull();
    expect(brief.valuation.table).toBeNull();
    expect(brief.competition.text).toBeNull();
    expect(brief.kpis).toHaveLength(6);
    expect(brief.kpis[1]).toMatchObject({ label: "Enterprise value", value: "—", sub: "not computed" });
    expect(brief.kpis[5].value).toBe("120.50 USD");
    for (const t of everyString({ ...brief, reportId: "" })) expect(t).not.toMatch(LABEL_RE);
    // The generic playbook question about "this industry" is not printed.
    expect(brief.openQuestions.every((q) => /southern|copper|scco/i.test(q))).toBe(true);
  });

  base("KPIs say why a figure is missing instead of printing zero", () => {
    const { research } = researchWith(null);
    const kpis = buildKpis(research, null, null);
    for (const k of kpis) expect(k.value).not.toMatch(/(^|\s)0(\.0+)?(x|%)?$/);
    expect(kpis[5]).toMatchObject({ label: "Last close", value: "—", sub: "market data not loaded" });
  });
});

async function readPdf(path: string | null): Promise<Buffer> {
  expect(path).not.toBeNull();
  return fs.readFileSync(path as string);
}

const MARKET_ROUTE = (id: string) => `**/api/admin/proxy/api/v1/reports/${id}/market-data`;

test.describe("investor brief — page and PDF", () => {
  // The PDF is built in the browser; the first build compiles the PDF chunk in dev.
  test.describe.configure({ timeout: 90_000 });

  test("the report page shows the company, competitors and the relative valuation, with labels", async ({ page }) => {
    await page.route(MARKET_ROUTE(BRIEF_REPORT_ID), (route) =>
      route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ ...MARKET, report_id: BRIEF_REPORT_ID }) }),
    );
    await page.goto(`/research/reports/${BRIEF_REPORT_ID}`);
    const company = page.getByTestId("investor-brief-company");
    await expect(company).toContainText("Company at a glance");
    await expect(company).toContainText("Phoenix, AZ, United States");
    await expect(company.getByTestId("finding-ref").first()).toHaveText("F2");
    // Platform facts link to their source (or explain themselves), never to a finding.
    const factRefs = page.getByTestId("investor-brief-competition-text").getByTestId("fact-ref");
    await expect(factRefs).toHaveCount(2);
    await expect(factRefs.first()).toHaveAttribute("href", /^https:\/\/data\.sec\.gov\//);
    await expect(factRefs.nth(1)).toHaveAttribute("title", "Peer median EBIT margin over 3 peers: 30.2%.");
    const competition = page.getByTestId("investor-brief-competition");
    await expect(competition.getByTestId("competitor-origin").first()).toHaveText("named by the company in its 10-K");
    await expect(competition.getByTestId("competitor-excluded")).toContainText("1 name(s) not used");
    await expect(competition.getByTestId("competitor-valuation-note")).toContainText("unreadable");
    const valuation = page.getByTestId("investor-brief-valuation");
    await expect(valuation.getByTestId("relative-valuation-subject")).toContainText("9.1x");
    await expect(valuation.getByTestId("relative-valuation-peer")).toHaveCount(3);
    await expect(valuation.getByTestId("relative-valuation-median")).toContainText("2.1x");
    await expect(valuation.getByTestId("relative-valuation-scatter")).toBeVisible();
    await expect(page.getByTestId("investor-brief-risks-text")).toContainText("permits in Peru");

    const [download] = await Promise.all([page.waitForEvent("download"), page.getByTestId("report-pdf-download").click()]);
    const pdf = await readPdf(await download.path());
    expect(pdf.subarray(0, 5).toString()).toBe("%PDF-");
    expect(pdf.length).toBeGreaterThan(10_000);
  });

  test("a report without the block shows none of the new sections and still downloads", async ({ page }) => {
    await page.route(MARKET_ROUTE(PRO_REPORT_ID), (route) =>
      route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ ...MARKET, report_id: PRO_REPORT_ID }) }),
    );
    await page.goto(`/research/reports/${PRO_REPORT_ID}`);
    await expect(page.getByTestId("professional-research")).toBeVisible();
    await expect(page.getByTestId("investor-brief-company")).toHaveCount(0);
    await expect(page.getByTestId("investor-brief-valuation")).toHaveCount(0);
    const [download] = await Promise.all([page.waitForEvent("download"), page.getByTestId("report-pdf-download").click()]);
    expect((await readPdf(await download.path())).subarray(0, 5).toString()).toBe("%PDF-");
  });

  test("an admin starts a brief rebuild from the admin report page", async ({ page }) => {
    let calls = 0;
    await page.route(`**/api/admin/proxy/api/v1/admin/reports/${PRO_REPORT_ID}/rebuild-brief`, (route) => {
      calls += 1;
      expect(route.request().method()).toBe("POST");
      return route.fulfill({ status: 202, contentType: "application/json", body: JSON.stringify({ state: "queued", report_id: PRO_REPORT_ID }) });
    });
    await page.goto(`/admin/reports/${PRO_REPORT_ID}`);
    await page.getByTestId("rebuild-brief-button").click();
    await expect(page.getByTestId("rebuild-brief-status")).toHaveText("Rebuild started — refresh in a few minutes.");
    expect(calls).toBe(1);
  });

  test("a rebuild already running is said so", async ({ page }) => {
    await page.route(`**/api/admin/proxy/api/v1/admin/reports/${PRO_REPORT_ID}/rebuild-brief`, (route) =>
      route.fulfill({ status: 409, contentType: "application/json", body: JSON.stringify({ detail: "A brief rebuild is already running" }) }),
    );
    await page.goto(`/admin/reports/${PRO_REPORT_ID}`);
    await page.getByTestId("rebuild-brief-button").click();
    await expect(page.getByTestId("rebuild-brief-error")).toHaveText("A rebuild is already running for this report.");
  });
});
