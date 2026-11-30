"""The simulated portfolio's arithmetic — V3.22 (ADR-124). Pure: no I/O, no clock.

Every purchase carries the same stake (``STAKE`` units). For trade *i*, with ``A`` the
adjusted close on or before a day:

    r_i(t)     = A(min(t, exit_i)) / A(entry_i) - 1
    value_i(t) = STAKE * (1 + r_i(t))
    R(t)       = mean of r_i(t) over the selected trades bought on or before t

A sold trade's percentage is frozen at its exit day. ``R`` is an average over purchases,
so the line steps toward zero when a stock is bought; its last point is the headline.

Unknown is a state. A trade whose entry day has no price within ``MAX_CARRY_DAYS`` has no
percentage and is left out of the total, which then says how many it covers.
"""

from __future__ import annotations

from bisect import bisect_right
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import Any

STAKE = 100.0
#: A close this many calendar days old still stands for a day without one (weekend,
#: holiday). Past it, an entry price is unknown and a current price is stale.
MAX_CARRY_DAYS = 7

Listing = tuple[str, str]


@dataclass(frozen=True)
class Series:
    """Adjusted closes of one listing, ascending by day."""

    days: Sequence[date]
    adjusted: Sequence[float]

    def at(self, day: date, *, max_age: int | None = None) -> float | None:
        i = bisect_right(self.days, day) - 1
        if i < 0 or (max_age is not None and (day - self.days[i]).days > max_age):
            return None
        return self.adjusted[i]

    @property
    def last_day(self) -> date | None:
        return self.days[-1] if self.days else None


@dataclass(frozen=True)
class Trade:
    id: str
    listing: Listing
    entry: date
    exit: date | None = None


@dataclass(frozen=True)
class TradeResult:
    id: str
    #: Fraction (0.10 is +10 %); None when it cannot be computed.
    ret: float | None
    value: float | None
    open: bool
    #: The day the percentage stands for (the exit day when sold).
    as_of: date | None
    stale: bool


@dataclass(frozen=True)
class Performance:
    selected: int
    counted: int
    open_count: int
    sold_count: int
    ret: float | None
    invested: float
    value: float | None
    best: TradeResult | None
    worst: TradeResult | None
    results: list[TradeResult]
    points: list[dict[str, Any]] = field(default_factory=list)


def _ret(trade: Trade, series: Series | None, day: date) -> float | None:
    if series is None:
        return None
    start = series.at(trade.entry, max_age=MAX_CARRY_DAYS)
    end = series.at(day)
    if start is None or end is None or start <= 0:
        return None
    return end / start - 1.0


def trade_result(trade: Trade, series: Series | None, today: date) -> TradeResult:
    is_open = trade.exit is None
    last = series.last_day if series else None
    if trade.exit is not None:
        as_of: date | None = trade.exit
        # The exit day needs its own price: an older carried one is not the sale.
        known = series.at(trade.exit, max_age=MAX_CARRY_DAYS) if series else None
        ret = _ret(trade, series, trade.exit) if known is not None else None
    else:
        as_of = last
        ret = _ret(trade, series, last) if last else None
    return TradeResult(
        id=trade.id, ret=ret, value=None if ret is None else STAKE * (1 + ret),
        open=is_open, as_of=as_of if ret is not None else None,
        stale=bool(is_open and last and (today - last).days > MAX_CARRY_DAYS))


def performance(trades: Sequence[Trade], prices: Mapping[Listing, Series],
                today: date) -> Performance:
    """Headline, per-trade results and the line for the SELECTED trades."""
    results = [trade_result(t, prices.get(t.listing), today) for t in trades]
    usable = [(t, r) for t, r in zip(trades, results, strict=True) if r.ret is not None]
    rets = [r.ret for _, r in usable if r.ret is not None]
    ranked = sorted((r for _, r in usable), key=lambda r: r.ret or 0.0)
    return Performance(
        selected=len(trades), counted=len(usable),
        open_count=sum(1 for t in trades if t.exit is None),
        sold_count=sum(1 for t in trades if t.exit is not None),
        ret=sum(rets) / len(rets) if rets else None,
        invested=STAKE * len(usable),
        value=sum(r.value or 0.0 for _, r in usable) if usable else None,
        best=ranked[-1] if ranked else None, worst=ranked[0] if ranked else None,
        results=results, points=_line([t for t, _ in usable], prices))


def _line(trades: Sequence[Trade], prices: Mapping[Listing, Series]) -> list[dict[str, Any]]:
    if not trades:
        return []
    start = min(t.entry for t in trades)
    days = sorted({d for t in trades for d in prices[t.listing].days if d >= start}
                  | {t.entry for t in trades} | {t.exit for t in trades if t.exit})
    points: list[dict[str, Any]] = []
    for day in days:
        held = [t for t in trades if t.entry <= day]
        rets = [r for t in held
                if (r := _ret(t, prices[t.listing],
                              min(day, t.exit) if t.exit else day)) is not None]
        if not rets:
            continue
        mean = sum(rets) / len(rets)
        points.append({"d": day, "r": mean, "n": len(rets), "invested": STAKE * len(rets),
                       "value": STAKE * len(rets) * (1 + mean)})
    return points


def shares(results: Sequence[TradeResult]) -> dict[str, dict[str, float]]:
    """``{trade id: {equal, by_value}}`` over the OPEN trades with a known value."""
    held = [r for r in results if r.open and r.value is not None]
    total = sum(r.value or 0.0 for r in held)
    if not held or total <= 0:
        return {}
    return {r.id: {"equal": 1 / len(held), "by_value": (r.value or 0.0) / total}
            for r in held}


__all__ = ["MAX_CARRY_DAYS", "STAKE", "Listing", "Performance", "Series", "Trade",
           "TradeResult", "performance", "shares", "trade_result"]
