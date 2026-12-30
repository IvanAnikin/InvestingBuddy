/**
 * The investor brief PDF (V3.23, ADR-133): one company for an analyst reader.
 *
 * Page 1: who the company is, the key figures, what the research found, the price.
 * Page 2: filed results, the competitive position and the relative valuation.
 * Then:   share-price risk (maximum drawdown, VaR; ADR-134), catalysts and risks as paragraphs, company-specific open questions, the
 *         research state, one footnote pointing at the cited online report.
 *
 * No finding labels, finding metadata or raw source URLs are printed (P1, P2): the web
 * report holds them. Every section falls back when its block is absent, so an older
 * report still prints. Dark theme of the product.
 */

import type { ReactNode } from "react";
import { Document, Link, Page, Text, View } from "@react-pdf/renderer";
import type { Style } from "@react-pdf/types";
import { C, s } from "./theme";
import { FinancialBars, PriceChart, ValuationScatter } from "./charts";
import { day, pct } from "./format";
import type { InvestorBrief, Kpi, ValuationTable } from "./investorBrief";
import type { RiskTable } from "@/components/research/priceRisk";

const CONTENT_W = 595.28 - 72;

function KpiTile({ k, width }: { k: Kpi; width: number }) {
  const color = k.tone === "positive" ? C.positive : k.tone === "negative" ? C.negative : C.ink;
  return (
    <View style={[s.card, { width, padding: 7, marginBottom: 6, minHeight: 60 }]} wrap={false}>
      <Text style={[s.eyebrow, { fontSize: 6, letterSpacing: 0.9 }]}>{k.label}</Text>
      <Text style={{ fontSize: width < 95 ? (k.value.length > 9 ? 9.8 : 11) : 12.5, fontWeight: 600, color, marginTop: 3, lineHeight: 1.2 }}>{k.value}</Text>
      {k.sub ? <Text style={[s.small, { marginTop: 2, fontSize: 6.3 }]}>{k.sub}</Text> : null}
    </View>
  );
}

function Card({ title, children, width }: { title: string; children: ReactNode; width?: number }) {
  return (
    <View style={[s.card, { marginTop: 6 }, width ? { width } : {}]} wrap={false}>
      <Text style={[s.eyebrow, { color: C.ink2 }]}>{title}</Text>
      {children}
    </View>
  );
}

function Paragraph({ text }: { text: string }) {
  return <Text style={[s.body, { marginTop: 5, color: C.ink, lineHeight: 1.55 }]}>{text}</Text>;
}

/** A paragraph when the brief wrote one; otherwise the selected findings as a short list. */
function ProseOrList({ title, text, items, dot, empty }: { title: string; text: string | null; items: string[]; dot: string; empty: string }) {
  const row = (t: string, i: number) => (
    <View key={i} style={{ flexDirection: "row", marginBottom: 4 }} wrap={false}>
      <View style={{ width: 4, height: 4, borderRadius: 2, backgroundColor: dot, marginTop: 4, marginRight: 6 }} />
      {/* A fixed width, not flex: react-pdf measures a flexed text column before
          the page break and overlaps its lines on the next page. */}
      <View style={{ width: CONTENT_W - 10 }}>
        <Text style={s.body}>{t}</Text>
      </View>
    </View>
  );
  return (
    <View style={{ width: CONTENT_W }}>
      {/* The heading and its first lines never part: no heading at the foot of a page. */}
      <View wrap={false}>
        <Text style={s.h2}>{title}</Text>
        {text ? (
          <Text style={[s.body, { color: C.ink, lineHeight: 1.55 }]}>{text}</Text>
        ) : items.length === 0 ? (
          <Text style={s.small}>{empty}</Text>
        ) : (
          row(items[0], 0)
        )}
      </View>
      {!text && items.slice(1).map((t, i) => row(t, i + 1))}
    </View>
  );
}

function ChartCard({ title, caption, children }: { title: string; caption: string; children: ReactNode }) {
  return (
    <View style={[s.card, { marginTop: 6 }]} wrap={false}>
      <View style={{ flexDirection: "row", justifyContent: "space-between", marginBottom: 6 }}>
        <Text style={[s.eyebrow, { color: C.ink2 }]}>{title}</Text>
      </View>
      {children}
      <Text style={[s.small, { marginTop: 4 }]}>{caption}</Text>
    </View>
  );
}

/** Column widths: company name wide, figures narrow. */
function colWidths(n: number): number[] {
  const first = 128;
  const rest = (CONTENT_W - 20 - first) / (n - 1);
  return [first, ...Array.from({ length: n - 1 }, () => rest)];
}

function ValuationTableView({ table }: { table: ValuationTable }) {
  const widths = colWidths(table.columns.length);
  const cell = (t: string, i: number, style: Style = {}) => (
    <Text key={i} style={[{ width: widths[i], fontSize: 6.8, textAlign: i === 0 ? "left" : "right", paddingRight: i === 0 ? 4 : 2 }, style]}>
      {t}
    </Text>
  );
  return (
    <View>
      <View style={{ flexDirection: "row", borderBottomColor: C.lineStrong, borderBottomWidth: 0.75, paddingBottom: 3 }}>
        {table.columns.map((c, i) => cell(c, i, { color: C.ink3, fontWeight: 600, fontSize: 6.3 }))}
      </View>
      {table.rows.map((r, ri) => {
        const subject = r.kind === "subject";
        const summary = r.kind === "median" || r.kind === "vs";
        const color = subject ? C.accent : summary ? C.ink : C.ink2;
        return (
          <View
            key={ri}
            wrap={false}
            style={{
              flexDirection: "row",
              paddingVertical: 2.5,
              backgroundColor: subject ? C.accentQuiet : undefined,
              borderTopColor: r.kind === "median" ? C.lineStrong : C.line,
              borderTopWidth: r.kind === "median" ? 0.75 : ri === 0 ? 0 : 0.4,
            }}
          >
            {cell(`${r.name}${r.marks.length ? ` ${r.marks.filter((m) => m === "†").join("")}` : ""}`, 0, { color, fontWeight: subject || summary ? 600 : 400 })}
            {r.cells.map((c, i) => cell(c, i + 1, { color, fontWeight: subject ? 600 : 400 }))}
          </View>
        );
      })}
      {table.rows.some((r) => r.marks.some((m) => m !== "†")) && (
        <Text style={[s.small, { marginTop: 3 }]}>
          {table.rows
            .filter((r) => r.marks.some((m) => m !== "†"))
            .map((r) => `${r.name}: ${r.marks.filter((m) => m !== "†").join(", ")}`)
            .join(" · ")}
        </Text>
      )}
      <Text style={[s.small, { marginTop: 3 }]}>{[...table.footnotes, table.caption].join(" ")}</Text>
    </View>
  );
}

/** Share-price risk (ADR-134): measure, a short gloss, then one column per window. */
function RiskTableView({ table }: { table: RiskTable }) {
  const first = 190;
  const rest = (CONTENT_W - 20 - first) / table.columns.length;
  const cell = (t: string, w: number, style: Style = {}) => (
    <Text style={[{ width: w, fontSize: 6.8, textAlign: "right", paddingLeft: 4 }, style]}>{t}</Text>
  );
  return (
    <View>
      {table.reading ? <Text style={[s.body, { color: C.ink, lineHeight: 1.5, marginBottom: 6 }]}>{table.reading}</Text> : null}
      <View style={{ flexDirection: "row", borderBottomColor: C.lineStrong, borderBottomWidth: 0.75, paddingBottom: 3 }}>
        <Text style={{ width: first, fontSize: 6.3, color: C.ink3, fontWeight: 600 }}>Measure</Text>
        {table.columns.map((c) => (
          <Text key={c} style={{ width: rest, fontSize: 6.3, color: C.ink3, fontWeight: 600, textAlign: "right", paddingLeft: 4 }}>
            {c}
          </Text>
        ))}
      </View>
      {table.rows.map((r, ri) => (
        <View key={r.label} wrap={false} style={{ flexDirection: "row", paddingVertical: 2.2, borderTopColor: C.line, borderTopWidth: ri === 0 ? 0 : 0.4 }}>
          <Text style={{ width: first, fontSize: 6.8, color: C.ink }}>
            {r.label}
            <Text style={{ fontSize: 5.8, color: C.ink3 }}>{`  ${r.hint}`}</Text>
          </Text>
          {r.cells.map((c, i) => (
            <View key={i}>{cell(c, rest, { color: C.ink, fontWeight: r.label === "Maximum drawdown" || r.label.startsWith("VaR 95%, 1") ? 600 : 400 })}</View>
          ))}
        </View>
      ))}
      <Text style={[s.small, { marginTop: 4 }]}>{table.caption}</Text>
    </View>
  );
}

export default function InvestorBriefPdf({ brief, generatedAt }: { brief: InvestorBrief; generatedAt: string }) {
  const perRow = brief.kpis.length <= 6 ? brief.kpis.length : 4;
  const gap = 5;
  const tileW = (CONTENT_W - gap * (perRow - 1)) / perRow;
  const half = (CONTENT_W - 10) / 2;
  const hasBrief = Boolean(brief.company || brief.competition.text || brief.valuation.table);
  return (
    <Document title={`${brief.name} — investor brief`} author="InvestingBuddy" subject="Investor brief" creator="InvestingBuddy">
      <Page size="A4" style={s.page}>
        {/* First: react-pdf drops a fixed block that follows the flowing content. */}
        <View style={s.footer} fixed>
          <Text>{`InvestingBuddy · ${brief.name} · generated ${day(generatedAt)}`}</Text>
          <Text render={({ pageNumber, totalPages }) => `${pageNumber} / ${totalPages}`} />
        </View>

        {/* Header */}
        <View style={{ flexDirection: "row", justifyContent: "space-between", alignItems: "flex-start" }}>
          <View style={{ flex: 1 }}>
            <Text style={s.eyebrow}>Investor brief · InvestingBuddy research</Text>
            <Text style={s.title}>{brief.name}</Text>
            <Text style={s.subtitle}>
              {[brief.ticker, brief.exchange, brief.location].filter(Boolean).join(" · ")}
              {brief.reportDate ? `   ·   Report of ${day(brief.reportDate)}` : ""}
            </Text>
            {brief.sector ? <Text style={[s.small, { marginTop: 2 }]}>{brief.sector}</Text> : null}
            {brief.fromDiscovery ? (
              <Text style={[s.small, { marginTop: 2, color: C.ink3 }]}>{`From discovery: ${brief.fromDiscovery}`}</Text>
            ) : null}
          </View>
          <View style={{ alignItems: "flex-end" }}>
            <View style={{ backgroundColor: C.accentQuiet, borderRadius: 10, paddingVertical: 3, paddingHorizontal: 8 }}>
              <Text style={{ fontSize: 7, color: C.accent, fontWeight: 600 }}>
                {(brief.reviewStatus ?? "draft").replace(/_/g, " ").toUpperCase()} · HUMAN REVIEW REQUIRED
              </Text>
            </View>
          </View>
        </View>

        <View style={{ height: 0.75, backgroundColor: C.line, marginTop: 10, marginBottom: 8 }} />

        {/* KPIs: the fixed set (P3). */}
        <View style={{ flexDirection: "row", flexWrap: "wrap" }}>
          {brief.kpis.map((k, i) => (
            <View key={k.label} style={{ marginRight: (i + 1) % perRow === 0 ? 0 : gap }}>
              <KpiTile k={k} width={tileW} />
            </View>
          ))}
        </View>

        {brief.company ? (
          <Card title="Company at a glance">
            <Paragraph text={brief.company} />
          </Card>
        ) : null}

        {brief.summary ? (
          <Card title="Investment summary">
            <Paragraph text={brief.summary} />
          </Card>
        ) : null}

        {/* Price: all loaded history and the last 12 months side by side (ADR-131). */}
        {!brief.price.charts.some((c) => c.points.length >= 2) ? (
          <Text style={[s.small, { marginTop: 6 }]}>
            Share price: {brief.price.unavailable ?? "no price series available"}.
          </Text>
        ) : null}
        <View style={{ flexDirection: "row" }}>
          {brief.price.charts.filter((c) => c.points.length >= 2).map((c, i, shown) => {
            const cw = shown.length === 2 ? half : CONTENT_W;
            return (
              <View key={c.title} style={{ width: cw, marginRight: i === 0 && shown.length === 2 ? 10 : 0 }}>
                <ChartCard
                  title={c.change === null ? c.title : `${c.title} · ${pct(c.change)}`}
                  caption={c.range ? `${c.range} · ${brief.price.caption}` : brief.price.caption}
                >
                  <PriceChart
                    id={`pf${i}`}
                    points={c.points}
                    width={cw - 20}
                    height={hasBrief ? 100 : 112}
                    emptyText={brief.price.unavailable ?? "No price series available"}
                  />
                </ChartCard>
              </View>
            );
          })}
        </View>

        {/* Page 2 opens on the filed results when the brief has its own sections. */}
        <View style={{ flexDirection: "row", marginTop: 6 }} wrap={false}>
          {brief.financials.unavailable || brief.financials.rows.length === 0 ? null : (
          <View style={{ width: half, marginRight: 10 }}>
            <ChartCard title="Filed annual results" caption={brief.financials.caption}>
              <FinancialBars rows={brief.financials.unavailable ? [] : brief.financials.rows} width={half - 20} height={120} />
              <View style={{ flexDirection: "row", marginTop: 4 }}>
                <View style={{ width: 6, height: 6, backgroundColor: C.accent, borderRadius: 1, marginRight: 3, marginTop: 1 }} />
                <Text style={[s.small, { marginRight: 10 }]}>Revenue</Text>
                <View style={{ width: 6, height: 6, backgroundColor: C.positive, borderRadius: 1, marginRight: 3, marginTop: 1 }} />
                <Text style={s.small}>Net income (red when a loss)</Text>
              </View>
              {brief.financials.unavailable ? <Text style={[s.small, { marginTop: 2 }]}>{brief.financials.unavailable}</Text> : null}
            </ChartCard>
          </View>
          )}
          <View style={{ width: brief.financials.unavailable || brief.financials.rows.length === 0 ? CONTENT_W : half }}>
            {brief.latestPeriod ? (
              <Card title="Newest quarter">
                <Paragraph text={brief.latestPeriod} />
              </Card>
            ) : null}
            {brief.competition.text ? (
              <Card title="Competitive position">
                <Paragraph text={brief.competition.text} />
                {brief.competition.names.length ? (
                  <Text style={[s.small, { marginTop: 4 }]}>{`Competitors: ${brief.competition.names.join(", ")}`}</Text>
                ) : null}
              </Card>
            ) : brief.competition.names.length ? (
              <Card title="Competitors">
                <Paragraph text={brief.competition.names.join(", ")} />
              </Card>
            ) : null}
          </View>
        </View>

        {brief.valuation.table ? (
          <View style={[s.card, { marginTop: 6 }]} wrap={false}>
            <Text style={[s.eyebrow, { color: C.ink2, marginBottom: 6 }]}>Relative valuation</Text>
            <ValuationTableView table={brief.valuation.table} />
            <View style={{ flexDirection: "row", marginTop: 8 }}>
              {brief.valuation.scatter.length >= 4 ? (
                <View style={{ width: half - 10, marginRight: 10 }}>
                  <Text style={[s.small, { marginBottom: 3 }]}>EV/Sales against revenue growth · dashed: peer medians</Text>
                  <ValuationScatter points={brief.valuation.scatter} width={half - 10} height={128} />
                </View>
              ) : null}
              {brief.valuation.text ? (
                <View style={{ width: brief.valuation.scatter.length >= 4 ? half - 10 : CONTENT_W - 20 }}>
                  <Text style={[s.body, { color: C.ink, lineHeight: 1.55 }]}>{brief.valuation.text}</Text>
                </View>
              ) : null}
            </View>
          </View>
        ) : brief.valuation.text ? (
          <View style={[s.card, { marginTop: 6 }]} wrap={false}>
            <Text style={[s.eyebrow, { color: C.ink2, marginBottom: 6 }]}>Relative valuation</Text>
            <Text style={[s.body, { color: C.ink2, lineHeight: 1.55 }]}>{brief.valuation.text}</Text>
          </View>
        ) : null}

        <ProseOrList title="Catalysts" text={brief.catalysts.text} items={brief.catalysts.items} dot={C.accent} empty="No forward-looking event was established." />
        {brief.priceRisk.table ? (
          <View style={[s.card, { marginTop: 6 }]} wrap={false}>
            <Text style={[s.eyebrow, { color: C.ink2, marginBottom: 6 }]}>Share-price risk · maximum drawdown and value at risk</Text>
            <RiskTableView table={brief.priceRisk.table} />
          </View>
        ) : brief.priceRisk.unavailable ? (
          <Text style={[s.small, { marginTop: 6 }]}>{`Share-price risk: ${brief.priceRisk.unavailable}.`}</Text>
        ) : null}

        <ProseOrList title="Risks and case against" text={brief.risks.text} items={brief.risks.items} dot={C.negative} empty="No adverse finding was recorded." />

        {brief.openQuestions.length > 0 && (
          <View wrap={false}>
            <Text style={s.h2}>Open questions</Text>
            {brief.openQuestions.map((q, i) => (
              <Text key={i} style={[s.body, { marginBottom: 3 }]}>
                {`${i + 1}.  ${q}`}
              </Text>
            ))}
          </View>
        )}

        {/* Research state, footnote and disclaimer stay together: never a page of their own. */}
        <View wrap={false}>
          <Text style={s.h2}>Research state</Text>
          <Text style={s.body}>{brief.researchState.verdict ?? "No verdict was reached in this report."}</Text>
          {brief.researchState.detail ? <Text style={[s.small, { marginTop: 3 }]}>{brief.researchState.detail}</Text> : null}
          <Text style={[s.small, { marginTop: 8 }]}>{brief.footnote}</Text>
          {brief.reportUrl.startsWith("http") ? (
            <Link src={brief.reportUrl} style={{ fontSize: 7, color: C.accent, textDecoration: "none", marginTop: 2 }}>
              {brief.reportUrl}
            </Link>
          ) : null}
          <View style={[s.card, { marginTop: 8, backgroundColor: C.surfaceRaised }]}>
            <Text style={[s.small, { color: C.ink2 }]}>{brief.disclaimer}</Text>
          </View>
        </View>
      </Page>
    </Document>
  );
}
