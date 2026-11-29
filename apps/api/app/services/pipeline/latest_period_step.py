"""ADR-123 — the newest quarter and the trailing twelve months for one SEC filer.

One ``companyfacts`` read shared with the statements tool's cache.
``V3_LATEST_PERIOD_ENABLED``. Never raises; ``None`` when off, for a non-filer or when the
filings' periods do not line up.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from typing import Any

from app.services.valuation.trailing import facts_url, latest_period_block

logger = logging.getLogger(__name__)


async def latest_period_section(company: Any, *, cfg: Any) -> dict[str, Any] | None:
    if not getattr(cfg, "v3_latest_period_enabled", False):
        return None
    ticker = getattr(company, "ticker", None)
    if not ticker:
        return None
    try:
        from app.integrations.providers.sec_edgar_fundamentals import (
            SecEdgarFundamentalsProvider,
        )
        from app.services.agent_tools.peers import _facts_for

        facts, _reason = await _facts_for(
            ticker, getattr(company, "exchange", None), SecEdgarFundamentalsProvider())
        if not facts:
            return None
        return await asyncio.to_thread(
            latest_period_block, facts, source_url=facts_url(facts),
            today=datetime.now(timezone.utc).date())
    except Exception:  # noqa: BLE001 - an additive block never costs the report
        logger.warning("latest period block failed")
        return None


def trailing_of(block: dict[str, Any] | None, key: str) -> dict[str, Any] | None:
    return next((r for r in (block or {}).get("trailing") or [] if r.get("key") == key), None)


__all__ = ["latest_period_section", "trailing_of"]
