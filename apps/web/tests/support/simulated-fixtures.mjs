// V3.22 — stateless fixtures for a user's own simulated portfolio (/api/v1/me).
// The suite is fully parallel, so nothing is remembered between requests: a spec asserts
// on the request the page sent. The three positions are the spec's worked example.

export const SIM_ALPHA = "a1000000-0000-4000-8000-0000000022a1";
export const SIM_BETA = "b2000000-0000-4000-8000-0000000022b2";
export const SIM_GAMMA = "c3000000-0000-4000-8000-0000000022c3";
export const SIM_COMPANY = "d4000000-0000-4000-8000-0000000022d4";
export const APPROVED_REPORT_ID = "00000000-0000-0000-0000-0000000022aa";

const DISCLAIMER = "Simulation only. Not investment advice.";

function trade(id, ticker, name, entry, entryClose, ret, exit) {
  return {
    id,
    company_id: null,
    ticker,
    exchange: "US",
    name,
    currency: "USD",
    entry_date: entry,
    entry_close: entryClose,
    exit_date: exit?.date ?? null,
    exit_close: exit?.close ?? null,
    origin: "search",
    created_at: `${entry}T12:00:00Z`,
    open: !exit,
    ret,
    value: 100 * (1 + ret),
    as_of: exit?.date ?? "2026-11-27",
    last_close: entryClose * (1 + ret),
    stale: false,
    can_undo_purchase: false,
    can_undo_sale: false,
  };
}

const TRADES = [
  trade(SIM_BETA, "BET", "Beta Cables", "2026-11-16", 25, -0.04),
  trade(SIM_ALPHA, "ALP", "Alpha Grid", "2026-11-02", 10, 0.1),
  trade(SIM_GAMMA, "GAM", "Gamma Switch", "2026-10-01", 8, 0.3, { date: "2026-11-20", close: 10.4 }),
];

function performance(ids) {
  const chosen = ids.length ? TRADES.filter((t) => ids.includes(t.id)) : TRADES;
  const open = chosen.filter((t) => t.open);
  const total = open.reduce((s, t) => s + t.value, 0);
  const ranked = [...chosen].sort((a, b) => a.ret - b.ret);
  const mean = chosen.reduce((s, t) => s + t.ret, 0) / chosen.length;
  return {
    selected: chosen.length,
    counted: chosen.length,
    open_count: open.length,
    sold_count: chosen.length - open.length,
    ret: mean,
    invested: chosen.length * 100,
    value: chosen.reduce((s, t) => s + t.value, 0),
    best: { trade_id: ranked.at(-1).id, ret: ranked.at(-1).ret },
    worst: { trade_id: ranked[0].id, ret: ranked[0].ret },
    shares: open.map((t) => ({ trade_id: t.id, equal: 1 / open.length, by_value: t.value / total })),
    points: [
      { d: "2026-10-01", r: 0, n: 1, invested: 100, value: 100 },
      { d: "2026-11-02", r: mean / 2, n: 2, invested: 200, value: 200 },
      { d: "2026-11-27", r: mean, n: chosen.length, invested: 300, value: 336 },
    ],
  };
}

const quote = (over = {}) => ({
  state: "ok",
  ticker: "POWL",
  exchange: "US",
  name: "Powell Industries",
  company_id: SIM_COMPANY,
  close: 12.4,
  currency: "USD",
  price_date: "2026-11-27",
  source: "EODHD end-of-day prices",
  retrieved_at: "2026-11-28T02:00:00Z",
  open_trade_id: null,
  ...over,
});

/** Returns true when it answered. `send(res, status, body)` is the mock's own. */
export function handleMe(req, res, url, path, send) {
  if (!path.startsWith("/api/v1/me")) return false;
  // What the real backend requires: the USER identity, never the admin one.
  const email = req.headers["x-ib-user-email"];
  const role = req.headers["x-ib-user-role"];
  if (!email || !["admin", "member"].includes(role) || req.headers["x-ib-admin-email"]) {
    send(res, 403, { detail: "a signed-in user is required" });
    return true;
  }
  const is = (method, p) => req.method === method && path === `/api/v1/me${p}`;
  if (is("GET", "/profile")) send(res, 200, { role });
  else if (is("GET", "/companies")) {
    const q = (url.searchParams.get("q") ?? "").toLowerCase();
    send(res, 200, "powell".startsWith(q) || q === "powl"
      ? [{ company_id: SIM_COMPANY, ticker: "POWL", exchange: "NASDAQ", name: "Powell Industries" }]
      : []);
  } else if (is("GET", "/simulated/held")) send(res, 200, []);
  else if (is("GET", "/simulated/portfolio"))
    send(res, 200, { trades: TRADES, stake: 100, disclaimer: DISCLAIMER });
  else if (is("GET", "/simulated/performance"))
    send(res, 200, performance(url.searchParams.getAll("trade_ids")));
  else if (is("POST", "/simulated/quote")) send(res, 200, quote());
  else if (is("POST", "/simulated/trades"))
    send(res, 201, trade(SIM_ALPHA, "POWL", "Powell Industries", "2026-11-27", 12.4, 0));
  else if (req.method === "POST" && path.endsWith("/sell"))
    send(res, 200, trade(SIM_ALPHA, "ALP", "Alpha Grid", "2026-11-02", 10, 0.1, { date: "2026-11-27", close: 11 }));
  else if (req.method === "DELETE") {
    res.writeHead(204);
    res.end();
  } else if (is("GET", `/simulated/trades/${SIM_GAMMA}`)) {
    send(res, 200, {
      ticker: "GAM",
      exchange: "US",
      name: "Gamma Switch",
      sector: "Industrials",
      currency: "USD",
      points: [
        { d: "2026-09-01", c: 7.5 },
        { d: "2026-10-01", c: 8 },
        { d: "2026-11-20", c: 10.4 },
        { d: "2026-11-27", c: 11 },
      ],
      last_close: 11,
      last_date: "2026-11-27",
      source: "EODHD end-of-day prices",
      source_url: "https://eodhd.com/api/eod/GAM.US",
      retrieved_at: "2026-11-28T02:00:00Z",
      trades: [TRADES[2]],
      report: { id: APPROVED_REPORT_ID, title: "Gamma research", created_at: "2026-10-01T00:00:00Z" },
      disclaimer: DISCLAIMER,
    });
  } else send(res, 404, { detail: "trade_not_found" });
  return true;
}
