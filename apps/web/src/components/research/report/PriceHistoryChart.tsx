"use client";

/**
 * The share price over a period the reader picks: all loaded history, the last year,
 * three months or a week (ADR-131). End-of-day closes as the API returned them, drawn
 * as they are — nothing interpolated or projected. A period the loaded history does not
 * reach back to is not offered. Hovering a point shows its date and close. Below the
 * chart, the historical risk measures over the same closes (ADR-134).
 */

import { useEffect, useMemo, useState, type PointerEvent } from "react";
import Surface from "@/components/product/Surface";
import { loadReportMarketData } from "@/lib/api";
import type { ReportMarketDataPrice, ReportMarketDataRisk } from "@/types/api";
import PriceRiskTable from "@/components/research/report/PriceRiskTable";
import { compact, day, niceTicks, labelIndexes, price as priceText, pct } from "@/components/pdf/format";
import {
  PERIODS,
  changePct,
  closeWords,
  defaultPeriod,
  periodAvailable,
  periodPoints,
  type PeriodKey,
  type PricePoint,
} from "@/components/research/pricePeriods";

const W = 720;
const H = 240;
const PAD = { l: 44, r: 12, t: 12, b: 24 };

const REASONS: Record<string, string> = {
  no_api_key: "the price provider is not configured",
  unknown_symbol: "the price provider does not know this listing",
  no_prices: "the price provider returned no closes",
  no_ticker: "the report has no ticker",
  fetch_failed: "the price provider could not be reached",
  rate_limited: "the price provider's request quota is used up for now; try again later",
  auth_failed: "the price provider refused the API key",
};

function axisDate(iso: string, short: boolean): string {
  const d = new Date(`${iso.slice(0, 10)}T00:00:00Z`);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleDateString("en-GB", short
    ? { day: "numeric", month: "short", timeZone: "UTC" }
    : { month: "short", year: "2-digit", timeZone: "UTC" });
}

function Chart({ points, period, currency }: { points: PricePoint[]; period: PeriodKey; currency: string | null }) {
  const [hover, setHover] = useState<number | null>(null);
  const closes = points.map((p) => p.c);
  const ticks = niceTicks(Math.min(...closes), Math.max(...closes), 4);
  const lo = ticks[0];
  const hi = ticks[ticks.length - 1];
  const w = W - PAD.l - PAD.r;
  const h = H - PAD.t - PAD.b;
  const x = (i: number) => PAD.l + (i / (points.length - 1)) * w;
  const y = (v: number) => PAD.t + h - ((v - lo) / (hi - lo || 1)) * h;
  const up = closes[closes.length - 1] >= closes[0];
  const stroke = up ? "#34d399" : "#fb7185";
  const line = points.map((p, i) => `${i === 0 ? "M" : "L"}${x(i).toFixed(1)},${y(p.c).toFixed(1)}`).join(" ");
  const area = `${line} L${x(points.length - 1).toFixed(1)},${PAD.t + h} L${PAD.l},${PAD.t + h} Z`;
  const short = period === "1w" || period === "3m";
  const gradientId = `price-fill-${period}`;

  const onMove = (e: PointerEvent<SVGSVGElement>) => {
    const box = e.currentTarget.getBoundingClientRect();
    const vx = ((e.clientX - box.left) / box.width) * W;
    const i = Math.round(((vx - PAD.l) / w) * (points.length - 1));
    setHover(Math.min(points.length - 1, Math.max(0, i)));
  };
  const hp = hover === null ? null : points[hover];

  return (
    <div className="relative">
      <svg
        viewBox={`0 0 ${W} ${H}`}
        className="h-auto w-full touch-none select-none"
        role="img"
        aria-label={`Share price, ${PERIODS.find((p) => p.key === period)?.long}: ${priceText(closes[0], currency)} to ${priceText(closes[closes.length - 1], currency)}`}
        onPointerMove={onMove}
        onPointerLeave={() => setHover(null)}
        data-testid="price-chart-svg"
        data-points={points.length}
      >
        <defs>
          <linearGradient id={gradientId} x1="0" y1="0" x2="0" y2="1">
            <stop offset="0" stopColor={stroke} stopOpacity={0.25} />
            <stop offset="1" stopColor={stroke} stopOpacity={0} />
          </linearGradient>
        </defs>
        {ticks.map((t) => (
          <g key={t}>
            <line x1={PAD.l} x2={PAD.l + w} y1={y(t)} y2={y(t)} stroke="var(--ib-line)" strokeWidth={1} />
            <text x={PAD.l - 6} y={y(t) + 3.5} textAnchor="end" fontSize={10} fill="var(--ib-ink-3)">
              {compact(t)}
            </text>
          </g>
        ))}
        <path d={area} fill={`url(#${gradientId})`} />
        <path d={line} stroke={stroke} strokeWidth={1.6} fill="none" strokeLinejoin="round" />
        {labelIndexes(points.length, 6).map((i) => (
          <text
            key={i}
            x={x(i)}
            y={H - 6}
            textAnchor={i === 0 ? "start" : i === points.length - 1 ? "end" : "middle"}
            fontSize={10}
            fill="var(--ib-ink-3)"
          >
            {axisDate(points[i].d, short)}
          </text>
        ))}
        {hp && hover !== null ? (
          <g>
            <line x1={x(hover)} x2={x(hover)} y1={PAD.t} y2={PAD.t + h} stroke="var(--ib-line-strong)" strokeDasharray="3,3" />
            <circle cx={x(hover)} cy={y(hp.c)} r={3.5} fill={stroke} />
          </g>
        ) : (
          <circle cx={x(points.length - 1)} cy={y(closes[closes.length - 1])} r={3} fill={stroke} />
        )}
      </svg>
      {hp && (
        <div
          className="pointer-events-none absolute top-1 rounded-md border border-[color:var(--ib-line-strong)] bg-[color:var(--ib-surface-raised)] px-2 py-1 text-xs text-[color:var(--ib-ink)]"
          style={{ left: `${(x(hover as number) / W) * 100}%`, transform: `translateX(${(hover as number) > points.length / 2 ? "-105%" : "5%"})` }}
          data-testid="price-chart-tooltip"
        >
          <span className="text-[color:var(--ib-ink-3)]">{day(hp.d)}</span>{" "}
          <span className="font-mono">{priceText(hp.c, currency)}</span>
        </div>
      )}
    </div>
  );
}

export default function PriceHistoryChart({ reportId }: { reportId: string }) {
  const [price, setPrice] = useState<ReportMarketDataPrice | null>(null);
  const [risk, setRisk] = useState<ReportMarketDataRisk | null | undefined>(undefined);
  const [failed, setFailed] = useState(false);
  const [period, setPeriod] = useState<PeriodKey | null>(null);

  useEffect(() => {
    let live = true;
    loadReportMarketData(reportId)
      .then((d) => {
        if (!live) return;
        setPrice(d.price);
        setRisk(d.risk ?? null);
      })
      .catch(() => live && setFailed(true));
    return () => {
      live = false;
    };
  }, [reportId]);

  const all = useMemo(() => (price?.state === "ok" ? price.points : []), [price]);
  const chosen = period ?? defaultPeriod(all);
  const shown = useMemo(() => periodPoints(all, chosen), [all, chosen]);
  const change = changePct(shown);
  const currency = price?.currency ?? null;

  let body;
  if (failed) {
    body = <p className="text-sm text-[color:var(--ib-ink-3)]">Market data could not be loaded.</p>;
  } else if (!price) {
    body = <p className="text-sm text-[color:var(--ib-ink-3)]">Loading the price history…</p>;
  } else if (price.state !== "ok" || all.length < 2) {
    body = (
      <p className="text-sm text-[color:var(--ib-ink-3)]">
        No price series: {REASONS[price.reason ?? ""] ?? "the price provider returned no closes"}.
      </p>
    );
  } else {
    body = (
      <>
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <p className="font-mono text-2xl text-[color:var(--ib-ink)]" data-testid="price-chart-last">
              {priceText(price.last_close ?? shown[shown.length - 1].c, currency)}
            </p>
            <p className="mt-0.5 text-xs text-[color:var(--ib-ink-3)]">
              <span
                className={change === null ? "" : change >= 0 ? "text-emerald-300" : "text-rose-300"}
                data-testid="price-chart-change"
              >
                {pct(change)}
              </span>{" "}
              {day(shown[0].d)} – {day(shown[shown.length - 1].d)}
            </p>
          </div>
          <div role="group" aria-label="Price period" className="inline-flex rounded-lg border border-[color:var(--ib-line-strong)] p-0.5">
            {PERIODS.map((p) => {
              const ok = periodAvailable(all, p.key);
              const active = chosen === p.key;
              return (
                <button
                  key={p.key}
                  type="button"
                  disabled={!ok}
                  aria-pressed={active}
                  title={ok ? p.long : `The loaded history does not cover the ${p.long}`}
                  onClick={() => setPeriod(p.key)}
                  data-testid={`price-period-${p.key}`}
                  className={`rounded-md px-3 py-1 text-xs font-medium transition disabled:cursor-not-allowed disabled:opacity-35 ${
                    active
                      ? "bg-[color:var(--ib-accent)] text-slate-950"
                      : "text-[color:var(--ib-ink-2)] hover:bg-[color:var(--ib-surface-raised)]"
                  }`}
                >
                  {p.label}
                </button>
              );
            })}
          </div>
        </div>
        <div className="mt-4">
          <Chart key={chosen} points={shown} period={chosen} currency={currency} />
        </div>
        <p className="mt-2 text-xs leading-relaxed text-[color:var(--ib-ink-3)]">
          {currency ?? ""} {closeWords(price)} ·{" "}
          {price.source ?? "end-of-day prices"} · history loaded {day(all[0].d)} – {day(all[all.length - 1].d)}.
          Past prices only; nothing here is a forecast.
        </p>
        <h3 className="mb-3 mt-6 text-base font-semibold tracking-tight text-[color:var(--ib-ink)]" id="price-risk">
          Share-price risk
        </h3>
        <PriceRiskTable risk={risk} currency={currency} />
      </>
    );
  }

  return (
    <Surface as="section" className="p-6 sm:p-7" testId="price-history" id="price">
      <h2 className="mb-4 text-lg font-semibold tracking-tight text-[color:var(--ib-ink)]">Share price</h2>
      {body}
    </Surface>
  );
}
