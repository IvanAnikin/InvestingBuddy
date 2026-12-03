/**
 * Price-history periods for the report page chart and the investor PDF (ADR-131).
 *
 * Pure helpers over the end-of-day closes the API returns. A period is a window ending
 * on the last close: nothing is interpolated, and a period the loaded history does not
 * reach back to is not offered — a "5-year" button over one year of data would draw the
 * same year and call it five.
 */

export type PricePoint = { d: string; c: number };

export type PeriodKey = "all" | "1y" | "3m" | "1w";

export const PERIODS: { key: PeriodKey; label: string; long: string }[] = [
  { key: "all", label: "All", long: "all loaded history" },
  { key: "1y", label: "1Y", long: "last 12 months" },
  { key: "3m", label: "3M", long: "last 3 months" },
  { key: "1w", label: "1W", long: "last week" },
];

function utc(iso: string): Date {
  return new Date(`${iso.slice(0, 10)}T00:00:00Z`);
}

/** First calendar day of `key`'s window ending on `last` (YYYY-MM-DD); null for "all". */
export function periodStart(key: PeriodKey, last: string): string | null {
  const d = utc(last);
  if (Number.isNaN(d.getTime())) return null;
  if (key === "all") return null;
  if (key === "1y") d.setUTCFullYear(d.getUTCFullYear() - 1);
  else if (key === "3m") d.setUTCMonth(d.getUTCMonth() - 3);
  else d.setUTCDate(d.getUTCDate() - 7);
  return d.toISOString().slice(0, 10);
}

/** The closes inside `key`'s window, in date order. */
export function periodPoints(points: PricePoint[], key: PeriodKey): PricePoint[] {
  if (points.length === 0) return [];
  const start = periodStart(key, points[points.length - 1].d);
  return start === null ? points : points.filter((p) => p.d >= start);
}

/**
 * True when the loaded history reaches back past the window's start, so the window is a
 * real part of it, and the window holds at least two closes. "All" needs two closes.
 */
export function periodAvailable(points: PricePoint[], key: PeriodKey): boolean {
  if (points.length < 2) return false;
  if (key === "all") return true;
  const start = periodStart(key, points[points.length - 1].d);
  return start !== null && points[0].d < start && periodPoints(points, key).length >= 2;
}

/** Change of the last close over the first close of the points, in percent. */
export function changePct(points: PricePoint[]): number | null {
  if (points.length < 2) return null;
  const first = points[0].c;
  const last = points[points.length - 1].c;
  return first > 0 ? (last / first - 1) * 100 : null;
}

/** The default period: the last year when the history is longer, otherwise all of it. */
export function defaultPeriod(points: PricePoint[]): PeriodKey {
  return periodAvailable(points, "1y") ? "1y" : "all";
}

/** At most `limit` evenly spaced points; the first and the last are kept exactly. */
export function thin(points: PricePoint[], limit = 260): PricePoint[] {
  const n = points.length;
  if (n <= limit) return points;
  const picks = new Set<number>();
  for (let i = 0; i < limit; i++) picks.add(Math.round((i * (n - 1)) / (limit - 1)));
  return [...picks].sort((a, b) => a - b).map((i) => points[i]);
}

/** "close adjusted for splits and dividends" / "for splits" / "close", from the API's flags. */
export function closeWords(p: { adjusted?: boolean; adjustment?: string | null }): string {
  const a = p.adjustment ?? (p.adjusted ? "splits_and_dividends" : "none");
  if (a === "splits_and_dividends") return "close adjusted for splits and dividends";
  if (a === "splits") return "close adjusted for splits";
  return "close";
}
