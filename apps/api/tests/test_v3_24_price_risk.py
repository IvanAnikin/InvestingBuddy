"""V3.24 (ADR-134) — historical price-risk measures: maximum drawdown, VaR, expected
shortfall, volatility, and their place in the market data and the investor brief.

Hand-checkable series only; no live calls.
"""

from __future__ import annotations

import asyncio
import math
from datetime import date, timedelta

import pytest

from app.schemas.report_market_data import PriceBlock, PricePointOut
from app.services import price_risk as pr
from app.services import report_market_data_service as svc
from app.services.pipeline import investor_brief as ib


def _series(closes: list[float], start: date = date(2025, 1, 1)) -> list[tuple[str, float]]:
    """One close per calendar day (dates only order the series here)."""
    return [((start + timedelta(days=i)).isoformat(), c) for i, c in enumerate(closes)]


def _zigzag(n: int, base: float = 100.0) -> list[float]:
    """Alternating +1 % / -1 % days: a known daily-return distribution."""
    out = [base]
    for i in range(1, n):
        out.append(out[-1] * (1.01 if i % 2 else 0.99))
    return out


# ── the measures ──────────────────────────────────────────────────────────── #

def test_percentile_matches_linear_interpolation() -> None:
    assert pr.percentile([1, 2, 3, 4, 5], 0.5) == 3
    assert pr.percentile([1, 2, 3, 4, 5], 0.25) == 2
    assert pr.percentile([0, 10], 0.05) == pytest.approx(0.5)
    with pytest.raises(ValueError):
        pr.percentile([], 0.5)


def test_max_drawdown_peak_trough_and_recovery() -> None:
    s = _series([100, 120, 90, 60, 80, 121, 110])
    mdd = pr.max_drawdown(s)
    assert mdd is not None
    assert mdd["pct"] == -50.0  # 120 → 60
    assert mdd["peak_date"] == s[1][0] and mdd["peak_close"] == 120
    assert mdd["trough_date"] == s[3][0] and mdd["trough_close"] == 60
    assert mdd["recovery_date"] == s[5][0]  # 121 >= 120
    assert mdd["days_peak_to_trough"] == 2 and mdd["days_to_recover"] == 2
    assert mdd["recovered"] is True


def test_max_drawdown_not_recovered_and_rising_series() -> None:
    mdd = pr.max_drawdown(_series([100, 80, 90]))
    assert mdd["pct"] == -20.0 and mdd["recovery_date"] is None and not mdd["recovered"]
    flat = pr.max_drawdown(_series([1, 2, 3]))
    assert flat["pct"] == 0.0 and flat["peak_date"] is None
    assert pr.max_drawdown(_series([1])) is None


def test_window_needs_enough_returns() -> None:
    assert pr.window_metrics(_series(_zigzag(pr.MIN_RETURNS))) is None
    assert pr.window_metrics(_series(_zigzag(pr.MIN_RETURNS + 1))) is not None


def test_var_es_and_volatility_on_a_known_distribution() -> None:
    m = pr.window_metrics(_series(_zigzag(201)))
    assert m is not None
    # Every down day is -1 %: VaR and expected shortfall at 95 / 99 % are 1 %.
    assert m["var_95_1d_pct"] == pytest.approx(1.0)
    assert m["var_99_1d_pct"] == pytest.approx(1.0)
    assert m["es_95_1d_pct"] == pytest.approx(1.0)
    assert m["es_99_1d_pct"] == pytest.approx(1.0)
    # Returns ±1 % around a mean of 0 → daily σ ≈ 1 %, annualised ≈ √252 %.
    assert m["volatility_pct"] == pytest.approx(math.sqrt(252), rel=0.01)
    assert m["downside_deviation_pct"] == pytest.approx(math.sqrt(0.5) * math.sqrt(252), rel=0.01)
    assert m["up_days_pct"] == 50.0
    assert m["worst_day"]["pct"] == -1.0 and m["best_day"]["pct"] == 1.0
    assert m["observations"] == 200
    # Ten days of ±1 %: (1.01·0.99)^5 − 1 ≈ −0.05 % → a tiny positive 10-day loss.
    assert m["var_95_10d_pct"] == pytest.approx(0.05, abs=0.01)


def test_one_crash_day_sets_the_tail_and_the_drawdown() -> None:
    closes = [100.0] * 50 + [70.0] + [70.0] * 49
    m = pr.window_metrics(_series(closes))
    assert m is not None
    assert m["worst_day"] == {"date": _series(closes)[50][0], "pct": -30.0}
    assert m["max_drawdown"]["pct"] == -30.0
    assert m["current_drawdown_pct"] == -30.0
    # 1 crash in 99 returns: the 1 % percentile interpolates into it, ES99 is the crash.
    assert m["es_99_1d_pct"] == 30.0
    assert m["var_95_1d_pct"] == 0.0
    assert m["cagr_pct"] is None  # under a year: no annual rate, no Calmar
    assert m["calmar"] is None


def test_cagr_and_calmar_over_a_year() -> None:
    closes = [100 * (1.1 ** (i / 365.25)) for i in range(400)]
    closes[200] = closes[199] * 0.8  # one -20 % day, recovered the next
    m = pr.window_metrics(_series(closes))
    assert m is not None
    assert m["cagr_pct"] == pytest.approx(10.0, abs=0.1)
    assert m["max_drawdown"]["pct"] == pytest.approx(-20.0, abs=0.01)
    assert m["calmar"] == pytest.approx(0.5, abs=0.01)


def test_windows_only_where_the_history_reaches() -> None:
    one_year = _series(_zigzag(366), start=date(2025, 12, 1))
    keys = [w["key"] for w in pr.risk_windows(one_year)]
    assert keys == ["1y"]  # all loaded history is the same window: not repeated
    two_years = _series(_zigzag(731), start=date(2024, 12, 1))
    keys = [w["key"] for w in pr.risk_windows(two_years)]
    assert keys == ["1y", "full"]  # no 3y: the history does not reach back that far
    short = _series(_zigzag(100))
    assert [w["key"] for w in pr.risk_windows(short)] == ["full"]
    assert pr.risk_windows([]) == []
    assert pr.risk_windows([("2025-01-01", 0.0), ("2025-01-02", -1.0)]) == []


# ── the market-data block ─────────────────────────────────────────────────── #

def _price(points: list[tuple[str, float]], **kw) -> PriceBlock:  # noqa: ANN003
    return PriceBlock(state="ok", currency="USD", source="EODHD end-of-day prices",
                      source_url="https://eodhd.com/api/eod/X.US", adjustment="splits_and_dividends",
                      points=[PricePointOut(d=d, c=c) for d, c in points], **kw)


def test_risk_block_from_the_price_block() -> None:
    block = svc.risk_block(_price(_series(_zigzag(300))))
    assert block.state == "ok" and block.currency == "USD"
    assert block.adjustment == "splits_and_dividends"
    assert block.source_url == "https://eodhd.com/api/eod/X.US"
    assert "not a forecast" in block.method
    assert block.windows[0].max_drawdown is not None


def test_risk_block_unavailable_reasons() -> None:
    assert svc.risk_block(PriceBlock(state="unavailable", reason="no_api_key")).reason == "no_prices"
    assert svc.risk_block(_price(_series(_zigzag(20)))).reason == "too_short"


def test_price_risk_for_without_a_ticker_and_from_the_cache(monkeypatch) -> None:
    svc.reset_cache()
    got = asyncio.run(svc.price_risk_for(None, None))
    assert got.state == "unavailable"
    price = _price(_series(_zigzag(300)))
    svc._CACHE[svc._cache_key("ABC", "NASDAQ")] = (  # noqa: SLF001
        __import__("time").monotonic(), {"price": price})

    async def boom(*a, **k):  # noqa: ANN002, ANN003, ANN202
        raise AssertionError("a cached series is not fetched again")

    monkeypatch.setattr(svc, "_price_block", boom)
    assert asyncio.run(svc.price_risk_for("abc", "NASDAQ")).state == "ok"
    svc.reset_cache()


def test_price_risk_for_survives_a_failed_fetch(monkeypatch) -> None:
    svc.reset_cache()

    async def boom(*a, **k):  # noqa: ANN002, ANN003, ANN202
        raise RuntimeError("down")

    monkeypatch.setattr(svc, "_price_block", boom)
    assert asyncio.run(svc.price_risk_for("ABC", "NASDAQ")).reason == "no_prices"


# ── the investor brief ────────────────────────────────────────────────────── #

def _risk_dump() -> dict:
    return svc.risk_block(_price(_series([100.0] * 50 + [70.0] * 50))).model_dump()


def test_price_risk_fact_is_cited_by_the_risks_pool() -> None:
    risk = _risk_dump()
    facts = ib.platform_facts(profile=None, competitors=None, valuation=None, price_risk=risk)
    assert [f["kind"] for f in facts] == ["price_risk"]
    text = facts[0]["statement"]
    assert "maximum drawdown 30.00%" in text and "not a forecast" in text
    assert "Value at Risk at 95%" in text and "not regained by" in text
    assert facts[0]["source_url"] == "https://eodhd.com/api/eod/X.US"
    # A sentence restating the drawdown passes the figure check against the fact.
    assert ib.figure_check("The shares fell 30.00% from their high [F901].", text)
    assert not ib.figure_check("The shares fell 45% from their high [F901].", text)
    pool = ib._pool("risks", {}, {}, facts, {"risks": []})  # noqa: SLF001
    assert pool and pool[-1]["kind"] == "price_risk"
    assert ib._pool("catalysts", {}, {}, facts, {"catalysts": []}) == []  # noqa: SLF001


def test_no_fact_without_a_risk_block() -> None:
    assert ib.price_risk_statement(None) is None
    assert ib.price_risk_statement({"state": "unavailable", "windows": []}) is None
    assert ib.platform_facts(profile=None, competitors=None, valuation=None) == []


def test_price_risk_of_records_a_step_and_never_raises() -> None:
    steps: list[dict] = []

    async def loader(ticker, exchange, *, today=None):  # noqa: ANN001, ANN202
        return svc.risk_block(_price(_series(_zigzag(200))))

    out = asyncio.run(ib.price_risk_of({"ticker": "ABC", "exchange": "NASDAQ"},
                                       steps=steps, loader=loader))
    assert out and out["state"] == "ok" and steps[-1]["step"] == "price_risk"

    async def broken(*a, **k):  # noqa: ANN002, ANN003, ANN202
        raise RuntimeError("x")

    assert asyncio.run(ib.price_risk_of({"ticker": "ABC"}, steps=steps, loader=broken)) is None
    assert steps[-1]["status"].startswith("failed")
    assert asyncio.run(ib.price_risk_of({}, steps=steps)) is None


def test_the_safety_screen_keeps_the_price_risk_fact() -> None:
    facts = ib.platform_facts(profile=None, competitors=None, valuation=None,
                              price_risk=_risk_dump())
    block = {"narratives": {}, "facts": [{"label": f["label"], "text": f["statement"],
                                         "kind": f["kind"]} for f in facts]}
    assert ib.screen_block(block)["facts"] and block["screened_out"] == []


def test_market_data_payload_carries_the_risk_block(monkeypatch) -> None:
    svc.reset_cache()
    price = _price(_series(_zigzag(300)))

    async def fake_price(*a, **k):  # noqa: ANN002, ANN003, ANN202
        return price

    async def fake_fin(*a, **k):  # noqa: ANN002, ANN003, ANN202
        from app.schemas.report_market_data import FinancialsBlock
        return None, FinancialsBlock(state="unavailable", reason="no_cik")

    monkeypatch.setattr(svc, "_price_block", fake_price)
    monkeypatch.setattr(svc, "_bounded_financials", fake_fin)
    got = asyncio.run(svc.market_data_for("ABC", "NASDAQ"))
    assert got["risk"].state == "ok" and got["risk"].windows[0].key in ("1y", "full")
    assert asyncio.run(svc.market_data_for(None, None))["risk"].state == "unavailable"
    svc.reset_cache()


def test_a_price_risk_sentence_may_restate_but_not_grade_or_project() -> None:
    facts = ib.platform_facts(profile=None, competitors=None, valuation=None,
                              price_risk=_risk_dump())
    by_label = {f["label"]: f for f in facts}
    lab = facts[0]["label"]
    ok = (f"The shares fell 30.00% from their high and had not regained it [{lab}].")
    assert not ib.price_risk_judgement(ok, by_label)
    for bad in (
        f"Share-price risk is significant, with a maximum drawdown of 30.00% [{lab}].",
        f"The shares show high share-price volatility of 30.00% [{lab}].",
        f"A drawdown of 30.00%, indicating potential for large losses [{lab}].",
        f"The 30.00% fall shows the stock is volatile [{lab}].",
    ):
        assert ib.price_risk_judgement(bad, by_label), bad
    # A sentence that does not cite the price-risk fact is left to the general rules.
    assert not ib.price_risk_judgement("Revenue growth is significant [F1].",
                                       {"F1": {"kind": "subject", "statement": "x"}})


def test_the_risks_paragraph_drops_a_graded_price_risk_sentence() -> None:
    from tests.test_v3_23_investor_brief import StubClient

    facts = ib.platform_facts(profile=None, competitors=None, valuation=None,
                              price_risk=_risk_dump())
    lab = facts[0]["label"]
    client = StubClient({"sentences": [
        f"Over the window the shares fell 30.00% from their high [{lab}].",
        f"The shares had not regained that high by the end of the window [{lab}].",
        f"Share-price risk is significant, with potential for large losses [{lab}].",
    ]}, {"sentences": []})
    out = asyncio.run(ib.write_paragraph("risks", facts, client=client,
                                         subject={"name": "X", "ticker": "X"}, steps=[]))
    assert out is not None and len(out["sentences"]) == 2
    assert "significant" not in out["text"]
    assert {r["reason"] for r in out["refused"]} == {"price_risk_judged_or_projected"}
