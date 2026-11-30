"""Shared end-of-day prices — V3.22 (ADR-124).

ONE CHANGE
==========
``security_daily_prices`` — one row per listing (ticker, normalised exchange) and trading
day: traded close, split- and dividend-adjusted close, quote unit, source, source URL
(never a credential) and retrieval time. No reference to any user.

ADDITIVE, REVERSIBLE: downgrade drops the table; the next refresh rebuilds it from the
provider, as far back as the provider's plan reaches.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "065"
down_revision: str | None = "064"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "security_daily_prices",
        sa.Column("ticker", sa.String(20), primary_key=True),
        sa.Column("exchange", sa.String(20), primary_key=True),
        sa.Column("price_date", sa.Date(), primary_key=True),
        sa.Column("close", sa.Numeric(20, 6), nullable=False),
        sa.Column("adjusted_close", sa.Float(), nullable=False),
        sa.Column("currency", sa.String(3), nullable=True),
        sa.Column("source", sa.String(60), nullable=False),
        sa.Column("source_url", sa.Text(), nullable=False),
        sa.Column("retrieved_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("close > 0 AND adjusted_close > 0",
                           name="ck_security_daily_prices_positive"),
    )


def downgrade() -> None:
    op.drop_table("security_daily_prices")
