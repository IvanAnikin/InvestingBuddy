"""Chart data for a report's company: end-of-day prices and annual filed financials.

V3.21 investor PDF export. Read-only and descriptive: every number is a figure
as returned by its source (EODHD end-of-day closes, the issuer's own SEC XBRL
10-K facts), with its source, currency and retrieval time. Anything missing is
``null`` with a reason — never estimated.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

BlockState = Literal["ok", "unavailable"]
PriceReason = Literal[
    "no_api_key", "unknown_symbol", "fetch_failed", "no_ticker", "no_prices",
    "rate_limited", "auth_failed",
]
FinancialsReason = Literal[
    "no_cik", "not_a_us_filer", "fetch_failed", "no_annual_facts", "no_ticker"
]

MARKET_DATA_DISCLAIMER = (
    "Market data for charting only; prices are end-of-day from an aggregator, "
    "financials as filed. Not investment advice."
)


MASSIVE_SOURCE = "Massive end-of-day aggregates"
#: What the chart's closes are adjusted for (ADR-132).
PriceAdjustment = Literal["splits_and_dividends", "splits", "none"]


class MarketDataSubject(BaseModel):
    name: str | None = None
    ticker: str | None = None
    exchange: str | None = None
    cik: str | None = None


class PricePointOut(BaseModel):
    d: str = Field(description="Trading date, YYYY-MM-DD")
    c: float = Field(description="End-of-day close as returned by the source")


class PriceBlock(BaseModel):
    state: BlockState
    reason: PriceReason | None = None
    currency: str | None = None
    source: str = "EODHD end-of-day prices"
    source_url: str | None = None
    source_tier: str = "T5_api_aggregator"
    points: list[PricePointOut] = Field(default_factory=list)
    first_date: str | None = None
    last_date: str | None = None
    last_close: float | None = None
    change_pct: float | None = None
    #: True when the series (and change_pct) is split- and dividend-adjusted closes;
    #: last_close is always the traded close of the last day.
    adjusted: bool = False
    #: "splits_and_dividends" (EODHD adjusted close), "splits" (Massive), "none".
    adjustment: PriceAdjustment = "none"


class FinancialRow(BaseModel):
    fiscal_year_end: str
    revenue: float
    net_income: float | None = None
    operating_income: float | None = None
    form: str | None = None
    filed: str | None = None
    source_urls: list[str] = Field(default_factory=list)


class FinancialsBlock(BaseModel):
    state: BlockState
    reason: FinancialsReason | None = None
    currency: str = "USD"
    source: str = "SEC XBRL (issuer 10-K filings)"
    source_tier: str = "T1_primary_filing"
    rows: list[FinancialRow] = Field(default_factory=list)


class DrawdownOut(BaseModel):
    pct: float | None = Field(None, description="Largest peak-to-trough fall, percent (<= 0)")
    peak_date: str | None = None
    peak_close: float | None = None
    trough_date: str | None = None
    trough_close: float | None = None
    recovery_date: str | None = None
    days_peak_to_trough: int | None = None
    days_to_recover: int | None = None
    recovered: bool = False


class DayMoveOut(BaseModel):
    date: str
    pct: float | None = None


class RiskWindowOut(BaseModel):
    """Historical risk measures over one window of the price series (ADR-134)."""

    key: Literal["1y", "3y", "full"]
    label: str
    start_date: str
    end_date: str
    observations: int
    total_return_pct: float | None = None
    cagr_pct: float | None = None
    volatility_pct: float | None = None
    downside_deviation_pct: float | None = None
    max_drawdown: DrawdownOut | None = None
    current_drawdown_pct: float | None = None
    #: Historical Value at Risk / expected shortfall, stated as a positive loss in percent.
    var_95_1d_pct: float | None = None
    var_99_1d_pct: float | None = None
    es_95_1d_pct: float | None = None
    es_99_1d_pct: float | None = None
    var_95_10d_pct: float | None = None
    worst_day: DayMoveOut | None = None
    best_day: DayMoveOut | None = None
    up_days_pct: float | None = None
    calmar: float | None = None


RiskReason = Literal["no_prices", "too_short"]


class RiskBlock(BaseModel):
    """Historical price-risk measures from the chart's closes (ADR-134). Not a forecast."""

    state: BlockState
    reason: RiskReason | None = None
    currency: str | None = None
    #: Same basis as the price block: "splits_and_dividends", "splits" or "none".
    adjustment: PriceAdjustment = "none"
    source: str | None = None
    source_url: str | None = None
    method: str = ""
    windows: list[RiskWindowOut] = Field(default_factory=list)


class ReportMarketDataResponse(BaseModel):
    report_id: uuid.UUID
    subject: MarketDataSubject
    retrieved_at: datetime
    price: PriceBlock
    financials: FinancialsBlock
    risk: RiskBlock | None = None
    disclaimer: str = MARKET_DATA_DISCLAIMER
