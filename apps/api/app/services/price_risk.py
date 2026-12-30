"""Price risk measures from a share's end-of-day closes (V3.24, ADR-134).

Descriptive statistics of the past, computed from the same daily closes the price chart
draws (EODHD adjusted closes or Massive split-adjusted closes). Nothing here forecasts:
a historical Value at Risk says how large the daily losses in the window were, not how
large the next one will be.

Per window (the last year, the last three years, all loaded history — a window is given
only when the loaded history covers it):

* **Maximum drawdown** — the largest fall from a running high to a later low, with the
  peak, the trough, and the first day the close regained the peak (``None`` if it never
  did inside the window).
* **Current drawdown** — the last close against the window's highest close.
* **Historical VaR 95 % / 99 %, 1 day** — the 5th / 1st percentile of the daily simple
  returns (linear interpolation between order statistics), stated as a positive loss.
* **Expected shortfall (CVaR) 95 % / 99 %, 1 day** — the mean of the daily returns at or
  below that percentile, as a positive loss.
* **Historical VaR 95 %, 10 days** — the 5th percentile of overlapping 10-trading-day
  returns, as a positive loss.
* **Volatility** — sample standard deviation of daily returns × √252; **downside
  deviation** — root mean square of the negative daily returns × √252 (target 0).
* **Worst and best day**, the share of up days, the total return, the annual growth rate
  (CAGR; only for a window of a year or more) and the **Calmar ratio** (CAGR divided by
  the maximum drawdown; only with CAGR).

Every percentage is rounded to two decimals; a measure that cannot be computed is
``None``. No risk-free rate is assumed, so no Sharpe ratio is given.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from datetime import date, timedelta
from typing import Any

TRADING_DAYS = 252
#: A window needs at least this many daily returns, or it is not computed.
MIN_RETURNS = 60
TEN_DAY = 10

WINDOWS: tuple[tuple[str, str, int | None], ...] = (
    ("1y", "Last 12 months", 365),
    ("3y", "Last 3 years", 3 * 365),
    ("full", "All loaded history", None),
)
#: A window whose start the history misses by more than this many days is not offered.
_START_SLACK_DAYS = 7

METHOD = (
    "Historical measures from end-of-day closes: daily simple returns, VaR and expected "
    "shortfall as empirical percentiles, volatility annualised with 252 trading days. "
    "Past prices only; not a forecast."
)


def _r2(x: float | None) -> float | None:
    return None if x is None or not math.isfinite(x) else round(x, 2)


def percentile(values: Sequence[float], q: float) -> float:
    """The ``q`` (0..1) percentile with linear interpolation (numpy's default method)."""
    s = sorted(values)
    if not s:
        raise ValueError("no values")
    pos = (len(s) - 1) * q
    lo = math.floor(pos)
    hi = math.ceil(pos)
    return s[lo] + (s[hi] - s[lo]) * (pos - lo)


def max_drawdown(series: Sequence[tuple[str, float]]) -> dict[str, Any] | None:
    """The largest peak-to-trough fall of ``(date, close)`` pairs in date order."""
    if len(series) < 2:
        return None
    peak_i = 0
    best: tuple[float, int, int] | None = None  # (drawdown, peak index, trough index)
    for i, (_, c) in enumerate(series):
        if c > series[peak_i][1]:
            peak_i = i
        dd = c / series[peak_i][1] - 1
        if best is None or dd < best[0]:
            best = (dd, peak_i, i)
    if best is None or best[0] >= 0:
        return {"pct": 0.0, "peak_date": None, "peak_close": None, "trough_date": None,
                "trough_close": None, "recovery_date": None, "days_peak_to_trough": 0,
                "days_to_recover": None, "recovered": True}
    dd, p, t = best
    peak_close = series[p][1]
    recovery = next((series[j][0] for j in range(t + 1, len(series))
                     if series[j][1] >= peak_close), None)
    pd_, td = date.fromisoformat(series[p][0]), date.fromisoformat(series[t][0])
    return {
        "pct": _r2(dd * 100),
        "peak_date": series[p][0], "peak_close": peak_close,
        "trough_date": series[t][0], "trough_close": series[t][1],
        "recovery_date": recovery,
        "days_peak_to_trough": (td - pd_).days,
        "days_to_recover": (date.fromisoformat(recovery) - td).days if recovery else None,
        "recovered": recovery is not None,
    }


def window_metrics(series: Sequence[tuple[str, float]]) -> dict[str, Any] | None:
    """Every measure for one window of ``(date, close)``; ``None`` when too short."""
    closes = [c for _, c in series]
    rets = [closes[i] / closes[i - 1] - 1 for i in range(1, len(closes))]
    if len(rets) < MIN_RETURNS:
        return None
    n = len(rets)
    mean = sum(rets) / n
    vol = math.sqrt(sum((r - mean) ** 2 for r in rets) / (n - 1)) * math.sqrt(TRADING_DAYS)
    downside = math.sqrt(sum(min(r, 0.0) ** 2 for r in rets) / n) * math.sqrt(TRADING_DAYS)

    def var_es(q: float) -> tuple[float, float]:
        cut = percentile(rets, q)
        tail = [r for r in rets if r <= cut]
        return -cut, -(sum(tail) / len(tail))

    var95, es95 = var_es(0.05)
    var99, es99 = var_es(0.01)
    ten = [closes[i] / closes[i - TEN_DAY] - 1 for i in range(TEN_DAY, len(closes))]
    var95_10d = -percentile(ten, 0.05) if len(ten) >= MIN_RETURNS // 2 else None

    worst_i = min(range(n), key=lambda i: rets[i])
    best_i = max(range(n), key=lambda i: rets[i])
    start, end = date.fromisoformat(series[0][0]), date.fromisoformat(series[-1][0])
    years = (end - start).days / 365.25
    total = closes[-1] / closes[0] - 1
    cagr = (closes[-1] / closes[0]) ** (1 / years) - 1 if years >= 0.98 else None
    mdd = max_drawdown(series)
    high = max(closes)
    calmar = (cagr / abs(mdd["pct"] / 100) if cagr is not None and mdd and mdd["pct"]
              else None)
    return {
        "start_date": series[0][0],
        "end_date": series[-1][0],
        "observations": n,
        "total_return_pct": _r2(total * 100),
        "cagr_pct": _r2(cagr * 100) if cagr is not None else None,
        "volatility_pct": _r2(vol * 100),
        "downside_deviation_pct": _r2(downside * 100),
        "max_drawdown": mdd,
        "current_drawdown_pct": _r2((closes[-1] / high - 1) * 100),
        "var_95_1d_pct": _r2(var95 * 100),
        "var_99_1d_pct": _r2(var99 * 100),
        "es_95_1d_pct": _r2(es95 * 100),
        "es_99_1d_pct": _r2(es99 * 100),
        "var_95_10d_pct": _r2(var95_10d * 100) if var95_10d is not None else None,
        "worst_day": {"date": series[worst_i + 1][0], "pct": _r2(rets[worst_i] * 100)},
        "best_day": {"date": series[best_i + 1][0], "pct": _r2(rets[best_i] * 100)},
        "up_days_pct": _r2(sum(1 for r in rets if r > 0) / n * 100),
        "calmar": _r2(calmar),
    }


def risk_windows(series: Sequence[tuple[str, float]]) -> list[dict[str, Any]]:
    """The windows the history covers, newest-first definitions, each with its measures."""
    clean = sorted((d[:10], float(c)) for d, c in series if isinstance(c, (int, float)) and c > 0)
    if len(clean) < 2:
        return []
    first, last = date.fromisoformat(clean[0][0]), date.fromisoformat(clean[-1][0])
    out: list[dict[str, Any]] = []
    seen_starts: set[str] = set()
    for key, label, days in WINDOWS:
        if days is None:
            part = clean
        else:
            start = last - timedelta(days=days)
            if first > start + timedelta(days=_START_SLACK_DAYS):
                continue  # the loaded history does not reach back this far
            part = [p for p in clean if date.fromisoformat(p[0]) >= start]
        if part[0][0] in seen_starts:
            continue  # all loaded history is the same window as a shorter one
        metrics = window_metrics(part)
        if metrics is None:
            continue
        seen_starts.add(part[0][0])
        out.append({"key": key, "label": label, **metrics})
    return out
