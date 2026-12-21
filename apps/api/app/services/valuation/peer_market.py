"""V3.23 (ADR-133) — read one US filer's inputs for the relative-valuation table.

``companyfacts`` (SEC), the cover-page share count × the latest close
(``discovery.directories.sec_shares_x_price``) and the newest balance sheet
(``enterprise_value_step``). The close comes from Massive when ``MASSIVE_API_KEY`` is set
(5 requests a minute on the free plan, so reads are spaced), else from EODHD. Closes are
cached in-process for the day, and fresh reads are capped per day
(``V3_RELATIVE_VALUATION_PEER_PRICE_DAILY_CALLS``). Never raises: an unreadable input is
an absent figure.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import Mapping
from datetime import date, datetime, timedelta, timezone
from typing import Any

from app.core.outbound_identity import USER_AGENT_HEADER, research_user_agent

logger = logging.getLogger(__name__)

_SEC_FACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"
MAX_FACTS_BYTES = 60_000_000
MASSIVE_SPACING_SECONDS = 12.5
DEFAULT_DAILY_PRICE_CALLS = 60

#: (ticker, day) → (close, date, url, tier) or None.
_CLOSES: dict[tuple[str, str], tuple[float, str, str, str] | None] = {}
_SPENT: dict[str, int] = {}
_LAST_MASSIVE = [0.0]
_LOCK = asyncio.Lock()


def reset_state() -> None:
    _CLOSES.clear()
    _SPENT.clear()
    _LAST_MASSIVE[0] = 0.0


def _daily_cap(cfg: Any) -> int:
    value = getattr(cfg, "v3_relative_valuation_peer_price_daily_calls", None)
    try:
        return int(value) if value is not None else DEFAULT_DAILY_PRICE_CALLS
    except (TypeError, ValueError):
        return DEFAULT_DAILY_PRICE_CALLS


async def _massive_close(ticker: str, today: date) -> tuple[float, str, str, str] | None:
    from app.integrations.providers import massive_price_provider as massive

    if not massive.api_key():
        return None
    wait = MASSIVE_SPACING_SECONDS - (time.monotonic() - _LAST_MASSIVE[0])
    if wait > 0:
        await asyncio.sleep(wait)
    _LAST_MASSIVE[0] = time.monotonic()
    try:
        closes = await massive.daily_closes(ticker, today - timedelta(days=12), today)
    except Exception as exc:  # noqa: BLE001 - an unreadable close is an absent figure
        logger.info("peer close massive ticker=%s unavailable=%s", ticker, type(exc).__name__)
        return None
    points = list(getattr(closes, "closes", None) or [])
    if not points:
        return None
    day, close = points[-1]
    url = str(getattr(closes, "source_url", None) or "https://massive.com")
    return float(close), str(day), url, "T3_market_data"


def price_loader(cfg: Any) -> Any:
    """``(ticker, today=) → (close, date, url, tier) | None`` with the cache and the cap."""

    async def load(ticker: str, *, today: date | None = None) -> tuple[float, str, str, str] | None:
        from app.services.discovery.directories import eodhd_last_close

        day = today or datetime.now(timezone.utc).date()
        key = (ticker.upper(), day.isoformat())
        if key in _CLOSES:
            return _CLOSES[key]
        async with _LOCK:
            if key in _CLOSES:
                return _CLOSES[key]
            if _SPENT.get(day.isoformat(), 0) >= _daily_cap(cfg):
                return None
            _SPENT[day.isoformat()] = _SPENT.get(day.isoformat(), 0) + 1
            close = await _massive_close(ticker, day)
            if close is None:
                close = await eodhd_last_close(ticker, today=day)
            _CLOSES[key] = close
            return close

    return load


async def company_facts(cik: str) -> dict[str, Any] | None:
    """``companyfacts`` for one registrant, sharing the peers tool's hour cache."""
    import httpx

    from app.services.agent_tools.peers import _FACTS_CACHE, FACTS_CACHE_MAX, FACTS_CACHE_TTL

    key = str(int(cik))
    cached = _FACTS_CACHE.get(key) or _FACTS_CACHE.get(str(cik))
    now = datetime.now(timezone.utc)
    if cached is not None and now - cached[0] < FACTS_CACHE_TTL:
        return cached[1]
    try:
        async with httpx.AsyncClient(
            headers={USER_AGENT_HEADER: research_user_agent()}, timeout=30.0
        ) as client:
            async with client.stream("GET", _SEC_FACTS_URL.format(cik=key.zfill(10))) as resp:
                if resp.status_code != 200:
                    return None
                body = bytearray()
                async for chunk in resp.aiter_bytes():
                    body.extend(chunk)
                    if len(body) > MAX_FACTS_BYTES:
                        return None
        facts = json.loads(bytes(body))
    except Exception as exc:  # noqa: BLE001
        logger.info("companyfacts cik=%s unavailable=%s", key, type(exc).__name__)
        return None
    if len(_FACTS_CACHE) >= FACTS_CACHE_MAX:
        _FACTS_CACHE.pop(next(iter(_FACTS_CACHE)))
    _FACTS_CACHE[key] = (now, facts)
    return facts


_DEBT_CONCEPT_PREFIXES = ("LongTermDebt", "ConvertibleNotes", "ConvertibleDebt", "DebtCurrent",
                          "ShortTermBorrowings", "DebtAndCapitalLease", "DebtLongterm",
                          "LinesOfCreditCurrent", "LineOfCredit", "NotesPayable",
                          "SeniorNotes", "SecuredDebt", "UnsecuredDebt")


def debt_tagged(facts: Mapping[str, Any], since: date) -> bool:
    """True when any debt concept carries a non-zero balance ended on or after ``since``."""
    us_gaap = ((facts or {}).get("facts") or {}).get("us-gaap") or {}
    for concept, body in us_gaap.items():
        if not concept.startswith(_DEBT_CONCEPT_PREFIXES):
            continue
        for row in ((body or {}).get("units") or {}).get("USD") or []:
            try:
                if (date.fromisoformat(str(row.get("end"))[:10]) >= since
                        and float(row.get("val") or 0) != 0 and not row.get("start")):
                    return True
            except ValueError:
                continue
    return False


def newest_cash(facts: Mapping[str, Any]) -> dict[str, Any] | None:
    """The newest 10-Q/10-K cash balance, for a filer whose debt yields no total."""
    us_gaap = ((facts or {}).get("facts") or {}).get("us-gaap") or {}
    rows = []
    for concept in ("CashAndCashEquivalentsAtCarryingValue",
                    "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents"):
        rows = [r for r in ((us_gaap.get(concept) or {}).get("units") or {}).get("USD") or []
                if str(r.get("form") or "").split("/")[0] in ("10-Q", "10-K")
                and not r.get("start") and r.get("val") is not None]
        if rows:
            break
    if not rows:
        return None
    newest = max(rows, key=lambda r: (str(r.get("end") or ""), str(r.get("filed") or "")))
    return {"cash": float(newest["val"]), "total_debt": None,
            "period_end": str(newest["end"]), "filed": newest.get("filed")}


async def company_inputs(
    cik: str, ticker: str, *, cfg: Any, today: date | None = None,
) -> dict[str, Any]:
    """``{"facts", "market_cap", "balance", "debt_tagged", "sources", "reason"}``."""
    from app.services.discovery.directories import sec_shares_x_price
    from app.services.pipeline.enterprise_value_step import quarterly_balance_from_facts

    day = today or datetime.now(timezone.utc).date()
    out: dict[str, Any] = {"facts": None, "market_cap": None, "balance": None,
                           "debt_tagged": True, "sources": [], "reason": None}
    facts = await company_facts(cik)
    if facts is None:
        out["reason"] = "SEC companyfacts could not be read"
        return out
    out["facts"] = facts
    out["sources"].append(_SEC_FACTS_URL.format(cik=str(int(cik)).zfill(10)))
    figure, basis = await sec_shares_x_price(cik, ticker, cfg=cfg,
                                             price_loader=price_loader(cfg), today=day)
    if figure is not None:
        comp = figure.components()
        out["market_cap"] = {"amount": figure.amount, "price": comp["price"],
                             "price_date": comp["price_date"], "shares": comp["shares"],
                             "shares_as_of": comp["shares_as_of"],
                             "price_source_url": comp["price_source_url"]}
        out["sources"].append(comp["shares_source_url"])
        if comp.get("price_source_url"):
            out["sources"].append(comp["price_source_url"])
    else:
        out["reason"] = basis
    balance = None
    try:
        balance = quarterly_balance_from_facts(facts)
    except Exception:  # noqa: BLE001
        balance = None
    if balance is None:
        try:
            from app.integrations.sec_fundamentals_normalizer import normalize_company_facts
            from app.services.pipeline.enterprise_value_step import balance_from_normalized

            n = await asyncio.to_thread(normalize_company_facts, facts, ticker)
            annual = balance_from_normalized(n)
            if annual is not None:
                balance = {**annual, "period_end": getattr(n, "reporting_period_end", None)}
        except Exception:  # noqa: BLE001
            balance = None
    if balance is not None:
        out["balance"] = {"total_debt": float(balance["total_debt"]),
                          "cash": float(balance["cash"]),
                          "period_end": balance.get("period_end")}
    else:
        cash = newest_cash(facts)
        if cash is not None:
            out["balance"] = cash
            since = date.fromisoformat(cash["period_end"][:10]) - timedelta(days=400)
            out["debt_tagged"] = debt_tagged(facts, since)
    return out


__all__ = ["company_facts", "company_inputs", "debt_tagged", "newest_cash", "price_loader",
           "reset_state"]
