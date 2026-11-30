"use client";

/**
 * V3.22 — the simulated portfolio: the ticks in the table drive the headline, the line and
 * the pie together. Every figure is the backend's (fractions); this page formats them.
 */

import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import LineChart from "@/components/portfolio/LineChart";
import PieChart, { type Slice } from "@/components/portfolio/PieChart";
import TradeAction from "@/components/portfolio/TradeAction";
import Surface from "@/components/product/Surface";
import {
  dayLabel,
  getPerformance,
  getPortfolio,
  price,
  sharePct,
  signedPct,
  toneClass,
  undoPurchase,
  undoSale,
  type Performance,
  type Portfolio,
  type SimTrade,
} from "@/lib/simulatedApi";
import AddCompany from "./AddCompany";

/** Eight hues in a fixed order, chosen for a dark surface; a ninth company is neutral. */
const HUES = ["#3987e5", "#d95926", "#199e70", "#c98500", "#d55181", "#0ca30c", "#9085e9", "#e66767"];
const NEUTRAL = "#64748b";

const RANGES = [
  { label: "1M", days: 31 },
  { label: "3M", days: 92 },
  { label: "1Y", days: 366 },
  { label: "All", days: null },
] as const;

const chip =
  "rounded-md border border-[color:var(--ib-line)] px-2.5 py-1 text-xs text-[color:var(--ib-ink-2)] hover:bg-[color:var(--ib-surface-raised)] aria-pressed:border-[color:var(--ib-accent)] aria-pressed:text-[color:var(--ib-ink)]";
const small =
  "whitespace-nowrap rounded border border-[color:var(--ib-line)] px-2 py-1 text-xs text-[color:var(--ib-ink-2)] hover:bg-[color:var(--ib-surface-raised)] disabled:opacity-50";

/** `?t=` holds the first 8 characters of each ticked id, or "none"; absent means all. */
function fromUrl(t: string | null, trades: SimTrade[]): Set<string> {
  if (t === null) return new Set(trades.map((x) => x.id));
  const keys = new Set(t.split("."));
  return new Set(trades.filter((x) => keys.has(x.id.slice(0, 8))).map((x) => x.id));
}

function toUrl(ids: Set<string>, trades: SimTrade[]): void {
  const url = new URL(window.location.href);
  if (ids.size === trades.length) url.searchParams.delete("t");
  else if (ids.size === 0) url.searchParams.set("t", "none");
  else url.searchParams.set("t", trades.filter((x) => ids.has(x.id)).map((x) => x.id.slice(0, 8)).join("."));
  window.history.replaceState(null, "", url);
}

const same = (a: Set<string>, b: Set<string>) => a.size === b.size && [...a].every((x) => b.has(x));

export default function PortfolioView({ initial }: { initial: string | null }) {
  const [portfolio, setPortfolio] = useState<Portfolio | null>(null);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [perf, setPerf] = useState<Performance | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [range, setRange] = useState<(typeof RANGES)[number]>(RANGES[3]);
  const [byValue, setByValue] = useState(false);
  const request = useRef(0);
  /** The ticks as they are NOW, for an answer that arrives after more of them. */
  const ticked = useRef<Set<string>>(new Set());

  const trades = useMemo(() => portfolio?.trades ?? [], [portfolio]);

  const loadPerformance = useCallback(async (ids: Set<string>, all: SimTrade[]) => {
    const mine = ++request.current;
    if (ids.size === 0) {
      setPerf(null);
      setLoading(false);
      return;
    }
    setLoading(true);
    try {
      const p = await getPerformance(ids.size === all.length ? undefined : [...ids]);
      if (mine === request.current) setPerf(p);
    } catch (e: unknown) {
      if (mine === request.current) {
        setPerf(null);
        setError(e instanceof Error ? e.message : "Could not load the performance.");
      }
    } finally {
      // A slower, older answer never replaces a newer selection's.
      if (mine === request.current) setLoading(false);
    }
  }, []);

  useEffect(() => {
    let cancelled = false;
    async function load() {
      try {
        const p = await getPortfolio();
        if (cancelled) return;
        const ids = fromUrl(initial, p.trades);
        setPortfolio(p);
        ticked.current = ids;
        setSelected(ids);
        await loadPerformance(ids, p.trades);
      } catch (e: unknown) {
        if (!cancelled) setError(e instanceof Error ? e.message : "Could not load the portfolio.");
      }
    }
    load();
    return () => {
      cancelled = true;
    };
  }, [initial, loadPerformance]);

  const select = useCallback(
    (ids: Set<string>) => {
      setError(null);
      ticked.current = ids;
      setSelected(ids);
      toUrl(ids, trades);
      void loadPerformance(ids, trades);
    },
    [trades, loadPerformance],
  );

  /** After a purchase, sale or undo: a new trade is ticked, a removed one is dropped. */
  const reload = useCallback(async () => {
    try {
      const p = await getPortfolio();
      const before = new Set(trades.map((x) => x.id));
      const ids = new Set(
        p.trades.filter((x) => ticked.current.has(x.id) || !before.has(x.id)).map((x) => x.id),
      );
      setPortfolio(p);
      ticked.current = ids;
      setSelected(ids);
      toUrl(ids, p.trades);
      await loadPerformance(ids, p.trades);
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Could not load the portfolio.");
    }
  }, [trades, loadPerformance]);

  async function act(action: () => Promise<void>) {
    setError(null);
    try {
      await action();
      await reload();
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "That did not work.");
    }
  }

  // Colour follows the company: oldest first, whatever is ticked.
  const colorOf = useMemo(() => {
    const map = new Map<string, string>();
    for (const t of [...trades].reverse()) {
      const key = `${t.ticker}.${t.exchange}`;
      if (!map.has(key)) map.set(key, HUES[map.size] ?? NEUTRAL);
    }
    return (t: SimTrade) => map.get(`${t.ticker}.${t.exchange}`) ?? NEUTRAL;
  }, [trades]);

  const byId = useMemo(() => new Map(trades.map((t) => [t.id, t])), [trades]);
  const shareOf = useMemo(() => new Map(perf?.shares.map((s) => [s.trade_id, s]) ?? []), [perf]);

  const slices: Slice[] = useMemo(() => {
    const own: Slice[] = [];
    let other = 0;
    let others = 0;
    for (const t of [...trades].reverse()) {
      const s = shareOf.get(t.id);
      if (!s) continue;
      const share = byValue ? s.by_value : s.equal;
      if (colorOf(t) === NEUTRAL) {
        other += share;
        others += 1;
      } else own.push({ id: t.id, label: t.ticker, share, color: colorOf(t) });
    }
    return others ? [...own, { id: "other", label: `Other (${others})`, share: other, color: NEUTRAL }] : own;
  }, [trades, shareOf, byValue, colorOf]);

  const points = useMemo(() => {
    const all = perf?.points ?? [];
    if (range.days === null || all.length === 0) return all;
    const from = new Date(Date.parse(all[all.length - 1].d) - range.days * 86400000)
      .toISOString()
      .slice(0, 10);
    return all.filter((p) => p.d >= from);
  }, [perf, range]);

  if (!portfolio) {
    return (
      <p className="text-sm text-[color:var(--ib-ink-3)]" role="status" data-testid="portfolio-loading">
        {error ?? "Loading your portfolio…"}
      </p>
    );
  }

  const openIds = new Set(trades.filter((t) => t.open).map((t) => t.id));
  const soldIds = new Set(trades.filter((t) => !t.open).map((t) => t.id));
  const presets: { label: string; ids: Set<string> }[] = [
    { label: "All", ids: new Set(trades.map((t) => t.id)) },
    { label: "Open", ids: openIds },
    { label: "Sold", ids: soldIds },
    { label: "None", ids: new Set() },
  ];
  const single = selected.size === 1 ? byId.get([...selected][0]) : undefined;
  const marks = trades
    .filter((t) => selected.has(t.id))
    .flatMap((t) => [
      { d: t.entry_date, kind: "purchase" as const, label: `${t.ticker} purchased at ${price(t.entry_close, t.currency)}` },
      ...(t.exit_date
        ? [{ d: t.exit_date, kind: "sale" as const, label: `${t.ticker} sold at ${price(t.exit_close, t.currency)}` }]
        : []),
    ]);

  return (
    <div className="ib-fade-up space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <header>
          <h1 className="text-3xl font-semibold tracking-tight text-[color:var(--ib-ink)]">My portfolio</h1>
          <p className="mt-2 max-w-xl text-sm text-[color:var(--ib-ink-2)]">
            Simulated purchases at the last close. Each one carries the same stake, so the total is the
            average of the ticked ones.
          </p>
        </header>
        <AddCompany onDone={reload} />
      </div>

      {error && (
        <p className="text-sm text-amber-300" role="alert" data-testid="portfolio-error">
          {error}
        </p>
      )}

      {trades.length === 0 ? (
        <Surface className="p-10 text-center" testId="portfolio-empty">
          <p className="text-[color:var(--ib-ink)]">Nothing here yet.</p>
          <p className="mt-2 text-sm text-[color:var(--ib-ink-2)]">
            Find a company above, or use “Simulate purchase” on a research report.
          </p>
          <Link href="/research/reports" className="mt-5 inline-block text-sm text-[color:var(--ib-accent)] underline underline-offset-4">
            Open the research library
          </Link>
        </Surface>
      ) : (
        <>
          <div className="flex flex-wrap items-center gap-2" role="group" aria-label="Which positions to count">
            {presets.map((p) => (
              <button
                key={p.label}
                type="button"
                className={chip}
                aria-pressed={same(selected, p.ids)}
                disabled={p.ids.size === 0 && p.label !== "None"}
                onClick={() => select(p.ids)}
                data-testid={`select-${p.label.toLowerCase()}`}
              >
                {p.label} <span className="text-[color:var(--ib-ink-3)]">{p.label === "None" ? "" : p.ids.size}</span>
              </button>
            ))}
          </div>

          <div className={`space-y-6 transition-opacity ${loading ? "opacity-60" : ""}`} aria-busy={loading}>
            <Surface className="flex flex-wrap items-end gap-x-10 gap-y-4 p-6" testId="portfolio-headline">
              <div>
                <p className="text-xs text-[color:var(--ib-ink-3)]">
                  {single ? single.name : "Selected positions"}
                </p>
                <p className={`mt-1 text-4xl font-semibold ${toneClass(perf?.ret ?? null)}`} data-testid="portfolio-return">
                  {selected.size === 0 ? "—" : perf ? signedPct(perf.ret) : "…"}
                </p>
              </div>
              <p className="text-sm text-[color:var(--ib-ink-2)]" data-testid="portfolio-counts">
                {selected.size === 0
                  ? "Nothing ticked. Tick a position to see its result."
                  : perf
                    ? `${perf.counted} of ${perf.selected} positions · ${perf.open_count} open, ${perf.sold_count} sold`
                    : ""}
                {perf && perf.counted < perf.selected && (
                  <span className="block text-amber-300">
                    {perf.selected - perf.counted} left out: no usable price on record.
                  </span>
                )}
              </p>
              {perf && perf.counted > 1 && (
                <dl className="ml-auto flex gap-8 text-sm">
                  {(["best", "worst"] as const).map((k) => {
                    const x = perf[k];
                    return x ? (
                      <div key={k}>
                        <dt className="text-xs capitalize text-[color:var(--ib-ink-3)]">{k}</dt>
                        <dd className="text-[color:var(--ib-ink)]">
                          {byId.get(x.trade_id)?.ticker} <span className={toneClass(x.ret)}>{signedPct(x.ret)}</span>
                        </dd>
                      </div>
                    ) : null;
                  })}
                </dl>
              )}
            </Surface>

            {selected.size > 0 && perf && (
              <div className="grid grid-cols-[minmax(0,1fr)] gap-6 lg:grid-cols-[minmax(0,1.7fr)_minmax(0,1fr)]">
                <Surface as="section" className="p-5">
                  <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                    <h2 className="text-sm font-semibold text-[color:var(--ib-ink)]">
                      {single ? `${single.ticker} since purchase` : "Over time"}
                    </h2>
                    <div className="flex gap-1.5" role="group" aria-label="Time range">
                      {RANGES.map((r) => (
                        <button key={r.label} type="button" className={chip} aria-pressed={range.label === r.label} onClick={() => setRange(r)}>
                          {r.label}
                        </button>
                      ))}
                    </div>
                  </div>
                  <LineChart
                    points={points.map((p) => ({ d: p.d, v: p.r }))}
                    marks={marks}
                    format={signedPct}
                    zero
                    label={`Return of the ${selected.size} ticked position${selected.size === 1 ? "" : "s"} over time`}
                    detail={(i) =>
                      points[i]
                        ? `${points[i].n} position${points[i].n === 1 ? "" : "s"}: ${points[i].invested.toFixed(0)} invested, ${points[i].value.toFixed(1)} now`
                        : null
                    }
                    testId="portfolio-line"
                  />
                  {!single && (
                    <p className="mt-2 text-xs text-[color:var(--ib-ink-3)]">
                      A new purchase starts at 0 %, so it moves the average toward zero on its day.
                    </p>
                  )}
                </Surface>
                <Surface as="section" className="p-5">
                  <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                    <h2 className="text-sm font-semibold text-[color:var(--ib-ink)]">Breakdown</h2>
                    <div className="flex gap-1.5" role="group" aria-label="How to size the shares">
                      <button type="button" className={chip} aria-pressed={!byValue} onClick={() => setByValue(false)} data-testid="pie-equal">
                        Equal
                      </button>
                      <button type="button" className={chip} aria-pressed={byValue} onClick={() => setByValue(true)} data-testid="pie-value">
                        By value
                      </button>
                    </div>
                  </div>
                  {slices.length > 0 ? (
                    <PieChart slices={slices} label={byValue ? "Shares by current value" : "Equal shares"} />
                  ) : (
                    <p className="text-sm text-[color:var(--ib-ink-3)]">No open position is ticked.</p>
                  )}
                </Surface>
              </div>
            )}
          </div>

          <Surface className="relative overflow-x-auto">
            <table className="w-full min-w-[46rem] text-sm">
              <caption className="sr-only">Simulated positions. Tick the ones to count.</caption>
              <thead>
                <tr className="border-b border-[color:var(--ib-line)] text-left text-xs text-[color:var(--ib-ink-3)]">
                  <th className="w-10 px-4 py-3" scope="col">
                    <input
                      type="checkbox"
                      aria-label="Tick all positions"
                      checked={selected.size === trades.length}
                      ref={(el) => {
                        if (el) el.indeterminate = selected.size > 0 && selected.size < trades.length;
                      }}
                      onChange={(e) => select(new Set(e.target.checked ? trades.map((t) => t.id) : []))}
                    />
                  </th>
                  <th className="px-3 py-3 font-medium" scope="col">Company</th>
                  <th className="px-3 py-3 font-medium" scope="col">Purchased</th>
                  <th className="px-3 py-3 font-medium" scope="col">Now or sold</th>
                  <th className="px-3 py-3 text-right font-medium" scope="col">Share</th>
                  <th className="px-3 py-3 text-right font-medium" scope="col">Result</th>
                  <th className="px-4 py-3" scope="col"><span className="sr-only">Actions</span></th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[color:var(--ib-line)]">
                {trades.map((t) => {
                  const s = shareOf.get(t.id);
                  return (
                    <tr key={t.id} className={selected.has(t.id) ? "" : "opacity-60"} data-testid="portfolio-row">
                      <td className="px-4 py-3">
                        <input
                          type="checkbox"
                          aria-label={`Count ${t.name}${t.open ? "" : " (sold)"}`}
                          checked={selected.has(t.id)}
                          onChange={(e) => {
                            const ids = new Set(selected);
                            if (e.target.checked) ids.add(t.id);
                            else ids.delete(t.id);
                            select(ids);
                          }}
                        />
                      </td>
                      <td className="px-3 py-3">
                        <Link href={`/account/portfolio/${t.id}`} className="group inline-flex items-start gap-2" data-testid="portfolio-company">
                          <span aria-hidden="true" className="mt-1.5 h-2.5 w-2.5 shrink-0 rounded-sm" style={{ background: colorOf(t) }} />
                          <span>
                            <span className="font-medium text-[color:var(--ib-ink)] underline-offset-4 group-hover:underline">{t.name}</span>
                            <span className="block text-xs text-[color:var(--ib-ink-3)]">{t.ticker} · {t.exchange}</span>
                          </span>
                        </Link>
                      </td>
                      <td className="px-3 py-3 tabular-nums text-[color:var(--ib-ink-2)]">
                        {price(t.entry_close, t.currency)}
                        <span className="block text-xs text-[color:var(--ib-ink-3)]">{dayLabel(t.entry_date)}</span>
                      </td>
                      <td className="px-3 py-3 tabular-nums text-[color:var(--ib-ink-2)]">
                        {price(t.open ? t.last_close : t.exit_close, t.currency)}
                        <span className={`block text-xs ${t.stale ? "text-amber-300" : "text-[color:var(--ib-ink-3)]"}`}>
                          {t.open ? `${t.stale ? "price from" : "open,"} ${dayLabel(t.as_of)}` : `sold ${dayLabel(t.exit_date)}`}
                        </span>
                      </td>
                      <td className="px-3 py-3 text-right tabular-nums text-[color:var(--ib-ink-2)]">
                        {s ? sharePct(byValue ? s.by_value : s.equal) : "—"}
                      </td>
                      <td className={`px-3 py-3 text-right font-medium tabular-nums ${toneClass(t.ret)}`}>{signedPct(t.ret)}</td>
                      <td className="px-4 py-3">
                        <div className="flex flex-wrap items-center justify-end gap-1.5">
                          <button type="button" className={small} onClick={() => select(new Set([t.id]))} aria-label={`Show only ${t.name}`} data-testid="row-only">
                            Only
                          </button>
                          {t.open && (
                            <TradeAction
                              kind="sale"
                              target={{ trade_id: t.id }}
                              tradeId={t.id}
                              onDone={() => void reload()}
                              className={small}
                              testId="row-sell"
                            />
                          )}
                          {t.can_undo_purchase && (
                            <button type="button" className={small} onClick={() => act(() => undoPurchase(t.id))} data-testid="row-undo">
                              Undo purchase
                            </button>
                          )}
                          {t.can_undo_sale && (
                            <button type="button" className={small} onClick={() => act(() => undoSale(t.id))} data-testid="row-undo-sale">
                              Undo sale
                            </button>
                          )}
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </Surface>
        </>
      )}

      <p className="text-xs leading-relaxed text-[color:var(--ib-ink-3)]" data-testid="portfolio-disclaimer">
        {portfolio.disclaimer}
      </p>
    </div>
  );
}
