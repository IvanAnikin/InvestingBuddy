"""A user's simulated trades: buy, sell, undo, read — V3.22 (ADR-124).

Every function takes the owner's key and touches only that owner's rows. A trade is made
at a close that is ON RECORD, with its date and source; without a usable one there is no
trade (CLAUDE.md rule 6). No quantity, amount or order exists.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

import sqlalchemy as sa
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.company import Company
from app.models.discovery import DiscoveryCandidate
from app.models.report import Report
from app.models.simulated_portfolio import SecurityDailyPrice, SimulatedTrade
from app.services.simulated import performance as perf
from app.services.simulated import prices
from app.services.simulated.performance import Listing, Series, Trade

MAX_TRADES_PER_OWNER = 200
#: An undo is for a mistake, not for an outcome: until a newer close is on record, and at
#: most this long (a sold listing is no longer refreshed, so no newer close may ever come).
UNDO_WINDOW = timedelta(hours=24)
APPROVED = "approved_internal"


class TradeError(Exception):
    """A refusal: ``code`` is the closed vocabulary the API answers with."""

    def __init__(self, status: int, code: str) -> None:
        super().__init__(code)
        self.status = status
        self.code = code


@dataclass(frozen=True)
class Subject:
    listing: Listing
    name: str
    company_id: uuid.UUID | None
    sector: str | None = None


def _now() -> datetime:
    return datetime.now(timezone.utc)


async def resolve(db: AsyncSession, *, company_id: uuid.UUID | None, ticker: str | None,
                  exchange: str | None) -> Subject:
    """A company or discovery candidate already on record; never a free-typed symbol, which
    would spend a provider call on anything a user cares to type."""
    if company_id is not None:
        company = await db.get(Company, company_id)
        if company is None:
            raise TradeError(404, "company_not_found")
        return _of(company)
    listing = prices.listing_key(ticker or "", exchange)
    companies = (await db.execute(
        sa.select(Company).where(sa.func.upper(Company.ticker) == listing[0])
        .order_by(Company.created_at))).scalars().all()
    for company in companies:
        if prices.listing_key(company.ticker, company.exchange) == listing:
            return _of(company)
    candidates = (await db.execute(
        sa.select(DiscoveryCandidate.exchange, DiscoveryCandidate.company_name)
        .where(sa.func.upper(DiscoveryCandidate.ticker) == listing[0])
        .order_by(DiscoveryCandidate.created_at.desc()).limit(50))).all()
    for venue, name in candidates:
        if prices.listing_key(listing[0], venue) == listing:
            return Subject(listing, name or listing[0], None)
    raise TradeError(404, "company_not_found")


def _of(company: Company) -> Subject:
    return Subject(prices.listing_key(company.ticker, company.exchange), company.name,
                   company.id, company.sector)


async def search(db: AsyncSession, q: str, limit: int = 10) -> list[Company]:
    term = q.strip().lower()
    if not term:
        return []
    esc = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return list((await db.execute(
        sa.select(Company)
        .where(sa.or_(sa.func.lower(Company.ticker).like(f"{esc}%", escape="\\"),
                      sa.func.lower(Company.name).like(f"%{esc}%", escape="\\")))
        .order_by((sa.func.lower(Company.ticker) != term), Company.name)
        .limit(limit))).scalars().all())


async def open_trade(db: AsyncSession, owner: str, listing: Listing) -> SimulatedTrade | None:
    return (await db.execute(sa.select(SimulatedTrade).where(
        SimulatedTrade.owner_key == owner, SimulatedTrade.ticker == listing[0],
        SimulatedTrade.exchange == listing[1],
        SimulatedTrade.exit_date.is_(None)))).scalar_one_or_none()


async def owned(db: AsyncSession, owner: str, trade_id: uuid.UUID, *,
                lock: bool = False) -> SimulatedTrade:
    stmt = sa.select(SimulatedTrade).where(SimulatedTrade.id == trade_id,
                                           SimulatedTrade.owner_key == owner)
    if lock:
        stmt = stmt.with_for_update()
    row = (await db.execute(stmt)).scalar_one_or_none()
    if row is None:
        raise TradeError(404, "trade_not_found")
    return row


async def trades_of(db: AsyncSession, owner: str) -> list[SimulatedTrade]:
    return list((await db.execute(
        sa.select(SimulatedTrade).where(SimulatedTrade.owner_key == owner)
        .order_by(SimulatedTrade.created_at.desc(), SimulatedTrade.id))).scalars().all())


def _usable(price: prices.LastPrice | None, expected: date, today: date) -> prices.LastPrice:
    if price is None:
        raise TradeError(409, "price_unavailable")
    if not prices.is_usable(price, today):
        raise TradeError(409, "price_stale")
    if price.price_date != expected:
        raise TradeError(409, "price_changed")
    return price


async def buy(db: AsyncSession, owner: str, subject: Subject, *, origin: str,
              origin_report_id: uuid.UUID | None, expected: date, today: date,
              ) -> SimulatedTrade:
    """One open trade per owner and listing; at the last close on record."""
    price = _usable(await prices.last_price(db, subject.listing), expected, today)
    if await open_trade(db, owner, subject.listing) is not None:
        raise TradeError(409, "already_open")
    total = (await db.execute(
        sa.select(sa.func.count()).select_from(SimulatedTrade)
        .where(SimulatedTrade.owner_key == owner))).scalar_one()
    if total >= MAX_TRADES_PER_OWNER:
        raise TradeError(429, "limit_reached")
    if origin_report_id is not None and await db.get(Report, origin_report_id) is None:
        origin_report_id = None
    trade = SimulatedTrade(
        id=uuid.uuid4(), owner_key=owner, company_id=subject.company_id,
        ticker=subject.listing[0], exchange=subject.listing[1], company_name=subject.name,
        currency=price.currency, entry_date=price.price_date, entry_close=price.close,
        entry_source_url=price.source_url, entry_retrieved_at=price.retrieved_at,
        origin=origin, origin_report_id=origin_report_id, created_at=_now())
    db.add(trade)
    try:
        await db.commit()
    except IntegrityError:  # the partial unique index: a concurrent purchase won
        await db.rollback()
        raise TradeError(409, "already_open") from None
    return trade


async def sell(db: AsyncSession, owner: str, trade_id: uuid.UUID, *, expected: date,
               today: date) -> SimulatedTrade:
    trade = await owned(db, owner, trade_id, lock=True)
    if trade.exit_date is not None:
        raise TradeError(409, "already_sold")
    price = _usable(await prices.last_price(db, (trade.ticker, trade.exchange)), expected,
                    today)
    if price.price_date < trade.entry_date:
        raise TradeError(409, "price_stale")
    trade.exit_date, trade.exit_close = price.price_date, price.close
    trade.exit_source_url, trade.exit_retrieved_at = price.source_url, price.retrieved_at
    trade.closed_at = _now()
    await db.commit()
    return trade


def _within_undo(at: datetime | None) -> bool:
    if at is None:
        return False
    stamp = at if at.tzinfo else at.replace(tzinfo=timezone.utc)
    return _now() - stamp <= UNDO_WINDOW


async def _newer_close(db: AsyncSession, trade: SimulatedTrade, day: date) -> bool:
    newest = (await db.execute(sa.select(sa.func.max(SecurityDailyPrice.price_date)).where(
        SecurityDailyPrice.ticker == trade.ticker,
        SecurityDailyPrice.exchange == trade.exchange))).scalar_one_or_none()
    # With prices missing nothing says the close is still the last one: not undoable.
    return newest is None or newest > day


async def undo_purchase(db: AsyncSession, owner: str, trade_id: uuid.UUID) -> None:
    """Only as a correction (``UNDO_WINDOW``): later, a loss could be deleted away."""
    trade = await owned(db, owner, trade_id, lock=True)
    if (trade.exit_date is not None or not _within_undo(trade.created_at)
            or await _newer_close(db, trade, trade.entry_date)):
        raise TradeError(409, "too_late")
    await db.delete(trade)
    await db.commit()


async def undo_sale(db: AsyncSession, owner: str, trade_id: uuid.UUID) -> None:
    trade = await owned(db, owner, trade_id, lock=True)
    if trade.exit_date is None:
        raise TradeError(409, "not_sold")
    if not _within_undo(trade.closed_at) or await _newer_close(db, trade, trade.exit_date):
        raise TradeError(409, "too_late")
    if await open_trade(db, owner, (trade.ticker, trade.exchange)) is not None:
        raise TradeError(409, "already_open")
    trade.exit_date = trade.exit_close = trade.closed_at = None
    trade.exit_source_url = trade.exit_retrieved_at = None
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise TradeError(409, "already_open") from None


# ── reads ────────────────────────────────────────────────────────────────── #


def as_trade(row: SimulatedTrade) -> Trade:
    return Trade(str(row.id), (row.ticker, row.exchange), row.entry_date, row.exit_date)


async def last_closes(db: AsyncSession, listings: set[Listing],
                      series: dict[Listing, Series]) -> dict[Listing, float]:
    """The traded (raw) close of each listing's last stored day."""
    keys = [(t, e, series[(t, e)].last_day) for t, e in listings if (t, e) in series]
    if not keys:
        return {}
    rows = (await db.execute(
        sa.select(SecurityDailyPrice.ticker, SecurityDailyPrice.exchange,
                  SecurityDailyPrice.close)
        .where(sa.tuple_(SecurityDailyPrice.ticker, SecurityDailyPrice.exchange,
                         SecurityDailyPrice.price_date).in_(keys)))).all()
    return {(t, e): float(c) for t, e, c in rows}


def view(row: SimulatedTrade, result: perf.TradeResult, series: Series | None,
         last_close: float | None, open_listings: set[Listing]) -> dict:
    last_day = series.last_day if series else None
    listing = (row.ticker, row.exchange)
    return {
        "id": row.id, "company_id": row.company_id, "ticker": row.ticker,
        "exchange": row.exchange, "name": row.company_name, "currency": row.currency,
        "entry_date": row.entry_date, "entry_close": float(row.entry_close),
        "exit_date": row.exit_date,
        "exit_close": None if row.exit_close is None else float(row.exit_close),
        "origin": row.origin, "created_at": row.created_at, "open": result.open,
        "ret": result.ret, "value": result.value, "as_of": result.as_of,
        "last_close": last_close, "stale": result.stale,
        "can_undo_purchase": bool(result.open and last_day and last_day <= row.entry_date
                                  and _within_undo(row.created_at)),
        "can_undo_sale": bool(row.exit_date and last_day and last_day <= row.exit_date
                              and _within_undo(row.closed_at)
                              and listing not in open_listings),
    }


async def views(db: AsyncSession, rows: list[SimulatedTrade], today: date) -> list[dict]:
    series = await prices.series_for(db, [(r.ticker, r.exchange) for r in rows])
    closes = await last_closes(db, {(r.ticker, r.exchange) for r in rows}, series)
    open_listings = {(r.ticker, r.exchange) for r in rows if r.exit_date is None}
    out = []
    for r in rows:
        listing = (r.ticker, r.exchange)
        out.append(view(r, perf.trade_result(as_trade(r), series.get(listing), today),
                        series.get(listing), closes.get(listing), open_listings))
    return out


async def newest_report(db: AsyncSession, company_id: uuid.UUID | None, role: str,
                        ) -> Report | None:
    """The newest report this role may read: a member only an approved one."""
    if company_id is None:
        return None
    stmt = sa.select(Report).where(Report.company_id == company_id)
    if role == "admin":
        # A finished report before a screening draft, then newest.
        stmt = stmt.where(Report.review_status != "rejected_internal").order_by(
            Report.final_report_version.is_(None), Report.created_at.desc())
    else:
        stmt = stmt.where(Report.review_status == APPROVED).order_by(
            Report.created_at.desc())
    return (await db.execute(stmt.limit(1))).scalars().first()


__all__ = ["MAX_TRADES_PER_OWNER", "UNDO_WINDOW", "Subject", "TradeError",
           "as_trade", "buy", "last_closes", "newest_report", "open_trade", "owned",
           "resolve", "search", "sell", "trades_of", "undo_purchase", "undo_sale", "views"]
