"""V3.22 — the simulated portfolio's arithmetic (spec §3): pure, hand-checked numbers."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from app.services.simulated.performance import (
    Series,
    Trade,
    performance,
    shares,
    trade_result,
)

D = date(2026, 11, 2)


def day(n: int) -> date:
    return D + timedelta(days=n)


def series(*points: tuple[int, float]) -> Series:
    return Series([day(n) for n, _ in points], [v for _, v in points])


A, B, C = ("A", "US"), ("B", "US"), ("C", "US")
PRICES = {
    A: series((0, 10.0), (5, 10.5), (10, 11.0)),          # +10 %
    B: series((5, 25.0), (10, 24.0)),                     # -4 %
    C: series((0, 8.0), (5, 10.4), (10, 99.0)),           # sold on day 5 at +30 %
}
TRADES = [Trade("a", A, day(0)), Trade("b", B, day(5)), Trade("c", C, day(0), day(5))]


def test_the_specs_worked_example() -> None:
    p = performance(TRADES, PRICES, day(10))
    assert p.ret == pytest.approx(0.12)
    assert (p.selected, p.counted, p.open_count, p.sold_count) == (3, 3, 2, 1)
    assert performance(TRADES[:2], PRICES, day(10)).ret == pytest.approx(0.03)
    assert performance(TRADES[:1], PRICES, day(10)).ret == pytest.approx(0.10)
    assert p.best and p.best.id == "c" and p.worst and p.worst.id == "b"
    assert p.invested == 300 and p.value == pytest.approx(336)


def test_shares_are_equal_at_cost_and_by_value_over_open_trades() -> None:
    s = shares(performance(TRADES, PRICES, day(10)).results)
    assert set(s) == {"a", "b"}
    assert s["a"]["equal"] == 0.5 and s["b"]["equal"] == 0.5
    assert s["a"]["by_value"] == pytest.approx(110 / 206)
    assert s["b"]["by_value"] == pytest.approx(96 / 206)


def test_a_sold_trade_is_frozen() -> None:
    assert trade_result(TRADES[2], PRICES[C], day(10)).ret == pytest.approx(0.30)
    assert trade_result(TRADES[2], PRICES[C], day(10)).as_of == day(5)


def test_the_line_averages_what_was_bought_and_ends_at_the_headline() -> None:
    p = performance(TRADES, PRICES, day(10))
    by_day = {pt["d"]: pt for pt in p.points}
    assert by_day[day(0)]["r"] == 0 and by_day[day(0)]["n"] == 2
    # Day 5: A +5 %, C +30 %, B just bought at 0 → the mean steps down to 35/3 %.
    assert by_day[day(5)]["r"] == pytest.approx((0.05 + 0.30 + 0) / 3)
    assert by_day[day(5)]["n"] == 3 and by_day[day(5)]["invested"] == 300
    assert p.points[-1]["r"] == pytest.approx(p.ret)


def test_a_split_and_a_dividend_restated_through_one_series_do_not_distort() -> None:
    # 2:1 split after entry: raw 100 → 52; adjusted history restated to 50 → 52.
    restated = series((0, 50.0), (10, 52.0))
    assert trade_result(Trade("x", A, day(0)), restated, day(10)).ret == pytest.approx(0.04)


def test_holidays_and_different_calendars_carry_the_previous_close() -> None:
    prices = {A: series((0, 10.0), (4, 12.0)), B: series((0, 10.0), (3, 11.0))}
    p = performance([Trade("a", A, day(0)), Trade("b", B, day(0))], prices, day(4))
    assert [pt["d"] for pt in p.points] == [day(0), day(3), day(4)]
    assert p.points[1]["r"] == pytest.approx(0.05)
    assert p.ret == pytest.approx(0.15)


def test_unknown_is_left_out_and_never_zero() -> None:
    late = Trade("late", A, day(-30))  # no price near its entry day
    none = Trade("none", ("Z", "US"), day(0))
    p = performance([TRADES[0], late, none], PRICES, day(10))
    assert (p.selected, p.counted) == (3, 1)
    assert p.ret == pytest.approx(0.10)
    assert [r.ret for r in p.results][1:] == [None, None]
    assert performance([none], PRICES, day(10)).ret is None
    assert performance([], PRICES, day(10)).points == []


def test_a_sale_without_its_own_price_is_unknown() -> None:
    t = Trade("x", A, day(0), day(40))
    assert trade_result(t, PRICES[A], day(50)).ret is None


def test_stale_is_flagged_but_still_counted() -> None:
    r = trade_result(TRADES[0], PRICES[A], day(30))
    assert r.stale and r.ret == pytest.approx(0.10)
    assert not trade_result(TRADES[0], PRICES[A], day(12)).stale


def test_bought_at_the_last_close_is_zero_percent() -> None:
    assert trade_result(Trade("x", A, day(10)), PRICES[A], day(10)).ret == 0
