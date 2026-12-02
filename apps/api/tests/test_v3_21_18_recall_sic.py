"""V3.21.18 (ADR-129): run ``dd2ab76c`` — Electromed and Milestone Scientific met size and
growth, and their own 10-K business sections do not say "medical device". The SEC files
them under SIC 3845 and 3842."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from app.core.config import settings
from app.services.discovery import admission as adm
from app.services.discovery import constraints as cons
from app.services.discovery import pipeline as dp
from app.services.discovery import sec_business as sb
from app.services.discovery.identity import IDENTITY_VERIFIED, IdentityOutcome
from app.services.discovery.intent import build_intent
from app.services.discovery.leads import CompanyLead
from app.services.discovery.screening import segment_term_patterns

TERMS = segment_term_patterns(("medical device",))


@pytest.mark.parametrize(("code", "term"), [
    ("3845", "medical device"), ("3842", "medical device"), ("3841", "medical device"),
    ("3851", "medical device"),
    # Henry Schein (wholesale), Elevance (health plans), Veeva, IQVIA, Pfizer, Thermo, Bruker
    ("5047", None), ("6324", None), ("7372", None), ("8731", None), ("2834", None),
    ("3829", None), ("3826", None),
])
def test_only_the_segments_own_codes_match(code: str, term: str | None) -> None:
    assert sb.sic_match(("medical device",), (code, "desc")) == term


def test_a_segment_without_a_code_table_gets_no_sic_evidence() -> None:
    assert sb.sic_match(("cybersecurity software",), ("7372", "Prepackaged Software")) is None
    assert sb.sic_match(("medical device",), None) is None


def test_the_code_is_remembered_from_the_submissions_record() -> None:
    sb._remember_sic("855683", {"sic": "3842", "sicDescription": "Surgical Appliances"})
    sb._remember_sic("1", {"sic": None})
    assert sb.sic_of("0000855683") == ("3842", "Surgical Appliances")
    assert sb.sic_of("1") is None and sb.sic_of("x") is None


def test_the_code_is_labelled_and_never_admits() -> None:
    d = adm.decide_recall(has_provenance=False, identity_verified=True, regulator_sic=True)
    assert d.state == adm.STATE_LABELLED and not d.admitted
    assert d.rules["A1"]["waived_by"] == d.rules["A3"]["waived_by"] == "regulator_sic"
    assert adm.decide_recall(has_provenance=False, identity_verified=False,
                             regulator_sic=True).state == adm.STATE_REJECTED


def _outcome(cik: str) -> IdentityOutcome:
    lead = CompanyLead(name="Electromed, Inc.", ticker="ELMD", exchange_raw="NYSE American",
                       country="US", listing_source_url=None, evidence_url=None, why=None,
                       source="external_search", discovery_mode="model_recall")
    return IdentityOutcome(lead=lead, status=IDENTITY_VERIFIED, ticker="ELMD", exchange="US",
                           name="Electromed, Inc.", directory_listing={"cik": cik})


@pytest.fixture
def sec(monkeypatch: Any) -> None:
    url = "https://www.sec.gov/Archives/edgar/data/1488917/000143774926028914/elmd.htm"

    async def section(cik: str, **_kw: Any) -> Any:
        sb._remember_sic(cik, {"sic": {"1488917": "3845", "2": "7372"}[cik],
                               "sicDescription": "Electromedical Apparatus"})
        return sb.BusinessSection(cik, "10-K", "2026-08-20", url,
                                  "Overview We provide airway clearance therapy.",
                                  "item_heading"), 2

    monkeypatch.setattr(sb, "sec_business_section", section)
    monkeypatch.setattr("app.services.discovery.screening._terms", lambda _i: TERMS)


async def _attach(o: IdentityOutcome, cfg: Any = settings) -> None:
    await dp._attach_recall_filings(
        [o], intent=build_intent("US small-cap medical device companies",
                                 max_market_cap_usd=2e9),
        cfg=cfg, fetcher=None, gate=asyncio.Semaphore(1))


@pytest.mark.usefixtures("sec")
async def test_the_code_classifies_a_recalled_lead_for_the_industry_check() -> None:
    o = _outcome("1488917")
    await _attach(o)
    assert o.lead.web["sec_sic"]["code"] == "3845" and "mentions" not in o.lead.web
    match = dp._sic_classification(o.lead)
    result = cons.verify_industry(
        build_intent("US small-cap medical device companies").industry, [],
        registry_match=match)
    assert result.status == cons.PASS
    assert "SIC 3845" in result.basis and result.sources[0]["tier"] == "T2_regulator_or_gov"


@pytest.mark.usefixtures("sec")
async def test_another_code_or_the_flag_off_adds_nothing() -> None:
    other = _outcome("2")
    await _attach(other)
    assert "sec_sic" not in other.lead.web and dp._sic_classification(other.lead) is None
    from types import SimpleNamespace

    off = SimpleNamespace(v3_discovery_recall_filing_enabled=True,
                          v3_discovery_recall_sic_enabled=False,
                          v3_discovery_sec_business_exposure_enabled=True)
    o = _outcome("1488917")
    await _attach(o, off)
    assert "sec_sic" not in o.lead.web


def test_a_search_lead_is_never_classified_by_the_code() -> None:
    lead = CompanyLead(name="X", ticker="X", exchange_raw="NYSE", country=None,
                       listing_source_url=None, evidence_url=None, why=None,
                       source="external_search", discovery_mode="search",
                       web={"sec_sic": {"code": "3845", "description": "", "term": "t"}})
    assert dp._sic_classification(lead) is None


# ── ADR-130: registry and held companies ─────────────────────────────────── #


def _held(mode: str | None, cik: str | None = "1588978") -> IdentityOutcome:
    lead = CompanyLead(name="PROCEPT BioRobotics", ticker="PRCT", exchange_raw="NASDAQ",
                       country="US", listing_source_url=None, evidence_url=None, why=None,
                       source="platform_registry", discovery_mode=mode)
    return IdentityOutcome(lead=lead, status=IDENTITY_VERIFIED, ticker="PRCT", exchange="US",
                           name="PROCEPT BioRobotics", directory_listing={"cik": cik} if cik else None)


@pytest.fixture
def sic_reads(monkeypatch: Any) -> list[str]:
    read: list[str] = []

    async def section(cik: str, **_kw: Any) -> Any:
        read.append(cik)
        sb._remember_sic(cik, {"sic": "3841", "sicDescription": "Surgical & Medical Instruments"})
        return None, 1

    sb._SIC.clear()
    monkeypatch.setattr(sb, "sec_business_section", section)
    return read


async def test_a_held_company_is_classified_by_its_code(sic_reads: list[str]) -> None:
    intent = build_intent("US small-cap medical device companies", max_market_cap_usd=2e9)
    got = await dp._registrant_sic(_held(None), intent, cfg=settings, fetcher=None)
    assert got is not None and got["industry"].startswith("SIC 3841")
    assert cons.verify_industry(intent.industry, [], registry_match=got).status == cons.PASS
    # read once, then from the cache
    await dp._registrant_sic(_held(None), intent, cfg=settings, fetcher=None)
    assert sic_reads == ["1588978"]


async def test_no_code_read_where_it_could_not_count(sic_reads: list[str]) -> None:
    medical = build_intent("US small-cap medical device companies", max_market_cap_usd=2e9)
    software = build_intent("US small-cap cybersecurity software companies")
    assert await dp._registrant_sic(_held("search"), medical, cfg=settings, fetcher=None) is None
    assert await dp._registrant_sic(_held(None, cik=None), medical, cfg=settings,
                                    fetcher=None) is None
    assert await dp._registrant_sic(_held(None), software, cfg=settings, fetcher=None) is None
    from types import SimpleNamespace

    off = SimpleNamespace(v3_discovery_recall_sic_enabled=False)
    assert await dp._registrant_sic(_held(None), medical, cfg=off, fetcher=None) is None
    assert sic_reads == []
