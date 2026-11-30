"""Private simulated trades — V3.22 (ADR-124).

ONE CHANGE
==========
``simulated_trades`` — one simulated purchase of one listing by one person (``owner_key``
= SHA-256 of the e-mail), with at most one sale. Private user data: no public table
references it. No quantity, amount or order. A partial unique index keeps one OPEN trade
per person and listing.

ADDITIVE. Downgrade drops the table, and with it what users entered.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "066"
down_revision: str | None = "065"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "simulated_trades",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("owner_key", sa.String(64), nullable=False),
        sa.Column("company_id", sa.Uuid(as_uuid=True),
                  sa.ForeignKey("companies.id", ondelete="SET NULL",
                                name="fk_simulated_trades_company_id"), nullable=True),
        sa.Column("ticker", sa.String(20), nullable=False),
        sa.Column("exchange", sa.String(20), nullable=False),
        sa.Column("company_name", sa.String(200), nullable=False),
        sa.Column("currency", sa.String(3), nullable=True),
        sa.Column("entry_date", sa.Date(), nullable=False),
        sa.Column("entry_close", sa.Numeric(20, 6), nullable=False),
        sa.Column("entry_source_url", sa.Text(), nullable=False),
        sa.Column("entry_retrieved_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("exit_date", sa.Date(), nullable=True),
        sa.Column("exit_close", sa.Numeric(20, 6), nullable=True),
        sa.Column("exit_source_url", sa.Text(), nullable=True),
        sa.Column("exit_retrieved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("origin", sa.String(24), nullable=False),
        sa.Column("origin_report_id", sa.Uuid(as_uuid=True),
                  sa.ForeignKey("reports.id", ondelete="SET NULL",
                                name="fk_simulated_trades_origin_report_id"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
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
    op.create_index("ux_simulated_trades_open", "simulated_trades",
                    ["owner_key", "ticker", "exchange"], unique=True,
                    postgresql_where=sa.text("exit_date IS NULL"))
    op.create_index("ix_simulated_trades_owner_key", "simulated_trades", ["owner_key"])
    op.create_index("ix_simulated_trades_listing", "simulated_trades", ["ticker", "exchange"])


def downgrade() -> None:
    op.drop_index("ix_simulated_trades_listing", table_name="simulated_trades")
    op.drop_index("ix_simulated_trades_owner_key", table_name="simulated_trades")
    op.drop_index("ux_simulated_trades_open", table_name="simulated_trades")
    op.drop_table("simulated_trades")
