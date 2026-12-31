import fs from "node:fs";
import { expect } from "@playwright/test";
import { adminTest as test } from "../support/auth";

/**
 * V3.24 (ADR-134) — share-price risk on the report page and in the investor PDF:
 * maximum drawdown, Value at Risk, expected shortfall and volatility, as the API gives
 * them. The market-data route is replaced; the PDF is downloaded on the real button.
 */

const PRO_REPORT_ID = "00000000-0000-0000-0000-0000000000f8";
const ROUTE = `**/api/admin/proxy/api/v1/reports/${PRO_REPORT_ID}/market-data`;

const points = Array.from({ length: 300 }, (_, i) => ({
  d: new Date(Date.UTC(2025, 10, 20) + i * 86_400_000).toISOString().slice(0, 10),
  c: 20 + Math.sin(i / 9) * 3,
}));

const WINDOW = {
  key: "1y",
  label: "Last 12 months",
  start_date: "2025-11-20",
  end_date: "2026-11-20",
  observations: 251,
  total_return_pct: -12.4,
  cagr_pct: -12.38,
  volatility_pct: 48.21,
  downside_deviation_pct: 33.05,
  max_drawdown: {
    pct: -41.37,
    peak_date: "2026-01-14",
    peak_close: 31.2,
    trough_date: "2026-07-02",
    trough_close: 18.29,
    recovery_date: null,
    days_peak_to_trough: 169,
    days_to_recover: null,
    recovered: false,
  },
  current_drawdown_pct: -22.5,
  var_95_1d_pct: 4.62,
  var_99_1d_pct: 8.9,
  es_95_1d_pct: 6.71,
  es_99_1d_pct: 11.02,
  var_95_10d_pct: 14.3,
  worst_day: { date: "2026-05-07", pct: -17.85 },
  best_day: { date: "2026-08-06", pct: 12.4 },
  up_days_pct: 48.61,
  calmar: -0.3,
};

const MARKET_DATA = {
  report_id: PRO_REPORT_ID,
  subject: { name: "Fixture Co", ticker: "FXT", exchange: "US", cik: "1" },
  retrieved_at: "2026-11-24T10:00:00Z",
  price: {
    state: "ok",
    currency: "USD",
    source: "EODHD end-of-day prices",
    points,
    first_date: points[0].d,
    last_date: points[points.length - 1].d,
    last_close: points[points.length - 1].c,
    change_pct: -3.1,
    adjusted: true,
    adjustment: "splits_and_dividends",
  },
  financials: { state: "unavailable", reason: "no_cik", rows: [] },
  risk: {
    state: "ok",
    currency: "USD",
    adjustment: "splits_and_dividends",
    source: "EODHD end-of-day prices",
    method: "Historical measures; not a forecast.",
    windows: [WINDOW, { ...WINDOW, key: "full", label: "All loaded history", start_date: "2024-11-20", observations: 502 }],
  },
};

test.describe("Share-price risk", () => {
  test("the report page shows the maximum drawdown and value at risk, and the PDF downloads", async ({ page }) => {
    await page.route(ROUTE, (route) =>
      route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(MARKET_DATA) }),
    );
    await page.goto(`/research/reports/${PRO_REPORT_ID}`);
    const risk = page.getByTestId("price-risk");
    await expect(risk).toBeVisible();
    await expect(risk).toContainText("Maximum drawdown");
    await expect(risk).toContainText("-41.37%");
    await expect(risk).toContainText("VaR 95%, 1 day");
    await expect(risk).toContainText("-4.62%");
    // One minus sign throughout; no glyph the PDF font lacks.
    await expect(risk).not.toContainText("−");
    await expect(risk).not.toContainText("√");
    await expect(risk).toContainText("Expected shortfall 99%, 1 day");
    await expect(risk).toContainText("not regained");
    await expect(risk).toContainText("All loaded history");
    await expect(page.getByTestId("price-risk-row")).toHaveCount(17);
    // The reader's example: 4.62% of 10,000 USD.
    await expect(page.getByTestId("price-risk-reading")).toContainText("a loss of at least 462 USD");
    await expect(page.getByTestId("price-risk-reading")).toContainText("had not regained that high");

    const [download] = await Promise.all([page.waitForEvent("download"), page.getByTestId("report-pdf-download").click()]);
    const pdf = fs.readFileSync((await download.path()) as string);
    expect(pdf.subarray(0, 5).toString()).toBe("%PDF-");
    expect(pdf.length).toBeGreaterThan(10_000);
  });

  test("an API without the risk block or a short history says why", async ({ page }) => {
    const older = { ...MARKET_DATA, risk: undefined };
    await page.route(ROUTE, (route) =>
      route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(older) }),
    );
    await page.goto(`/research/reports/${PRO_REPORT_ID}`);
    await expect(page.getByTestId("price-risk-unavailable")).toContainText("not available");

    const short = { ...MARKET_DATA, risk: { ...MARKET_DATA.risk, state: "unavailable", reason: "too_short", windows: [] } };
    await page.unroute(ROUTE);
    await page.route(ROUTE, (route) =>
      route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(short) }),
    );
    await page.reload();
    await expect(page.getByTestId("price-risk-unavailable")).toContainText("too short");
  });
});
