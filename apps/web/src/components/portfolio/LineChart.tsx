"use client";

import { useEffect, useId, useRef, useState, type KeyboardEvent, type PointerEvent } from "react";
import { dayLabel } from "@/lib/simulatedApi";

/**
 * One line over time with purchase (filled) and sale (hollow) marks. Draws only the
 * points it is given. The crosshair snaps to the nearest day, by pointer or arrow keys.
 * Plain SVG; no chart library in this codebase.
 */

export type ChartPoint = { d: string; v: number };
export type ChartMark = { d: string; kind: "purchase" | "sale"; label: string };

/** Until the real width is measured; then one unit is one pixel, so text keeps its size. */
const DEFAULT_W = 720;
const H = 260;
const PAD = { l: 56, r: 16, t: 14, b: 26 };

function ticks(lo: number, hi: number, count = 4): number[] {
  const span = hi - lo || Math.abs(hi) || 1;
  const raw = span / count;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= raw) ?? raw;
  const out: number[] = [];
  for (let t = Math.floor(lo / step) * step; t <= hi + step * 0.999; t += step) {
    out.push(Number(t.toFixed(10)));
  }
  return out.length > 1 ? out : [lo - step, lo + step];
}

const time = (iso: string) => Date.parse(`${iso}T00:00:00Z`);

export default function LineChart({
  points,
  marks = [],
  format,
  label,
  zero = false,
  detail,
  testId,
}: {
  points: ChartPoint[];
  marks?: ChartMark[];
  format: (v: number) => string;
  /** What the chart shows, for the reader who does not see it. */
  label: string;
  /** Draw (and include) the zero line. */
  zero?: boolean;
  /** An extra tooltip line for a point. */
  detail?: (index: number) => string | null;
  testId?: string;
}) {
  const [active, setActive] = useState<number | null>(null);
  const [W, setW] = useState(DEFAULT_W);
  const figure = useRef<HTMLElement | null>(null);
  const descId = useId();

  useEffect(() => {
    const el = figure.current;
    if (!el) return;
    const observer = new ResizeObserver(([entry]) => {
      const width = Math.round(entry.contentRect.width);
      if (width > 0) setW(width);
    });
    observer.observe(el);
    return () => observer.disconnect();
    // Re-observed when the chart appears: with under two points there is no figure.
  }, [points.length < 2]); // eslint-disable-line react-hooks/exhaustive-deps

  if (points.length < 2) {
    return (
      <div
        className="grid h-40 place-items-center rounded-lg border border-dashed border-[color:var(--ib-line)] px-6 text-center text-sm text-[color:var(--ib-ink-3)]"
        data-testid={testId ? `${testId}-empty` : undefined}
      >
        {points.length === 1
          ? `One day on record (${dayLabel(points[0].d)}: ${format(points[0].v)}). The line starts with the next close.`
          : "No prices to draw."}
      </div>
    );
  }

  const values = points.map((p) => p.v);
  const t = ticks(Math.min(...values, ...(zero ? [0] : [])), Math.max(...values, ...(zero ? [0] : [])));
  const lo = t[0];
  const hi = t[t.length - 1];
  const t0 = time(points[0].d);
  const t1 = time(points[points.length - 1].d);
  const x = (iso: string) =>
    PAD.l + ((time(iso) - t0) / (t1 - t0 || 1)) * (W - PAD.l - PAD.r);
  const y = (v: number) => PAD.t + (1 - (v - lo) / (hi - lo || 1)) * (H - PAD.t - PAD.b);
  const path = points
    .map((p, i) => `${i ? "L" : "M"}${x(p.d).toFixed(1)},${y(p.v).toFixed(1)}`)
    .join("");

  // A mark sits on the line at the last point on or before its own day.
  const placed = marks
    .filter((m) => m.d >= points[0].d && m.d <= points[points.length - 1].d)
    .map((m) => {
      let at = points[0];
      for (const p of points) if (p.d <= m.d) at = p;
      return { ...m, px: x(m.d), py: y(at.v) };
    });

  function nearest(e: PointerEvent<SVGSVGElement>) {
    const box = e.currentTarget.getBoundingClientRect();
    const px = ((e.clientX - box.left) / box.width) * W;
    let best = 0;
    for (let i = 1; i < points.length; i++) {
      if (Math.abs(x(points[i].d) - px) < Math.abs(x(points[best].d) - px)) best = i;
    }
    setActive(best);
  }

  function onKey(e: KeyboardEvent) {
    const last = points.length - 1;
    const from = active ?? last;
    const to: Record<string, number> = {
      ArrowLeft: Math.max(0, from - 1),
      ArrowRight: Math.min(last, from + 1),
      Home: 0,
      End: last,
    };
    if (e.key in to) {
      e.preventDefault();
      setActive(to[e.key]);
    } else if (e.key === "Escape") setActive(null);
  }

  const a = active === null ? null : points[Math.min(active, points.length - 1)];
  const aIndex = a ? points.indexOf(a) : -1;
  const marksHere = a ? placed.filter((m) => m.d === a.d) : [];
  const first = points[0];
  const last = points[points.length - 1];
  const mid = points[Math.floor(points.length / 2)];

  return (
    <figure ref={figure} className="relative" data-testid={testId}>
      <svg
        viewBox={`0 0 ${W} ${H}`}
        className="w-full touch-pan-y rounded-md focus-visible:outline-2 focus-visible:outline-[color:var(--ib-accent)]"
        role="img"
        tabIndex={0}
        aria-label={label}
        aria-describedby={descId}
        onPointerMove={nearest}
        onPointerDown={nearest}
        onPointerLeave={() => setActive(null)}
        onBlur={() => setActive(null)}
        onKeyDown={onKey}
      >
        {t.map((v) => (
          <g key={v}>
            <line
              x1={PAD.l}
              x2={W - PAD.r}
              y1={y(v)}
              y2={y(v)}
              stroke={zero && v === 0 ? "var(--ib-line-strong)" : "var(--ib-line)"}
              strokeWidth="1"
            />
            <text x={PAD.l - 8} y={y(v) + 4} textAnchor="end" fontSize="12" fill="var(--ib-ink-3)">
              {format(v)}
            </text>
          </g>
        ))}
        {[first, mid, last].map((p, i) => (
          <text
            key={`${p.d}-${i}`}
            x={x(p.d)}
            y={H - 6}
            fontSize="12"
            fill="var(--ib-ink-3)"
            textAnchor={i === 0 ? "start" : i === 2 ? "end" : "middle"}
          >
            {i === 1 && (points.length < 5 || W < 420) ? "" : dayLabel(p.d)}
          </text>
        ))}
        <path d={path} fill="none" stroke="var(--ib-accent)" strokeWidth="2" strokeLinejoin="round" />
        {placed.map((m, i) => (
          <g key={`${m.d}-${m.kind}-${i}`} data-testid={`chart-mark-${m.kind}`}>
            <title>{m.label}</title>
            {m.kind === "purchase" ? (
              <circle cx={m.px} cy={m.py} r="5" fill="var(--ib-accent)" stroke="#060913" strokeWidth="2" />
            ) : (
              <rect
                x={m.px - 5}
                y={m.py - 5}
                width="10"
                height="10"
                transform={`rotate(45 ${m.px} ${m.py})`}
                fill="#060913"
                stroke="var(--ib-ink)"
                strokeWidth="2"
              />
            )}
          </g>
        ))}
        {a && (
          <>
            <line x1={x(a.d)} x2={x(a.d)} y1={PAD.t} y2={H - PAD.b} stroke="var(--ib-line-strong)" />
            <circle cx={x(a.d)} cy={y(a.v)} r="4" fill="var(--ib-ink)" stroke="#060913" strokeWidth="2" />
          </>
        )}
      </svg>
      {a && (
        <div
          className="pointer-events-none absolute top-1 z-10 max-w-56 rounded-md border border-[color:var(--ib-line-strong)] bg-[#0b1020] px-3 py-2 text-xs shadow-lg"
          style={
            x(a.d) > W / 2
              ? { right: `${100 - (x(a.d) / W) * 100 + 2}%` }
              : { left: `${(x(a.d) / W) * 100 + 2}%` }
          }
          data-testid={testId ? `${testId}-tooltip` : undefined}
        >
          <p className="text-sm font-semibold text-[color:var(--ib-ink)]">{format(a.v)}</p>
          <p className="text-[color:var(--ib-ink-3)]">{dayLabel(a.d)}</p>
          {detail?.(aIndex) && <p className="mt-1 text-[color:var(--ib-ink-2)]">{detail(aIndex)}</p>}
          {marksHere.map((m, i) => (
            <p key={i} className="mt-1 text-[color:var(--ib-ink-2)]">
              {m.label}
            </p>
          ))}
        </div>
      )}
      <p id={descId} className="sr-only" aria-live="polite">
        {a
          ? `${dayLabel(a.d)}: ${format(a.v)}`
          : `From ${format(first.v)} on ${dayLabel(first.d)} to ${format(last.v)} on ${dayLabel(last.d)}. Use the arrow keys to read single days.`}
      </p>
      {placed.length > 0 && (
        <figcaption className="mt-2 flex gap-4 text-xs text-[color:var(--ib-ink-3)]">
          <span className="inline-flex items-center gap-1.5">
            <svg width="12" height="12" aria-hidden="true">
              <circle cx="6" cy="6" r="4.5" fill="var(--ib-accent)" />
            </svg>
            Simulated purchase
          </span>
          {placed.some((m) => m.kind === "sale") && (
            <span className="inline-flex items-center gap-1.5">
              <svg width="12" height="12" aria-hidden="true">
                <rect x="2.5" y="2.5" width="7" height="7" transform="rotate(45 6 6)" fill="none" stroke="var(--ib-ink)" strokeWidth="1.5" />
              </svg>
              Simulated sale
            </span>
          )}
        </figcaption>
      )}
    </figure>
  );
}
