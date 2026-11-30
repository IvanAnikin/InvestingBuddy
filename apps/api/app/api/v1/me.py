"""A signed-in user's own account — V3.22 (ADR-124). Admins and members alike.

Reached only through the web's ``/api/me/proxy``, which sends ``X-IB-User-Email`` and
``X-IB-User-Role`` after checking the session; the Basic Auth middleware puts them on
``request.state``. Every route is scoped to that one person (SHA-256 of the address, as
for ADR-100 portfolios) and another person's id is a 404. Never a public endpoint.

Development/test has no Basic Auth layer: there (only) the headers are read directly.

A page view (GET) never calls the price provider. ``POST /simulated/quote`` may, once per
listing and 6 hours.
"""

from __future__ import annotations

import time
import uuid
from collections import deque
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.portfolios import owner_key_for
from app.core.admin_identity import user_identity_from_headers
from app.core.config import settings
from app.db.session import get_db
from app.models.company import Company
from app.models.simulated_portfolio import SimulatedTrade
from app.schemas.simulated import (
    CompanyHit,
    Held,
    HoldingView,
    PerformanceView,
    PortfolioView,
    Profile,
    Quote,
    QuoteRequest,
    SellRequest,
    TradeCreate,
    TradeView,
)
from app.services.simulated import performance as perf
from app.services.simulated import prices, trades

_LOCAL_ENVS = frozenset({"development", "test", "local"})
QUOTES_PER_MINUTE = 30
WRITES_PER_HOUR = 60
_quotes: dict[str, deque[float]] = {}
_writes: dict[str, deque[float]] = {}


@dataclass(frozen=True)
class CurrentUser:
    owner: str
    role: str


def require_user(request: Request) -> CurrentUser:
    email = getattr(request.state, "user_email", None)
    role = getattr(request.state, "user_role", None)
    if email is None and settings.app_env in _LOCAL_ENVS:
        identity = user_identity_from_headers(request.headers, authenticated=True)
        email, role = identity.email, identity.role
    if not email or not role:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "a signed-in user is required")
    return CurrentUser(owner=owner_key_for(email), role=role)


def require_simulation(user: CurrentUser = Depends(require_user)) -> CurrentUser:
    if not settings.v3_simulated_portfolio_enabled:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not found")
    return user


router = APIRouter(prefix="/me", tags=["me"])


def _today() -> date:
    return datetime.now(timezone.utc).date()


def _refuse(exc: trades.TradeError) -> HTTPException:
    return HTTPException(exc.status, exc.code)


def _throttle(kind: dict[str, deque[float]], owner: str, limit: int, window: float) -> None:
    now = time.monotonic()
    seen = kind.setdefault(owner, deque())
    while seen and now - seen[0] > window:
        seen.popleft()
    if len(seen) >= limit:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "limit_reached")
    seen.append(now)


def require_writer(user: CurrentUser = Depends(require_simulation)) -> CurrentUser:
    """Every purchase, sale and undo counts, also one that is undone again."""
    _throttle(_writes, user.owner, WRITES_PER_HOUR, 3600)
    return user


@router.get("/profile", response_model=Profile)
async def profile(user: CurrentUser = Depends(require_user)) -> dict[str, str]:
    """The role only. Name and address are rendered from the session, never stored."""
    return {"role": user.role}


@router.get("/companies", response_model=list[CompanyHit])
async def companies(q: str = Query(min_length=1, max_length=80),
                    _: CurrentUser = Depends(require_simulation),
                    db: AsyncSession = Depends(get_db)) -> list[dict[str, Any]]:
    return [{"company_id": c.id, "ticker": c.ticker, "exchange": c.exchange, "name": c.name}
            for c in await trades.search(db, q)]


@router.post("/simulated/quote", response_model=Quote)
async def quote(body: QuoteRequest, user: CurrentUser = Depends(require_simulation),
                db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    """The last close a purchase or sale would use. Writes no user data."""
    _throttle(_quotes, user.owner, QUOTES_PER_MINUTE, 60)
    today = _today()
    try:
        if body.trade_id is not None:
            # A held listing stays sellable whatever became of its company row.
            own = await trades.owned(db, user.owner, body.trade_id)
            subject = trades.Subject((own.ticker, own.exchange), own.company_name,
                                     own.company_id)
        else:
            subject = await trades.resolve(db, company_id=body.company_id,
                                           ticker=body.ticker, exchange=body.exchange)
    except trades.TradeError as exc:
        raise _refuse(exc) from None
    price = await prices.ensure_fresh(db, subject.listing, owner=user.owner, today=today)
    held = await trades.open_trade(db, user.owner, subject.listing)
    state = ("price_unavailable" if price is None else
             "ok" if prices.is_usable(price, today) else "price_stale")
    return {"state": state, "ticker": subject.listing[0], "exchange": subject.listing[1],
            "name": subject.name, "company_id": subject.company_id,
            "close": float(price.close) if price else None,
            "currency": price.currency if price else None,
            "price_date": price.price_date if price else None,
            "source": price.source if price else None,
            "retrieved_at": price.retrieved_at if price else None,
            "open_trade_id": held.id if held else None}


async def _view(db: AsyncSession, user: CurrentUser, trade_id: uuid.UUID) -> dict[str, Any]:
    rows = await trades.trades_of(db, user.owner)
    return next(v for v in await trades.views(db, rows, _today()) if v["id"] == trade_id)


@router.post("/simulated/trades", response_model=TradeView,
             status_code=status.HTTP_201_CREATED)
async def buy(body: TradeCreate, user: CurrentUser = Depends(require_writer),
              db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    try:
        subject = await trades.resolve(db, company_id=body.company_id, ticker=body.ticker,
                                       exchange=body.exchange)
        # Not only in the quote, which a client could skip: a known newer close decides.
        await prices.ensure_fresh(db, subject.listing, owner=user.owner, today=_today())
        trade = await trades.buy(db, user.owner, subject, origin=body.origin,
                                 origin_report_id=body.origin_report_id,
                                 expected=body.expected_price_date, today=_today())
    except trades.TradeError as exc:
        raise _refuse(exc) from None
    return await _view(db, user, trade.id)


@router.post("/simulated/trades/{trade_id}/sell", response_model=TradeView)
async def sell(trade_id: uuid.UUID, body: SellRequest,
               user: CurrentUser = Depends(require_writer),
               db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    try:
        own = await trades.owned(db, user.owner, trade_id)
        listing = (own.ticker, own.exchange)
        await prices.ensure_fresh(db, listing, owner=user.owner, today=_today())
        await trades.sell(db, user.owner, trade_id, expected=body.expected_price_date,
                          today=_today())
    except trades.TradeError as exc:
        raise _refuse(exc) from None
    return await _view(db, user, trade_id)


@router.delete("/simulated/trades/{trade_id}", status_code=status.HTTP_204_NO_CONTENT)
async def undo_purchase(trade_id: uuid.UUID, user: CurrentUser = Depends(require_writer),
                        db: AsyncSession = Depends(get_db)) -> Response:
    try:
        await trades.undo_purchase(db, user.owner, trade_id)
    except trades.TradeError as exc:
        raise _refuse(exc) from None
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/simulated/trades/{trade_id}/sale", status_code=status.HTTP_204_NO_CONTENT)
async def undo_sale(trade_id: uuid.UUID, user: CurrentUser = Depends(require_writer),
                    db: AsyncSession = Depends(get_db)) -> Response:
    try:
        await trades.undo_sale(db, user.owner, trade_id)
    except trades.TradeError as exc:
        raise _refuse(exc) from None
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/simulated/held", response_model=list[Held])
async def held(user: CurrentUser = Depends(require_simulation),
               db: AsyncSession = Depends(get_db)) -> list[dict[str, Any]]:
    """The open trades only, for the buttons on research pages."""
    rows = [r for r in await trades.trades_of(db, user.owner) if r.exit_date is None]
    return [{"trade_id": v["id"], "company_id": v["company_id"], "ticker": v["ticker"],
             "exchange": v["exchange"], "ret": v["ret"]}
            for v in await trades.views(db, rows, _today())]


@router.get("/simulated/portfolio", response_model=PortfolioView)
async def portfolio(user: CurrentUser = Depends(require_simulation),
                    db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    rows = await trades.trades_of(db, user.owner)
    return {"trades": await trades.views(db, rows, _today()), "stake": perf.STAKE}


@router.get("/simulated/performance", response_model=PerformanceView)
async def performance(
    trade_ids: list[uuid.UUID] | None = Query(default=None, max_length=200),
    user: CurrentUser = Depends(require_simulation), db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """The selection's headline, shares and line; every trade when none is named."""
    rows: list[SimulatedTrade] = await trades.trades_of(db, user.owner)
    if trade_ids is not None:
        wanted = set(trade_ids)
        rows = [r for r in rows if r.id in wanted]
        if len(rows) != len(wanted):
            raise HTTPException(status.HTTP_404_NOT_FOUND, "trade_not_found")
    series = await prices.series_for(db, [(r.ticker, r.exchange) for r in rows])
    p = perf.performance([trades.as_trade(r) for r in rows], series, _today())
    return {
        "selected": p.selected, "counted": p.counted, "open_count": p.open_count,
        "sold_count": p.sold_count, "ret": p.ret, "invested": p.invested, "value": p.value,
        "best": {"trade_id": p.best.id, "ret": p.best.ret} if p.best else None,
        "worst": {"trade_id": p.worst.id, "ret": p.worst.ret} if p.worst else None,
        "shares": [{"trade_id": k, **v} for k, v in perf.shares(p.results).items()],
        "points": p.points,
    }


@router.get("/simulated/trades/{trade_id}", response_model=HoldingView)
async def holding(trade_id: uuid.UUID, user: CurrentUser = Depends(require_simulation),
                  db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    """One listing in this person's portfolio: its price line and all their trades in it."""
    try:
        trade = await trades.owned(db, user.owner, trade_id)
    except trades.TradeError as exc:
        raise _refuse(exc) from None
    listing = (trade.ticker, trade.exchange)
    rows = [r for r in await trades.trades_of(db, user.owner)
            if (r.ticker, r.exchange) == listing]
    series = (await prices.series_for(db, [listing])).get(listing)
    start = min(r.entry_date for r in rows) - timedelta(days=prices.CHART_LEAD_DAYS)
    last = await prices.last_price(db, listing)
    company = await db.get(Company, trade.company_id) if trade.company_id else None
    report = await trades.newest_report(db, trade.company_id, user.role)
    return {
        "ticker": trade.ticker, "exchange": trade.exchange, "name": trade.company_name,
        "sector": company.sector if company else None, "currency": trade.currency,
        "points": [{"d": d, "c": c} for d, c in zip(series.days, series.adjusted, strict=True)
                   if d >= start] if series else [],
        "last_close": float(last.close) if last else None,
        "last_date": last.price_date if last else None,
        "source": last.source if last else None,
        "source_url": last.source_url if last else None,
        "retrieved_at": last.retrieved_at if last else None,
        "trades": await trades.views(db, rows, _today()),
        "report": ({"id": report.id, "title": report.title, "created_at": report.created_at}
                   if report else None),
    }


__all__ = ["CurrentUser", "require_user", "router"]
