"""Massive (formerly Polygon.io) daily closes for a US stock — chart history only.

ADR-132. The report's price chart takes EODHD end-of-day closes, which the free EODHD
plan limits to one year. Massive's free "Stocks Basic" plan returns two years of daily
bars for every US ticker (5 requests a minute, individual use), so when
``MASSIVE_API_KEY`` is set the chart uses Massive's longer series.

* Endpoint: ``GET /v2/aggs/ticker/{TICKER}/range/1/day/{from}/{to}?adjusted=true&sort=asc``.
* ``adjusted=true`` adjusts for splits only (not dividends), so a split never shows as a
  crash; the last close is the traded close.
* The key travels in the ``Authorization: Bearer`` header, never in a URL, a log line
  or a stored value. ``source_url`` is the key-free request URL.
* A bar's ``t`` is the start of the day in US Eastern time; the trading date is read in
  that zone.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import date, datetime
from zoneinfo import ZoneInfo

import httpx

_EASTERN = ZoneInfo("America/New_York")
DEFAULT_BASE_URL = "https://api.massive.com"
#: The free plan's depth; a paid plan's key can set more with MASSIVE_HISTORY_YEARS.
DEFAULT_HISTORY_YEARS = 2
MAX_HISTORY_YEARS = 20
_TIMEOUT = 30.0
_LIMIT = 50000


class MassiveError(Exception):
    """Massive could not be read (network, unexpected payload, HTTP 5xx)."""


class MassiveAuthError(MassiveError):
    """HTTP 401/403: the key is wrong, or the plan does not cover the request."""


class MassiveRateLimitError(MassiveError):
    """HTTP 429: the per-minute request quota is used up."""


class MassiveNotFoundError(MassiveError):
    """HTTP 404 or no bars: Massive has no daily bars for this ticker."""


@dataclass(frozen=True)
class MassiveCloses:
    #: (YYYY-MM-DD, split-adjusted close) in date order.
    closes: list[tuple[str, float]]
    source_url: str


def api_key() -> str:
    return os.environ.get("MASSIVE_API_KEY", "").strip()


def configured() -> bool:
    return bool(api_key())


def history_years() -> int:
    raw = os.environ.get("MASSIVE_HISTORY_YEARS", "").strip()
    try:
        years = int(raw) if raw else DEFAULT_HISTORY_YEARS
    except ValueError:
        years = DEFAULT_HISTORY_YEARS
    return max(1, min(years, MAX_HISTORY_YEARS))


def history_start(today: date) -> date:
    """The first day the plan serves: ``history_years`` before today, plus a day of
    margin so a request at the edge of the window is not refused."""
    years = history_years()
    try:
        start = today.replace(year=today.year - years)
    except ValueError:  # 29 February
        start = today.replace(year=today.year - years, day=28)
    return date.fromordinal(start.toordinal() + 1)


def _trading_day(ms: object) -> str | None:
    if not isinstance(ms, (int, float)) or isinstance(ms, bool):
        return None
    return datetime.fromtimestamp(ms / 1000, tz=_EASTERN).date().isoformat()


def parse_bars(payload: object) -> list[tuple[str, float]]:
    """Positive closes by trading day from an aggregates payload, in date order."""
    if not isinstance(payload, dict):
        raise MassiveError("Massive returned an unexpected payload")
    results = payload.get("results")
    if not isinstance(results, list):
        return []
    by_day: dict[str, float] = {}
    for bar in results:
        if not isinstance(bar, dict):
            continue
        close = bar.get("c")
        day = _trading_day(bar.get("t"))
        if day and isinstance(close, (int, float)) and not isinstance(close, bool) and close > 0:
            by_day[day] = float(close)
    return sorted(by_day.items())


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=_TIMEOUT)


def _ticker(ticker: str) -> str:
    # Massive writes share classes with a dot (BRK.B); EODHD-style dashes are mapped.
    return ticker.strip().upper().replace("-", ".")


async def daily_closes(ticker: str, start: date, end: date) -> MassiveCloses:
    """Split-adjusted daily closes from ``start`` to ``end`` (inclusive). Raises a
    ``MassiveError`` subclass when nothing usable comes back."""
    key = api_key()
    if not key:
        raise MassiveAuthError("MASSIVE_API_KEY is not configured")
    base = os.environ.get("MASSIVE_BASE_URL", DEFAULT_BASE_URL).rstrip("/")
    url = (f"{base}/v2/aggs/ticker/{_ticker(ticker)}/range/1/day/"
           f"{start.isoformat()}/{end.isoformat()}")
    params = {"adjusted": "true", "sort": "asc", "limit": str(_LIMIT)}
    try:
        async with _client() as client:
            response = await client.get(
                url, params=params, headers={"Authorization": f"Bearer {key}"})
    except httpx.HTTPError as exc:
        raise MassiveError(f"Massive could not be reached: {type(exc).__name__}") from exc
    if response.status_code in (401, 403):
        raise MassiveAuthError(f"Massive refused the request (HTTP {response.status_code})")
    if response.status_code == 404:
        raise MassiveNotFoundError("Massive has no bars for this ticker")
    if response.status_code == 429:
        raise MassiveRateLimitError("Massive request quota used up (HTTP 429)")
    if response.status_code >= 400:
        raise MassiveError(f"Massive returned HTTP {response.status_code}")
    try:
        payload = response.json()
    except ValueError as exc:
        raise MassiveError("Massive returned a non-JSON response") from exc
    closes = parse_bars(payload)
    if not closes:
        raise MassiveNotFoundError("Massive returned no daily bars")
    query = "&".join(f"{k}={v}" for k, v in params.items() if k != "limit")
    return MassiveCloses(closes=closes, source_url=f"{url}?{query}")
