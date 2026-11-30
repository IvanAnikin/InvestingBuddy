import { expect, test, type Page } from "@playwright/test";
import { adminTest, signInAsAdmin, signInAsMember, signIn, OUTSIDER_EMAIL } from "../support/auth";

/**
 * V3.22 — the member role and the simulated portfolio (ADR-124). The mock backend refuses
 * /api/v1/me without the user identity or WITH the admin one, as the rules require.
 */

const ME = "/api/me/proxy/api/v1/me";
const APPROVED = "00000000-0000-0000-0000-0000000022aa";
const DRAFT = "00000000-0000-0000-0000-000000000099";
const GAMMA = "c3000000-0000-4000-8000-0000000022c3";

type Sent = { method: string; url: string; body: unknown };
async function writes(page: Page): Promise<Sent[]> {
  const sent: Sent[] = [];
  await page.route("**/api/me/proxy/**", async (route) => {
    const r = route.request();
    if (r.method() !== "GET") sent.push({ method: r.method(), url: r.url(), body: r.postDataJSON() });
    await route.fallback();
  });
  return sent;
}

test.describe("V3.22 — roles", () => {
  const ADMIN_ONLY = ["/admin", "/admin/watchlists", "/research/company", "/research/discover", "/research/queue"];

  test("a member is kept out of the admin and steering pages", async ({ page }) => {
    await signInAsMember(page);
    for (const path of ADMIN_ONLY) {
      await page.goto(path);
      expect(new URL(page.url()).pathname, path).toBe("/unauthorized");
    }
    await expect(page.getByRole("link", { name: "My portfolio" })).toBeVisible();
  });

  test("a member cannot use the admin proxy, with any method", async ({ page }) => {
    await signInAsMember(page);
    for (const path of ["reports", "portfolios", "watchlists", "me/profile", "companies"]) {
      expect((await page.request.get(`/api/admin/proxy/api/v1/${path}`)).status(), path).toBe(403);
      expect((await page.request.post(`/api/admin/proxy/api/v1/${path}`, { data: {} })).status()).toBe(403);
    }
  });

  test("the user proxy reaches /me only and never carries the admin identity", async ({ page }) => {
    await signInAsMember(page);
    expect(await (await page.request.get(`${ME}/profile`)).json()).toEqual({ role: "member" });
    for (const path of [
      "/api/me/proxy/api/v1/reports",
      "/api/me/proxy/api/v1/me/../reports",
      "/api/me/proxy/api/v1/me/%2e%2e/reports",
      "/api/me/proxy/api/v1/me/%252e%252e/reports",
      "/api/me/proxy/api/v1/me%2f..%2freports",
      "/api/me/proxy/api/v1/metrics",
      // `fetch` drops tab, CR and LF before it resolves dot segments.
      ...["%09", "%0a", "%0d"].flatMap((c) => [
        `/api/me/proxy/api/v1/me/.${c}./reports`,
        `/api/me/proxy/api/v1/me/%2e${c}%2e/reports`,
        `/api/me/proxy/api/v1/me/${c}../reports`,
      ]),
      "/api/me/proxy/api/v1/me/..%5creports",
      "/api/me/proxy/api/v1/me/x%3f/../../reports",
    ]) {
      expect((await page.request.get(path)).status(), path).toBe(404);
    }
  });

  test("a spoofed identity header from the browser is ignored", async ({ page }) => {
    await signInAsMember(page);
    const res = await page.request.get(`${ME}/profile`, {
      headers: { "X-IB-User-Role": "admin", "X-IB-Admin-Email": "x@example.com" },
    });
    expect(await res.json()).toEqual({ role: "member" });
  });

  test("anonymous and outsider accounts reach nothing", async ({ page }) => {
    expect((await page.request.get(`${ME}/profile`)).status()).toBe(401);
    await page.goto("/account/portfolio");
    expect(new URL(page.url()).pathname).toBe("/login");
    await signIn(page, OUTSIDER_EMAIL);
    expect((await page.request.get(`${ME}/profile`)).status()).toBe(403);
    await page.goto("/account");
    expect(new URL(page.url()).pathname).toBe("/unauthorized");
  });

  test("signing in returns to the portfolio that was asked for", async ({ page }) => {
    await page.goto("/account/portfolio");
    await expect(page.getByRole("link", { name: /Sign in to Admin/ })).toHaveAttribute(
      "href",
      "/api/auth/github?callbackUrl=%2Faccount%2Fportfolio",
    );
    await page.locator("#email").fill("test-member@example.com");
    await page.getByRole("button", { name: /Continue/ }).click();
    await expect.poll(() => new URL(page.url()).pathname).toBe("/account/portfolio");
  });

  test("an admin has an account too", async ({ page }) => {
    await signInAsAdmin(page);
    expect(await (await page.request.get(`${ME}/profile`)).json()).toEqual({ role: "admin" });
    await page.goto("/account");
    await expect(page.getByTestId("account-role")).toContainText("Admin");
  });

  test("a member reads approved research only", async ({ page }) => {
    await signInAsMember(page);
    await page.goto("/research/reports");
    const links = page.locator('main a[href^="/research/reports/"]');
    await expect(links.first()).toHaveAttribute("href", `/research/reports/${APPROVED}`);
    expect(new Set(await links.evaluateAll((a) => a.map((x) => x.getAttribute("href"))))).toEqual(
      new Set([`/research/reports/${APPROVED}`]),
    );
    await expect(page.getByRole("link", { name: "Analyze a company" })).toHaveCount(0);
    for (const suffix of ["", "/print"]) {
      expect((await page.goto(`/research/reports/${DRAFT}${suffix}`))?.status()).toBe(404);
    }
    expect((await page.goto(`/research/reports/${APPROVED}`))?.status()).toBe(200);
    await expect(page.getByTestId("simulate-purchase")).toBeVisible();
    await expect(page.getByTestId("report-add-lists")).toHaveCount(0);
    await expect(page.locator('main a[href^="/admin"]:visible')).toHaveCount(0);
  });
});

test.describe("V3.22 — the portfolio", () => {
  test.beforeEach(async ({ page }) => {
    await signInAsMember(page);
  });

  test("ticks drive the headline, the line and the pie, and live in the URL", async ({ page }) => {
    await page.goto("/account/portfolio");
    const headline = page.getByTestId("portfolio-return");
    await expect(page.getByTestId("portfolio-row")).toHaveCount(3);
    await expect(headline).toHaveText("+12.0 %");
    await expect(page.getByTestId("pie-legend")).toHaveCount(2);
    await expect(page.getByTestId("portfolio-line")).toBeVisible();

    await page.getByTestId("select-open").click();
    await expect(headline).toHaveText("+3.0 %");
    await expect(page.getByTestId("portfolio-counts")).toContainText("2 open, 0 sold");
    expect(page.url()).toContain("t=b2000000.a1000000");
    await page.reload();
    await expect(headline).toHaveText("+3.0 %");

    await page.getByLabel("Count Beta Cables").uncheck();
    await expect(headline).toHaveText("+10.0 %");
    await expect(page.getByTestId("pie-legend")).toHaveText([/ALP\s*100.0 %/]);

    await page.getByTestId("row-only").nth(2).click();
    await expect(headline).toHaveText("+30.0 %");
    await expect(page.getByText("No open position is ticked.")).toBeVisible();

    await page.getByTestId("select-none").click();
    await expect(headline).toHaveText("—");
    await expect(page.getByTestId("portfolio-line")).toHaveCount(0);

    await page.getByTestId("select-all").click();
    await expect(headline).toHaveText("+12.0 %");
    expect(page.url()).not.toContain("t=");
  });

  test("the pie shows equal shares or shares by value", async ({ page }) => {
    await page.goto("/account/portfolio");
    await expect(page.getByTestId("pie-legend").first()).toContainText("50.0 %");
    await page.getByTestId("pie-value").click();
    await expect(page.getByTestId("pie-legend")).toHaveText([/ALP\s*53.4 %/, /BET\s*46.6 %/]);
  });

  test("a sale asks for the close, shows it, then sends that close", async ({ page }) => {
    const sent = await writes(page);
    await page.goto("/account/portfolio");
    await page.getByTestId("row-sell").first().click();
    await expect(page.getByTestId("row-sell-quote")).toHaveText("12.40 USD, close of 27 Nov 2026");
    expect(sent.filter((s) => s.url.endsWith("/sell"))).toHaveLength(0);
    await page.getByTestId("row-sell-confirm").click();
    await expect.poll(() => sent.length).toBe(2);
    expect(sent[0].body).toEqual({ trade_id: "b2000000-0000-4000-8000-0000000022b2" });
    expect(sent[1].url).toContain("/simulated/trades/b2000000-0000-4000-8000-0000000022b2/sell");
    expect(sent[1].body).toEqual({ expected_price_date: "2026-11-27" });
    await expect(page.getByTestId("row-sell-error")).toHaveCount(0);
  });

  test("a purchase by search", async ({ page }) => {
    const sent = await writes(page);
    await page.goto("/account/portfolio");
    await page.getByTestId("add-company").fill("pow");
    await page.getByTestId("add-company-buy").click();
    await page.getByTestId("add-company-buy-confirm").click();
    await expect.poll(() => sent.length).toBe(2);
    expect(sent[1].body).toMatchObject({
      company_id: "d4000000-0000-4000-8000-0000000022d4",
      expected_price_date: "2026-11-27",
      origin: "search",
    });
    await expect(page.getByTestId("add-company")).toHaveValue("");
  });

  test("a refused price is said, and nothing is bought", async ({ page }) => {
    await page.route("**/simulated/quote", (r) =>
      r.fulfill({ json: { state: "price_unavailable", open_trade_id: null, price_date: null } }));
    const sent = await writes(page);
    await page.goto("/account/portfolio");
    await page.getByTestId("add-company").fill("powl");
    await page.getByTestId("add-company-buy").click();
    await expect(page.getByTestId("add-company-buy-error")).toContainText("No end-of-day price");
    expect(sent.filter((s) => s.url.endsWith("/trades"))).toHaveLength(0);
  });

  test("a newer close asks for a second confirmation", async ({ page }) => {
    let tries = 0;
    await page.route("**/simulated/trades", async (r) =>
      tries++ === 0 ? r.fulfill({ status: 409, json: { detail: "price_changed" } }) : r.fallback());
    await page.goto("/account/portfolio");
    await page.getByTestId("add-company").fill("powl");
    await page.getByTestId("add-company-buy").click();
    await page.getByTestId("add-company-buy-confirm").click();
    await expect(page.getByTestId("add-company-buy-error")).toContainText("newer close");
    await page.getByTestId("add-company-buy-confirm").click();
    await expect.poll(() => tries).toBe(2);
  });

  test("the detail marks the purchase and the sale and links the report", async ({ page }) => {
    await page.goto(`/account/portfolio/${GAMMA}`);
    await expect(page.getByTestId("holding-name")).toHaveText("Gamma Switch");
    await expect(page.getByTestId("holding-return")).toHaveText("+30.0 %");
    await expect(page.getByTestId("chart-mark-purchase")).toHaveCount(1);
    await expect(page.getByTestId("chart-mark-sale")).toHaveCount(1);
    await expect(page.getByTestId("holding-report")).toHaveAttribute("href", `/research/reports/${APPROVED}`);
    const chart = page.getByTestId("holding-line").getByRole("img");
    await chart.focus();
    await page.keyboard.press("Home");
    await expect(page.getByTestId("holding-line-tooltip")).toContainText("7.50");
  });

  test("another person's position is not found", async ({ page }) => {
    await page.goto("/account/portfolio/ffffffff-0000-4000-8000-000000000000");
    await expect(page.getByTestId("holding-status")).toContainText("no longer exists");
  });

  test("the empty state", async ({ page }) => {
    await page.route("**/simulated/portfolio", (r) =>
      r.fulfill({ json: { trades: [], stake: 100, disclaimer: "Simulation only." } }));
    await page.goto("/account/portfolio");
    await expect(page.getByTestId("portfolio-empty")).toBeVisible();
    await expect(page.getByTestId("portfolio-headline")).toHaveCount(0);
  });

  test("fits a phone: the page itself does not scroll sideways", async ({ page }) => {
    await page.setViewportSize({ width: 375, height: 812 });
    for (const path of ["/account", "/account/portfolio", `/account/portfolio/${GAMMA}`]) {
      await page.goto(path);
      await page.waitForLoadState("networkidle");
      expect(await page.evaluate(() => document.documentElement.scrollWidth), path).toBeLessThanOrEqual(375);
    }
  });
});

adminTest.describe("V3.22 — buttons and the 204 fix", () => {
  adminTest("simulate from a report header, then it links to the position", async ({ page }) => {
    const sent = await writes(page);
    await page.goto(`/admin/reports/${APPROVED}`);
    await page.getByTestId("simulate-purchase").click();
    await page.getByTestId("simulate-purchase-confirm").click();
    await expect(page.getByTestId("simulate-purchase-held")).toContainText("In your portfolio");
    expect(sent[1].body).toMatchObject({ origin: "report", origin_report_id: APPROVED });
  });

  adminTest("a watchlist entry offers it, and removing an entry shows no error", async ({ page }) => {
    await page.goto("/admin/watchlists");
    await expect(page.getByTestId("simulate-purchase")).toBeVisible();
    const [res] = await Promise.all([
      page.waitForResponse((r) => r.request().method() === "DELETE"),
      page.getByTestId("entry-remove").click(),
    ]);
    expect(res.status()).toBe(204);
  });
});
