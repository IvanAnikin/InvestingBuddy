"""Persisted end-of-day prices for simulated portfolios — V3.22 (ADR-124).

A page view never calls the provider. It is called by a quote a user asked for (at most
once per listing and 6 h) and by the capped daily task. Each call reads the listing's whole
window and replaces it in one transaction, so a restated (split or dividend) adjusted
series is never mixed with an older basis: retained bars before the window are rescaled at
the oldest day both hold, and dropped when there is no such day.

The provider gets a ticker and an exchange, never who asked.
"""

from __future__ import annotations

import asyncio
import logging
import math
import time
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

import sqlalchemy as sa
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.integrations.financial_data_provider import ProviderStatus
from app.integrations.providers.eodhd_price_only_provider import EodhdPriceOnlyProvider
from app.integrations.providers.eodhd_provider import EodhdNotFoundError
from app.models.simulated_portfolio import SecurityDailyPrice, SimulatedTrade
from app.services.exchange_registry import (
    normalize_exchange,
    price_quote_currency_for_exchange,
)
from app.services.jobs.worker import JobContext, JobOutcome
from app.services.scheduling.periodic import (
    DAILY,
    PeriodicTask,
    periodic_job_handler,
    register_periodic_task,
)
from app.services.simulated.performance import MAX_CARRY_DAYS, Listing, Series
from app.services.sources.redaction import strip_url_secrets

logger = logging.getLogger(__name__)

SOURCE = "EODHD end-of-day prices"
FETCH_TIMEOUT_SECONDS = 35.0
#: Always at least this much history; further back when a trade needs it.
MIN_WINDOW_DAYS = 400
CHART_LEAD_DAYS = 90
#: Between two provider calls for one listing, whatever their outcome.
RETRY_AFTER_SECONDS = 6 * 3600
TASK_KEY = "simulated_price_refresh"
JOB_TYPE = "simulated_price_refresh"
RESULT_TYPE = "simulated_price_refresh_result"

#: Listing -> monotonic time of the last attempt (one worker process; a restart merely
#: permits one more call).
_attempted: dict[Listing, float] = {}
_locks: dict[Listing, asyncio.Lock] = {}
#: (day, owner or "") -> provider calls users caused that day, in this process.
_spent: dict[tuple[date, str], int] = {}
#: No one person may use more than this share of the day's user calls.
CALLS_PER_OWNER = 15


def reset_state() -> None:
    """For tests."""
    _attempted.clear()
    _locks.clear()
    _spent.clear()


def listing_key(ticker: str, exchange: str | None) -> Listing:
    return ticker.strip().upper(), normalize_exchange(exchange)


@dataclass(frozen=True)
class LastPrice:
    price_date: date
    close: Decimal
    currency: str | None
    source: str
    source_url: str
    retrieved_at: datetime


def _utc(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


async def last_price(db: AsyncSession, listing: Listing) -> LastPrice | None:
    row = (await db.execute(
        sa.select(SecurityDailyPrice)
        .where(SecurityDailyPrice.ticker == listing[0],
               SecurityDailyPrice.exchange == listing[1])
        .order_by(SecurityDailyPrice.price_date.desc()).limit(1))).scalar_one_or_none()
    if row is None:
        return None
    return LastPrice(row.price_date, row.close, row.currency, row.source, row.source_url,
                     _utc(row.retrieved_at))


async def series_for(db: AsyncSession, listings: Iterable[Listing],
                     ) -> dict[Listing, Series]:
    wanted = sorted(set(listings))
    if not wanted:
        return {}
    rows = (await db.execute(
        sa.select(SecurityDailyPrice.ticker, SecurityDailyPrice.exchange,
                  SecurityDailyPrice.price_date, SecurityDailyPrice.adjusted_close)
        .where(sa.tuple_(SecurityDailyPrice.ticker, SecurityDailyPrice.exchange).in_(wanted))
        .order_by(SecurityDailyPrice.ticker, SecurityDailyPrice.exchange,
                  SecurityDailyPrice.price_date))).all()
    grouped: dict[Listing, tuple[list[date], list[float]]] = {}
    for ticker, exchange, day, adjusted in rows:
        days, values = grouped.setdefault((ticker, exchange), ([], []))
        days.append(day)
        values.append(float(adjusted))
    return {k: Series(d, v) for k, (d, v) in grouped.items()}


def latest_expected_day(today: date) -> date:
    """The weekday before ``today``: the newest close every venue should have by now."""
    day = today - timedelta(days=1)
    while day.weekday() >= 5:
        day -= timedelta(days=1)
    return day


def is_usable(price: LastPrice | None, today: date) -> bool:
    return price is not None and (today - price.price_date).days <= MAX_CARRY_DAYS


async def _window_start(db: AsyncSession, listing: Listing, today: date) -> date:
    first = (await db.execute(
        sa.select(sa.func.min(SimulatedTrade.entry_date))
        .where(SimulatedTrade.ticker == listing[0],
               SimulatedTrade.exchange == listing[1]))).scalar_one_or_none()
    floor = today - timedelta(days=MIN_WINDOW_DAYS)
    return min(floor, first - timedelta(days=CHART_LEAD_DAYS)) if first else floor


def _bars(history: Any, today: date) -> list[tuple[date, float, float]]:
    """(day, close, adjusted) ascending. One basis: a bar without an adjusted close is left
    out, and raw closes stand in only when the answer has no adjusted one at all."""
    raw: dict[date, float] = {}
    adj: dict[date, float] = {}
    for p in history.price_points:
        try:
            day = date.fromisoformat(str(p.date)[:10])
        except ValueError:
            continue
        close, adjusted = p.close, p.adjusted_close
        if day > today or not isinstance(close, (int, float)) \
                or not math.isfinite(close) or close <= 0:
            continue
        raw[day] = float(close)
        if isinstance(adjusted, (int, float)) and math.isfinite(adjusted) and adjusted > 0:
            adj[day] = float(adjusted)
    basis = adj or raw
    return [(d, raw[d], basis[d]) for d in sorted(basis)]


async def store_bars(db: AsyncSession, listing: Listing,
                     bars: list[tuple[date, float, float]], *, currency: str | None,
                     source_url: str, retrieved_at: datetime) -> None:
    """Replace the window the bars span; rescale or drop what is older. Commits."""
    if not bars:
        return
    where = (SecurityDailyPrice.ticker == listing[0],
             SecurityDailyPrice.exchange == listing[1])
    stored = (await db.execute(
        sa.select(SecurityDailyPrice.price_date, SecurityDailyPrice.adjusted_close)
        .where(*where))).all()
    first, last = bars[0][0], bars[-1][0]
    fresh = {d: a for d, _, a in bars}
    if any(d < first for d, _ in stored):
        overlap = min((d for d, _ in stored if d in fresh), default=None)
        if overlap is None:
            await db.execute(sa.delete(SecurityDailyPrice).where(
                *where, SecurityDailyPrice.price_date < first))
        else:
            old = next(float(a) for d, a in stored if d == overlap)
            factor = fresh[overlap] / old
            if abs(factor - 1) > 1e-9:
                await db.execute(
                    sa.update(SecurityDailyPrice)
                    .where(*where, SecurityDailyPrice.price_date < first)
                    .values(adjusted_close=SecurityDailyPrice.adjusted_close * factor)
                    .execution_options(synchronize_session=False))
    # Everything from the window's start is replaced: a day the answer no longer carries
    # would stay on the old adjustment basis.
    await db.execute(sa.delete(SecurityDailyPrice).where(
        *where, SecurityDailyPrice.price_date >= first)
        .execution_options(synchronize_session=False))
    await db.execute(sa.insert(SecurityDailyPrice), [
        {"ticker": listing[0], "exchange": listing[1], "price_date": d,
         "close": Decimal(str(round(c, 6))), "adjusted_close": a, "currency": currency,
         "source": SOURCE, "source_url": source_url, "retrieved_at": retrieved_at}
        for d, c, a in bars if c >= 0.000001])
    await db.commit()
    logger.info("simulated_prices_stored ticker=%s exchange=%s bars=%d last=%s",
                listing[0], listing[1], len(bars), last)


async def _stored_last_day(db: AsyncSession, listing: Listing) -> date | None:
    return (await db.execute(
        sa.select(sa.func.max(SecurityDailyPrice.price_date)).where(
            SecurityDailyPrice.ticker == listing[0],
            SecurityDailyPrice.exchange == listing[1]))).scalar_one_or_none()


async def fetch_and_store(db: AsyncSession, listing: Listing, *, today: date) -> str:
    """One provider call. ``ok`` | ``no_api_key`` | ``unknown_symbol`` | ``no_prices`` |
    ``fetch_failed`` | ``older_than_stored``. Never raises for a provider failure."""
    _attempted[listing] = time.monotonic()
    provider = EodhdPriceOnlyProvider()
    if provider.get_provider_status() != ProviderStatus.ok:
        return "no_api_key"
    start = await _window_start(db, listing, today)
    # No transaction is held open over the network call.
    await db.rollback()
    try:
        history = await asyncio.wait_for(
            provider.get_price_history(listing[0], listing[1] or None,
                                       start_date=start.isoformat(),
                                       end_date=today.isoformat()),
            timeout=FETCH_TIMEOUT_SECONDS)
    except EodhdNotFoundError:
        return "unknown_symbol"
    except Exception as exc:  # noqa: BLE001 - an unreadable price is an absent one
        logger.warning("simulated_price_fetch_failed ticker=%s exchange=%s error_type=%s",
                       listing[0], listing[1], type(exc).__name__)
        return "fetch_failed"
    bars = _bars(history, today)
    if not bars:
        return "no_prices"
    held = await _stored_last_day(db, listing)
    if held is not None and bars[-1][0] < held:
        return "older_than_stored"  # a lagging answer never takes days away
    if held is not None and bars[0][0] > held and (today - bars[0][0]).days < 300:
        # A fragment, not the window asked for: it would leave nothing to rescale the
        # stored history with. Only a provider that really reaches back no further (the
        # free plan's one year) may replace it.
        return "fragment"
    try:
        await store_bars(
            db, listing, bars,
            currency=history.currency or price_quote_currency_for_exchange(listing[1]),
            source_url=strip_url_secrets(str(history.source_url).split("?", 1)[0]) or SOURCE,
            retrieved_at=datetime.now(timezone.utc))
    except IntegrityError:
        await db.rollback()  # a concurrent refresh of the same listing won
    return "ok"


def _may_spend(owner: str, today: date) -> bool:
    """Count one user-caused provider call against the day's and the person's budget."""
    for key in [k for k in _spent if k[0] != today]:
        del _spent[key]
    total, own = _spent.get((today, ""), 0), _spent.get((today, owner), 0)
    if total >= settings.v3_simulated_quote_daily_calls or own >= CALLS_PER_OWNER:
        return False
    _spent[(today, "")], _spent[(today, owner)] = total + 1, own + 1
    return True


async def ensure_fresh(db: AsyncSession, listing: Listing, *, owner: str, today: date,
                       ) -> LastPrice | None:
    """The newest stored close, asking the provider first when a newer one should exist.

    Ends the caller's transaction: no connection is held while waiting for the lock or the
    provider, so a slow provider cannot drain the pool. Load rows AFTER this call."""
    await db.rollback()
    lock = _locks.setdefault(listing, asyncio.Lock())
    async with lock:
        price = await last_price(db, listing)
        if price is not None and price.price_date >= latest_expected_day(today):
            return price
        tried = _attempted.get(listing)
        if tried is not None and time.monotonic() - tried < RETRY_AFTER_SECONDS:
            return price
        if not _may_spend(owner, today):
            return price
        await fetch_and_store(db, listing, today=today)
        return await last_price(db, listing)


# ── the daily task ───────────────────────────────────────────────────────── #


async def due_listings(db: AsyncSession, *, today: date, limit: int) -> list[Listing]:
    """Listings of open trades that lack the latest expected close, longest-waiting first."""
    newest = (sa.select(SecurityDailyPrice.ticker.label("t"),
                        SecurityDailyPrice.exchange.label("e"),
                        sa.func.max(SecurityDailyPrice.price_date).label("day"),
                        sa.func.max(SecurityDailyPrice.retrieved_at).label("got"))
              .group_by(SecurityDailyPrice.ticker, SecurityDailyPrice.exchange).subquery())
    rows = (await db.execute(
        sa.select(SimulatedTrade.ticker, SimulatedTrade.exchange, newest.c.day, newest.c.got)
        .join(newest, sa.and_(newest.c.t == SimulatedTrade.ticker,
                              newest.c.e == SimulatedTrade.exchange), isouter=True)
        .where(SimulatedTrade.exit_date.is_(None)).distinct())).all()
    expected = latest_expected_day(today)
    # A listing that failed in this process goes behind the ones not tried since, so a few
    # dead symbols cannot use up the cap every day.
    waiting = [(_attempted.get((t, e), 0.0), str(got or ""), (t, e))
               for t, e, day, got in rows if day is None or day < expected]
    return [listing for *_, listing in sorted(waiting)[:max(0, limit)]]


async def refresh_due(db: AsyncSession, *, today: date, limit: int) -> dict[str, int]:
    """Bounded by ``limit`` provider calls. One listing's failure never costs the next."""
    outcome: dict[str, int] = {}
    if not settings.v3_simulated_portfolio_enabled:
        return outcome
    for listing in await due_listings(db, today=today, limit=limit):
        try:
            state = await fetch_and_store(db, listing, today=today)
        except Exception as exc:  # noqa: BLE001
            await db.rollback()
            logger.warning("simulated_price_refresh_failed ticker=%s error_type=%s",
                           listing[0], type(exc).__name__)
            state = "failed"
        outcome[state] = outcome.get(state, 0) + 1
        if state == "no_api_key":
            break
    return outcome


def _session_factory() -> Any:
    from app.db.session import async_session_factory

    return async_session_factory


@periodic_job_handler(JOB_TYPE)
async def run_simulated_price_refresh(ctx: JobContext) -> JobOutcome:
    async with _session_factory()() as session:
        outcome = await refresh_due(session, today=datetime.now(timezone.utc).date(),
                                    limit=settings.v3_simulated_price_daily_calls)
    logger.info("simulated_price_refresh_completed %s",
                " ".join(f"{k}={v}" for k, v in sorted(outcome.items())) or "nothing_due")
    return JobOutcome(result_type=RESULT_TYPE, warnings=tuple(
        f"{v} listing(s): {k}" for k, v in sorted(outcome.items()) if k != "ok"))


SIMULATED_PRICE_TASK = register_periodic_task(PeriodicTask(
    key=TASK_KEY, interval=DAILY, job_type=JOB_TYPE,
    flag_attr="v3_simulated_price_refresh_enabled"))


__all__ = ["JOB_TYPE", "LastPrice", "SIMULATED_PRICE_TASK", "SOURCE", "TASK_KEY",
           "due_listings", "ensure_fresh", "fetch_and_store", "is_usable", "last_price",
           "latest_expected_day", "listing_key", "refresh_due", "reset_state", "series_for",
           "store_bars"]
