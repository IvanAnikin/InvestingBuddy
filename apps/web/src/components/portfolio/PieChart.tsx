"use client";

import { useState } from "react";
import { sharePct } from "@/lib/simulatedApi";

/**
 * The open positions as shares of a whole. Colours come with the slice (they follow the
 * company, not its rank), and every share is also text in the legend and in the table.
 */

export type Slice = { id: string; label: string; share: number; color: string };

const R = 92;
const HOLE = 56;

function arc(from: number, to: number): string {
  const p = (r: number, a: number) =>
    `${(100 + r * Math.sin(a)).toFixed(3)},${(100 - r * Math.cos(a)).toFixed(3)}`;
  const large = to - from > Math.PI ? 1 : 0;
  return `M${p(R, from)}A${R},${R} 0 ${large} 1 ${p(R, to)}L${p(HOLE, to)}A${HOLE},${HOLE} 0 ${large} 0 ${p(HOLE, from)}Z`;
}

export default function PieChart({ slices, label }: { slices: Slice[]; label: string }) {
  const [active, setActive] = useState<string | null>(null);
  const focus = slices.find((s) => s.id === active) ?? null;
  const starts = slices.map((_, i) =>
    slices.slice(0, i).reduce((sum, s) => sum + s.share, 0),
  );

  return (
    <div className="flex flex-wrap items-center gap-5" data-testid="portfolio-pie">
      <svg viewBox="0 0 200 200" className="w-44 shrink-0" role="img" aria-label={`${label}: ${slices.map((s) => `${s.label} ${sharePct(s.share)}`).join(", ")}`}>
        {slices.length === 1 ? (
          <circle cx="100" cy="100" r={(R + HOLE) / 2} fill="none" stroke={slices[0].color} strokeWidth={R - HOLE} />
        ) : (
          slices.map((s, i) => (
            <path
              key={s.id}
              d={arc(starts[i] * 2 * Math.PI, (starts[i] + s.share) * 2 * Math.PI)}
              fill={s.color}
              stroke="#060913"
              strokeWidth="2"
              opacity={active && active !== s.id ? 0.45 : 1}
              onPointerEnter={() => setActive(s.id)}
              onPointerLeave={() => setActive(null)}
              data-testid="pie-slice"
            />
          ))
        )}
        <text x="100" y="98" textAnchor="middle" fontSize="17" fontWeight="600" fill="var(--ib-ink)">
          {focus ? sharePct(focus.share) : slices.length}
        </text>
        <text x="100" y="115" textAnchor="middle" fontSize="11" fill="var(--ib-ink-3)">
          {focus ? focus.label.slice(0, 12) : "open"}
        </text>
      </svg>
      <ul className="min-w-32 flex-1 space-y-1">
        {slices.map((s) => (
          <li
            key={s.id}
            className="flex items-center gap-2 text-sm text-[color:var(--ib-ink-2)]"
            onPointerEnter={() => setActive(s.id)}
            onPointerLeave={() => setActive(null)}
            data-testid="pie-legend"
          >
            <span aria-hidden="true" className="h-2.5 w-2.5 shrink-0 rounded-sm" style={{ background: s.color }} />
            <span className="ib-breakable flex-1">{s.label}</span>
            <span className="tabular-nums text-[color:var(--ib-ink)]">{sharePct(s.share)}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}
