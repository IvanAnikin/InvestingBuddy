"""V3.21.17 (ADR-128): with live web search, run ``7f72827d`` kept Artivion (0.92bn USD,
revenue +12.5%) out: no fetched page named it, and its own 10-K was not read."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

import pytest

from app.core.config import settings
from app.services.discovery import admission as adm
from app.services.discovery import pipeline as dp
from app.services.discovery import sec_business as sb
from app.services.discovery.identity import IDENTITY_VERIFIED, IdentityOutcome
from app.services.discovery.intent import build_intent
from app.services.discovery.leads import CompanyLead
from app.services.discovery.screening import segment_term_patterns

TERMS = segment_term_patterns(("medical device",), ("medical technology",))
ARTIVION = ("Overview Artivion, Inc. (“Artivion,” the “Company,” “we,” or “us”), is a leader in "
            "the manufacturing, processing, and distribution of medical devices and implantable "
            "human tissues. We have four major product families.")


# ── what a registrant says it is ────────────────────────────────────────── #


@pytest.mark.parametrize(("name", "text"), [
    ("ARTIVION, INC.", ARTIVION),
    ("LeMaitre Vascular", "Overview We are a global provider of medical devices used in surgery."),
    ("iRadimed Corp", "Overview IRADIMED CORPORATION (“IRadimed”) develops, manufactures and "
                      "distributes MRI compatible medical devices and accessories."),
    ("AngioDynamics", "AngioDynamics is a diversified medical technology company."),
])
def test_a_registrant_that_is_or_makes_it(name: str, text: str) -> None:
    term, sentence = sb.self_description(text, TERMS, name=name) or ("", "")
    assert term == "medical device" and sentence


@pytest.mark.parametrize(("name", "text"), [
    # live sections that only mention the words
    ("Henry Schein Inc", "This includes an aging population, improved access to care and the "
                         "proliferation of medical technology and testing."),
    ("Elevance Health", "Advances in medical technology, changes in drug utilization and "
                        "regulatory changes continue to raise healthcare costs."),
    ("Cloud Co", "We are a provider of software for medical device companies."),
    ("Cloud Co", "We sell services to leading medical device manufacturers."),
    ("Law Co", "We are a firm advising on medical device regulations."),
    ("Other Co", "Acme Inc. is a medical device company."),
    ("Drug Co", "We are not a medical device company."),
    ("Drug Co", "The medical device market is a large one. We develop drugs."),
])
def test_a_mention_is_not_a_description(name: str, text: str) -> None:
    assert sb.self_description(text, TERMS, name=name) is None


def test_a_heading_split_by_markup_is_still_the_section() -> None:
    # STAAR's 10-K: "ITEM 1. B usiness".
    body = ("ITEM 1. Business 2 ITEM 1A. Risk Factors 18 " + "x " * 200
            + "ITEM 1. B usiness STAAR designs lenses. " + "word " * 400
            + "ITEM 1A. Risk Factors many.")
    text, basis = sb.business_section(body, "10-K") or ("", "")
    assert basis == "item_heading" and text.startswith("STAAR designs lenses.")


# ── admission ───────────────────────────────────────────────────────────── #


def _mention() -> dict[str, Any]:
    return {"theme_terms": ["medical device"], "source_class": "regulatory_filing",
            "domain": "www.sec.gov", "passage_ref": "wp:1", "evidence_id": "wp:1",
            "issuer_origin": True, "method": dp.METHOD_SEC_BUSINESS}


def test_a_filing_stands_in_for_the_search_and_is_labelled_not_admitted() -> None:
    d = adm.decide_recall(has_provenance=False, identity_verified=True, mentions=[_mention()],
                          issuer_filing=True)
    assert d.state == adm.STATE_LABELLED and d.codes == [] and not d.admitted
    assert d.rules["A1"] == {"passed": False, "waived_by": "issuer_filing"}
    assert d.theme_evidence["corroboration"] == adm.CORROBORATION_ISSUER_ONLY


def test_without_the_filing_or_the_listing_the_rule_is_unchanged() -> None:
    for kw in ({"mentions": []}, {"mentions": [_mention()], "issuer_filing": False}):
        d = adm.decide_recall(has_provenance=False, identity_verified=True, **kw)
        assert d.state == adm.STATE_ALSO_SURFACED
        assert d.codes[0] == adm.CODE_RECALL_NOT_CORROBORATED
    d = adm.decide_recall(has_provenance=False, identity_verified=False, mentions=[_mention()],
                          issuer_filing=True)
    assert d.state == adm.STATE_REJECTED
    # the flag alone, with no passage, waives nothing
    d = adm.decide_recall(has_provenance=False, identity_verified=True, issuer_filing=True)
    assert d.state == adm.STATE_ALSO_SURFACED


# ── the step ────────────────────────────────────────────────────────────── #

URL = "https://www.sec.gov/Archives/edgar/data/784199/000078419926000010/aort.htm"


def _outcome(ticker: str, cik: str | None, mode: str = "model_recall", **web: Any
             ) -> IdentityOutcome:
    lead = CompanyLead(name="Artivion, Inc.", ticker=ticker, exchange_raw="NYSE", country="US",
                       listing_source_url=None, evidence_url=None, why=None,
                       source="external_search", discovery_mode=mode, web=web or None)
    return IdentityOutcome(lead=lead, status=IDENTITY_VERIFIED, ticker=ticker, exchange="US",
                           name="ARTIVION, INC.",
                           directory_listing={"cik": cik} if cik else None)


async def _attach(outcomes: list[IdentityOutcome], cfg: Any = settings) -> None:
    await dp._attach_recall_filings(
        outcomes, intent=build_intent("US small-cap medical device companies",
                                      max_market_cap_usd=2e9),
        cfg=cfg, fetcher=None, gate=asyncio.Semaphore(2))


@pytest.fixture
def filings(monkeypatch: Any) -> list[str]:
    read: list[str] = []

    async def section(cik: str, **_kw: Any) -> Any:
        read.append(cik)
        if cik == "9":
            raise TimeoutError
        if cik == "8":
            return None, 2
        text = ARTIVION if cik == "784199" else "Overview We develop drugs."
        return sb.BusinessSection(cik, "10-K", "2026-02-18", URL, text, "item_heading"), 2

    monkeypatch.setattr(sb, "sec_business_section", section)
    monkeypatch.setattr("app.services.discovery.screening._terms", lambda _i: TERMS)
    return read


async def test_the_passage_is_recorded_with_its_filing(filings: list[str]) -> None:
    good, other, none, boom, nocik = (
        _outcome("AORT", "784199"), _outcome("DRUG", "7"), _outcome("OLD", "8"),
        _outcome("BOOM", "9"), _outcome("X", None))
    await _attach([good, other, none, boom, nocik])
    (m,) = good.lead.web["mentions"]
    assert adm.is_a3_passage(m) and m["url"] == URL and "leader in" in m["passage"]
    assert m["regulated_document"]["published_at"] == "2026-02-18"
    reasons = [o.lead.web["issuer_filing"]["reason"] for o in (other, none, boom, nocik)]
    assert reasons == ["no_statement_of_the_theme", "no_readable_annual_report", "TimeoutError",
                       "no_sec_registrant_found"]
    assert all("mentions" not in o.lead.web for o in (other, none, boom, nocik))


async def test_only_recalled_leads_without_evidence_are_read(filings: list[str]) -> None:
    has = {"theme_terms": ["medical device"], "source_class": "trade_publication",
           "domain": "mddionline.com", "passage_ref": "wp:2"}
    await _attach([_outcome("S", "784199", mode="search"),
                   _outcome("E", "784199", mentions=[has])])
    assert filings == []
    await _attach([_outcome("AORT", "784199")],
                  SimpleNamespace(v3_discovery_recall_filing_enabled=False))
    assert filings == []
