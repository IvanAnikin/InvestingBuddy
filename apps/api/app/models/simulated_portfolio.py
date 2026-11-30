"""Simulated portfolio — V3.22 (ADR-124, migrations 065 and 066).

TWO TABLES, TWO CLASSES OF DATA
===============================
``security_daily_prices`` is shared market data: end-of-day closes per listing, with
source and retrieval time. It references no user.

``simulated_trades`` is PRIVATE USER DATA (CLAUDE.md rule 10): one simulated purchase of
one listing, with at most one sale. ``owner_key`` is the SHA-256 of the signed-in e-mail
(as in ``user_portfolios``). Nothing public references it, and no research code reads it.
There is no quantity, amount or order: every purchase carries the same stake.

The percentage is NOT stored. It is recomputed from one adjusted series at read time,
because adjusted closes are restated after each split and dividend; the stored
``entry_close`` / ``exit_close`` are the traded closes shown as the record of the fill.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime, timezone
from decimal import Decimal

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

ORIGINS: tuple[str, ...] = ("report", "discovery_candidate", "watchlist", "search")


def _now() -> datetime:
    return datetime.now(timezone.utc)


class SecurityDailyPrice(Base):
    __tablename__ = "security_daily_prices"

    ticker: Mapped[str] = mapped_column(sa.String(20), primary_key=True)
    #: Normalised venue (``normalize_exchange``): NASDAQ and NYSE are both ``US``.
    exchange: Mapped[str] = mapped_column(sa.String(20), primary_key=True)
    price_date: Mapped[date] = mapped_column(sa.Date, primary_key=True)
    close: Mapped[Decimal] = mapped_column(sa.Numeric(20, 6), nullable=False)
    #: Split- and dividend-adjusted; restated in place by each refresh.
    adjusted_close: Mapped[float] = mapped_column(sa.Float, nullable=False)
    #: The quote unit (``GBX`` on the LSE). NULL when the venue's unit is not known.
    currency: Mapped[str | None] = mapped_column(sa.String(3), nullable=True)
    source: Mapped[str] = mapped_column(sa.String(60), nullable=False)
    source_url: Mapped[str] = mapped_column(sa.Text, nullable=False)
    retrieved_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), nullable=False)

    __table_args__ = (
        sa.CheckConstraint("close > 0 AND adjusted_close > 0",
                           name="ck_security_daily_prices_positive"),
    )


class SimulatedTrade(Base):
    __tablename__ = "simulated_trades"

    id: Mapped[uuid.UUID] = mapped_column(sa.Uuid(as_uuid=True), primary_key=True,
                                          default=uuid.uuid4)
    owner_key: Mapped[str] = mapped_column(sa.String(64), nullable=False)
    company_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey("companies.id", ondelete="SET NULL",
                      name="fk_simulated_trades_company_id"),
        nullable=True)
    ticker: Mapped[str] = mapped_column(sa.String(20), nullable=False)
    exchange: Mapped[str] = mapped_column(sa.String(20), nullable=False)
    company_name: Mapped[str] = mapped_column(sa.String(200), nullable=False)
    currency: Mapped[str | None] = mapped_column(sa.String(3), nullable=True)
    entry_date: Mapped[date] = mapped_column(sa.Date, nullable=False)
    entry_close: Mapped[Decimal] = mapped_column(sa.Numeric(20, 6), nullable=False)
    entry_source_url: Mapped[str] = mapped_column(sa.Text, nullable=False)
    entry_retrieved_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True),
                                                         nullable=False)
    exit_date: Mapped[date | None] = mapped_column(sa.Date, nullable=True)
    exit_close: Mapped[Decimal | None] = mapped_column(sa.Numeric(20, 6), nullable=True)
    exit_source_url: Mapped[str | None] = mapped_column(sa.Text, nullable=True)
    exit_retrieved_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True),
                                                               nullable=True)
    origin: Mapped[str] = mapped_column(sa.String(24), nullable=False)
    origin_report_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey("reports.id", ondelete="SET NULL",
                      name="fk_simulated_trades_origin_report_id"),
        nullable=True)
    created_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), default=_now,
                                                 nullable=False)
    closed_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True),
                                                       nullable=True)

    __table_args__ = (
        # One OPEN trade per person and listing. A double click cannot create two.
        sa.Index("ux_simulated_trades_open", "owner_key", "ticker", "exchange", unique=True,
                 postgresql_where=sa.text("exit_date IS NULL"),
                 sqlite_where=sa.text("exit_date IS NULL")),
        sa.Index("ix_simulated_trades_owner_key", "owner_key"),
        sa.Index("ix_simulated_trades_listing", "ticker", "exchange"),
        sa.CheckConstraint(
            "(exit_date IS NULL) = (exit_close IS NULL) "
            "AND (exit_date IS NULL) = (closed_at IS NULL)",
            name="ck_simulated_trades_exit_complete"),
        sa.CheckConstraint("exit_date IS NULL OR exit_date >= entry_date",
                           name="ck_simulated_trades_exit_after_entry"),
        sa.CheckConstraint("entry_close > 0 AND (exit_close IS NULL OR exit_close > 0)",
                           name="ck_simulated_trades_positive"),
        sa.CheckConstraint(
            "origin IN ('report', 'discovery_candidate', 'watchlist', 'search')",
            name="ck_simulated_trades_origin"),
    )


__all__ = ["ORIGINS", "SecurityDailyPrice", "SimulatedTrade"]
