"""Request/response shapes for a user's own simulated portfolio — V3.22 (ADR-124).

Percentages are FRACTIONS (0.12 is +12 %), computed by ``services/simulated/performance``;
the web formats them and computes none. ``null`` is "not known", never zero.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field, model_validator

_TICKER = r"^[A-Za-z0-9.\-]{1,20}$"
_EXCHANGE = r"^[A-Za-z0-9.\- ]{1,20}$"

Origin = Literal["report", "discovery_candidate", "watchlist", "search"]
PriceState = Literal["ok", "price_stale", "price_unavailable"]

DISCLAIMER = (
    "Simulation only. End-of-day prices from an aggregator, adjusted for splits and "
    "dividends, in each stock's own currency; no fees, tax or exchange rates. "
    "Not investment advice."
)


class Target(BaseModel):
    """``company_id``, or ``ticker`` and ``exchange`` of a company on record."""

    company_id: uuid.UUID | None = None
    ticker: str | None = Field(default=None, pattern=_TICKER)
    exchange: str | None = Field(default=None, pattern=_EXCHANGE)

    @model_validator(mode="after")
    def _identity(self) -> Target:
        if self.company_id is None and not (self.ticker and self.exchange):
            raise ValueError("give company_id, or ticker and exchange")
        return self


class QuoteRequest(BaseModel):
    """A company to purchase, or one's own position (``trade_id``) to sell."""

    trade_id: uuid.UUID | None = None
    company_id: uuid.UUID | None = None
    ticker: str | None = Field(default=None, pattern=_TICKER)
    exchange: str | None = Field(default=None, pattern=_EXCHANGE)

    @model_validator(mode="after")
    def _identity(self) -> QuoteRequest:
        if not (self.trade_id or self.company_id or (self.ticker and self.exchange)):
            raise ValueError("give trade_id, company_id, or ticker and exchange")
        return self


class TradeCreate(Target):
    origin: Origin = "search"
    origin_report_id: uuid.UUID | None = None
    #: The close the user confirmed; a newer one on record answers 409 ``price_changed``.
    expected_price_date: date


class SellRequest(BaseModel):
    expected_price_date: date


class Profile(BaseModel):
    role: Literal["admin", "member"]


class CompanyHit(BaseModel):
    company_id: uuid.UUID
    ticker: str
    exchange: str
    name: str


class Quote(BaseModel):
    state: PriceState
    ticker: str
    exchange: str
    name: str
    company_id: uuid.UUID | None
    close: float | None
    currency: str | None
    price_date: date | None
    source: str | None
    retrieved_at: datetime | None
    open_trade_id: uuid.UUID | None


class Held(BaseModel):
    trade_id: uuid.UUID
    company_id: uuid.UUID | None
    ticker: str
    exchange: str
    ret: float | None


class TradeView(BaseModel):
    id: uuid.UUID
    company_id: uuid.UUID | None
    ticker: str
    exchange: str
    name: str
    currency: str | None
    entry_date: date
    entry_close: float
    exit_date: date | None
    exit_close: float | None
    origin: Origin
    created_at: datetime
    open: bool
    ret: float | None
    value: float | None
    as_of: date | None
    last_close: float | None
    stale: bool
    can_undo_purchase: bool
    can_undo_sale: bool


class PortfolioView(BaseModel):
    trades: list[TradeView]
    stake: float
    disclaimer: str = DISCLAIMER


class Extreme(BaseModel):
    trade_id: uuid.UUID
    ret: float


class LinePoint(BaseModel):
    d: date
    r: float
    n: int
    invested: float
    value: float


class Share(BaseModel):
    trade_id: uuid.UUID
    equal: float
    by_value: float


class PerformanceView(BaseModel):
    selected: int
    counted: int
    open_count: int
    sold_count: int
    ret: float | None
    invested: float
    value: float | None
    best: Extreme | None
    worst: Extreme | None
    shares: list[Share]
    points: list[LinePoint]


class PricePoint(BaseModel):
    d: date
    c: float


class ReportLink(BaseModel):
    id: uuid.UUID
    title: str
    created_at: datetime


class HoldingView(BaseModel):
    ticker: str
    exchange: str
    name: str
    sector: str | None
    currency: str | None
    #: Adjusted closes from 90 days before the first purchase.
    points: list[PricePoint]
    last_close: float | None
    last_date: date | None
    source: str | None
    source_url: str | None
    retrieved_at: datetime | None
    #: This person's trades in the listing, newest first.
    trades: list[TradeView]
    report: ReportLink | None
    disclaimer: str = DISCLAIMER
