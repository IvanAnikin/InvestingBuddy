"""ADR-132: Massive's longer daily history for the report price chart.

No network: the Massive HTTP leg runs on an ``httpx.MockTransport`` and the EODHD leg
is replaced in the service.
"""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta

import httpx
import pytest

from app.integrations.providers import massive_price_provider as massive
from app.schemas.report_market_data import FinancialsBlock, PriceBlock, PricePointOut
from app.services import report_market_data_service as svc

KEY = "SECRET-massive-key-456"
TODAY = date(2026, 12, 3)


def _ms(day: date) -> int:
    # Start of the trading day in US Eastern time, as Massive stamps a daily bar.
    return int(datetime(day.year, day.month, day.day, tzinfo=massive._EASTERN).timestamp() * 1000)


def _bars(start: date, n: int, first: float = 10.0, step: float = 0.05) -> list[dict]:
    return [{"t": _ms(start + timedelta(days=i)), "c": round(first + i * step, 4),
             "o": 1, "h": 1, "l": 1, "v": 1} for i in range(n)]


@pytest.fixture(autouse=True)
def _env(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("MASSIVE_API_KEY", KEY)
    monkeypatch.delenv("MASSIVE_HISTORY_YEARS", raising=False)
    svc.reset_cache()
    yield
    svc.reset_cache()


@pytest.fixture
def http(monkeypatch: pytest.MonkeyPatch):
    """Massive's HTTP leg: ``http.status`` and ``http.payload`` answer, ``http.seen`` records."""

    class State:
        status = 200
        payload: object = {"status": "OK", "results": _bars(date(2024, 12, 4), 730)}
        seen: list[httpx.Request] = []

    state = State()
    state.seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        state.seen.append(request)
        return httpx.Response(state.status, content=json.dumps(state.payload).encode(),
                              headers={"content-type": "application/json"})

    monkeypatch.setattr(
        massive, "_client", lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    return state


def _eod_block(first: str, last: str, n: int = 251) -> PriceBlock:
    start = date.fromisoformat(first)
    pts = [PricePointOut(d=(start + timedelta(days=i)).isoformat(), c=20.0 + i) for i in range(n)]
    return PriceBlock(state="ok", currency="USD", points=pts, first_date=first, last_date=last,
                      last_close=pts[-1].c, change_pct=1.0, adjusted=True,
                      adjustment="splits_and_dividends")


@pytest.fixture(autouse=True)
def _no_financials(monkeypatch: pytest.MonkeyPatch):
    async def none(ticker, exchange):  # noqa: ANN001, ANN202
        return None, FinancialsBlock(state="unavailable", reason="no_cik")

    monkeypatch.setattr(svc, "_bounded_financials", none)


@pytest.fixture
def eod(monkeypatch: pytest.MonkeyPatch):
    class State:
        block: PriceBlock = _eod_block("2025-12-03", "2026-12-02")
        calls = 0

    state = State()

    async def fake(ticker, exchange, today):  # noqa: ANN001, ANN202
        state.calls += 1
        return state.block

    monkeypatch.setattr(svc, "_eodhd_price_block", fake)
    return state


# --- the client -------------------------------------------------------------------


async def test_the_key_travels_in_a_header_and_never_in_the_url(http) -> None:
    got = await massive.daily_closes("PDEX", date(2024, 12, 4), TODAY)
    req = http.seen[0]
    assert req.headers["Authorization"] == f"Bearer {KEY}"
    assert KEY not in str(req.url) and KEY not in got.source_url
    assert req.url.path == "/v2/aggs/ticker/PDEX/range/1/day/2024-12-04/2026-12-03"
    assert req.url.params["adjusted"] == "true" and req.url.params["sort"] == "asc"


async def test_bars_are_read_by_eastern_trading_day(http) -> None:
    got = await massive.daily_closes("PDEX", date(2024, 12, 4), TODAY)
    assert got.closes[0] == ("2024-12-04", 10.0)
    assert len(got.closes) == 730
    assert [d for d, _ in got.closes] == sorted(d for d, _ in got.closes)


def test_non_positive_closes_and_bad_bars_are_dropped() -> None:
    payload = {"results": [{"t": _ms(date(2026, 1, 2)), "c": 0}, {"t": "x", "c": 5},
                           {"t": _ms(date(2026, 1, 5)), "c": 7.5}, "junk"]}
    assert massive.parse_bars(payload) == [("2026-01-05", 7.5)]


@pytest.mark.parametrize(("status", "exc"), [
    (401, massive.MassiveAuthError), (403, massive.MassiveAuthError),
    (404, massive.MassiveNotFoundError), (429, massive.MassiveRateLimitError),
    (500, massive.MassiveError),
])
async def test_http_errors_map_to_their_kind(http, status, exc) -> None:
    http.status = status
    with pytest.raises(exc):
        await massive.daily_closes("PDEX", date(2024, 12, 4), TODAY)


async def test_an_empty_result_is_not_found(http) -> None:
    http.payload = {"status": "OK", "resultsCount": 0}
    with pytest.raises(massive.MassiveNotFoundError):
        await massive.daily_closes("ZZZZ", date(2024, 12, 4), TODAY)


def test_history_start_follows_the_plan_years(monkeypatch: pytest.MonkeyPatch) -> None:
    assert massive.history_start(TODAY) == date(2024, 12, 4)
    monkeypatch.setenv("MASSIVE_HISTORY_YEARS", "5")
    assert massive.history_start(TODAY) == date(2021, 12, 4)
    monkeypatch.setenv("MASSIVE_HISTORY_YEARS", "nonsense")
    assert massive.history_start(TODAY) == date(2024, 12, 4)
    assert massive.history_start(date(2028, 2, 29)) == date(2026, 3, 1)


# --- the market-data service ----------------------------------------------------------


async def test_a_longer_massive_series_replaces_eodhd(http, eod) -> None:
    price = (await svc.market_data_for("PDEX", "US", today=TODAY))["price"]
    assert price.state == "ok"
    assert price.first_date == "2024-12-04" and len(price.points) == 730
    assert price.source == "Massive end-of-day aggregates"
    assert price.adjustment == "splits" and price.adjusted is True
    assert price.last_close == price.points[-1].c
    assert KEY not in (price.source_url or "")
    assert eod.calls == 1


async def test_eodhd_stays_when_it_reaches_as_far(http, eod) -> None:
    eod.block = _eod_block("2021-12-03", "2026-12-02")
    price = (await svc.market_data_for("PDEX", "US", today=TODAY))["price"]
    assert price.first_date == "2021-12-03"
    assert price.adjustment == "splits_and_dividends"


async def test_massive_carries_the_chart_when_eodhd_is_rate_limited(http, eod) -> None:
    eod.block = PriceBlock(state="unavailable", reason="rate_limited", currency="USD")
    price = (await svc.market_data_for("PDEX", "US", today=TODAY))["price"]
    assert price.state == "ok" and price.source == "Massive end-of-day aggregates"


async def test_a_massive_failure_leaves_eodhd(http, eod) -> None:
    http.status = 429
    price = (await svc.market_data_for("PDEX", "US", today=TODAY))["price"]
    assert price.first_date == "2025-12-03"
    assert price.adjustment == "splits_and_dividends"


async def test_massive_is_not_read_without_a_key_or_outside_the_us(
    http, eod, monkeypatch: pytest.MonkeyPatch
) -> None:
    await svc.market_data_for("VOD", "LSE", today=TODAY)
    monkeypatch.delenv("MASSIVE_API_KEY")
    await svc.market_data_for("PDEX", "US", today=TODAY)
    assert http.seen == [] and eod.calls == 2


async def test_the_key_is_never_logged(http, eod, caplog) -> None:
    caplog.set_level("DEBUG")
    http.status = 403
    await svc.market_data_for("PDEX", "US", today=TODAY)
    assert KEY not in caplog.text
