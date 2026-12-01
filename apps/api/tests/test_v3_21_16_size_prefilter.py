"""V3.21.16 (ADR-127): run ``39501628`` — large names from the web search took the 30
verifications and small ones were never checked."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

import pytest

from app.core.config import settings
from app.services.discovery import directories, identity
from app.services.discovery import pipeline as dp
from app.services.discovery.intent import build_intent
from app.services.discovery.leads import CompanyLead

THESIS = "US small-cap medical device companies with growing revenue"
#: Public floats: Intuitive, Abbott; NeuroPace; a float just above the ceiling.
FLOATS = {"ISRG": 150e9, "ABT": 180e9, "NPCE": 0.3e9, "NEAR": 2.4e9}


def _lead(ticker: str, mode: str = "search", venue: str | None = "NASDAQ") -> CompanyLead:
    return CompanyLead(name=f"{ticker} Inc", ticker=ticker, exchange_raw=venue, country=None,
                       listing_source_url=None, evidence_url=None, why=None,
                       source="external_search", discovery_mode=mode)


@pytest.fixture
def sec(monkeypatch: Any) -> list[str]:
    asked: list[str] = []

    async def find_listing(*, ticker: str, **_kw: Any) -> Any:
        if ticker == "NOTSEC":
            return None, None
        return SimpleNamespace(directory="sec", cik=ticker, tier="T2_regulator_or_gov"), None

    async def sec_public_float(cik: str, **_kw: Any) -> Any:
        asked.append(cik)
        if cik == "BOOM":
            raise TimeoutError
        value = FLOATS.get(cik)
        return (value, "2026-06-30", f"https://data.sec.gov/{cik}") if value else None

    monkeypatch.setattr(directories, "find_listing", find_listing)
    monkeypatch.setattr(directories, "sec_public_float", sec_public_float)
    return asked


async def _filter(leads: list[CompanyLead], intent: Any, cfg: Any = settings) -> Any:
    return await dp._size_prefilter(leads, intent, cfg=cfg, fetcher=None,
                                    gate=asyncio.Semaphore(4))


async def test_only_a_float_that_proves_the_size_fails_removes_a_lead(sec: list[str]) -> None:
    leads = [_lead(t) for t in ("ISRG", "NPCE", "NEAR", "NOFLOAT", "BOOM", "NOTSEC")]
    leads.append(_lead("NOVENUE", venue=None))
    keep, above = await _filter(leads, build_intent(THESIS, max_market_cap_usd=2e9))
    assert [x.ticker for x in keep] == ["NPCE", "NEAR", "NOFLOAT", "BOOM", "NOTSEC", "NOVENUE"]
    (lead, basis), = above
    assert lead.ticker == "ISRG" and "public float $150.00bn at 2026-06-30" in basis


@pytest.mark.parametrize("intent", [
    build_intent("US medical device companies with growing revenue"),
    build_intent("US large-cap medical device companies"),
])
async def test_without_a_hard_ceiling_nothing_is_asked(sec: list[str], intent: Any) -> None:
    assert not dp._size_capped(intent)
    keep, above = await _filter([_lead("ISRG")], intent)
    assert len(keep) == 1 and above == [] and sec == []


async def test_the_flag_turns_it_off(sec: list[str]) -> None:
    off = SimpleNamespace(v3_discovery_size_prefilter_enabled=False)
    keep, above = await _filter([_lead("ISRG")], build_intent(THESIS, max_market_cap_usd=2e9), off)
    assert len(keep) == 1 and above == [] and sec == []


def test_a_foreign_venue_is_verified_last_not_dropped() -> None:
    intent = build_intent(THESIS, max_market_cap_usd=2e9)
    leads = [_lead("SN", venue="LSE"), _lead("NPCE"), _lead("X", venue=None)]
    inside, outside = dp._by_venue_country(leads, intent)
    assert [x.ticker for x in inside] == ["NPCE", "X"] and [x.ticker for x in outside] == ["SN"]
    both, none = dp._by_venue_country(leads, build_intent("Small medical device companies"))
    assert len(both) == 3 and none == []


def test_under_a_ceiling_recalled_names_come_first() -> None:
    web = [_lead(f"W{i}") for i in range(31)]
    recall = [_lead(f"R{i}", "model_recall") for i in range(25)]
    order = dp._verification_order([*web, *recall], 30, size_capped=True)
    assert [x.ticker for x in order[:20]] == [f"R{i}" for i in range(20)]
    assert [x.ticker for x in order[20:30]] == [f"W{i}" for i in range(10)]
    assert len(order) == 56 and len({x.ticker for x in order}) == 56
    plain = dp._verification_order([*web, *recall], 30)
    assert [x.ticker for x in plain[:23]] == [f"W{i}" for i in range(23)]


async def test_the_live_run_reaches_the_small_names(sec: list[str]) -> None:
    """The shape of run 39501628: 31 web leads, most far above the ceiling."""
    for i in range(22):
        FLOATS[f"BIG{i}"] = 50e9
    web = [_lead(f"BIG{i}") for i in range(22)] + [_lead(f"SML{i}") for i in range(9)]
    recall = [_lead(f"R{i}", "model_recall") for i in range(13)] + [
        _lead(t, "model_recall") for t in ("CUTR", "SMLR", "NPCE")]
    intent = build_intent(THESIS, max_market_cap_usd=2e9)
    keep, above = await _filter([*web, *recall], intent)
    order = dp._verification_order(keep, 30, size_capped=dp._size_capped(intent))
    assert len(above) == 22 and {"CUTR", "SMLR", "NPCE"} <= {x.ticker for x in order[:30]}
    assert len(order) <= 30  # nothing is left unchecked


def test_the_reason_is_named() -> None:
    assert identity.REJECT_ABOVE_SIZE == "above_size_ceiling"
