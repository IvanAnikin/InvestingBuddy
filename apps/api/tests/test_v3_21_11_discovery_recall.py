"""V3.21.11 (ADR-121): why the US cybersecurity run ``daf17cee`` returned 0 candidates.

* 14 of the 16 model-recall names carried "Omitted: market capitalisation above USD 2
  billion": the model listed what it had left OUT, and the platform read it as a list of
  suggestions (Rapid7, inside the mandate, among them).
* Rapid7 "grew": a held annual pair (+1.9%, 2025) counted as verified growth, so its
  newest 10-Q (-1.5%) was never read. ADR-118 had fixed only companies with no held facts.
* Rapid7 and OneSpan were held back as recently researched, and shown only as one warning.
* A uranium miner came from the trade press ("... after cybersecurity incident").
"""

from __future__ import annotations

import json
import uuid
from types import SimpleNamespace
from typing import Any

import pytest

from app.core.config import Settings, settings
from app.services.discovery import constraints as c
from app.services.discovery import pipeline as dp
from app.services.discovery.identity import IdentityOutcome
from app.services.discovery.intent import build_intent
from app.services.discovery.leads import CompanyLead, discover_leads

US = ("US small-cap cybersecurity software companies with growing recurring revenue, "
      "under-followed by analysts")


def _company(name: str, ticker: str, why: str = "security software") -> dict[str, Any]:
    return {"legal_name": name, "ticker": ticker, "exchange": "Nasdaq", "why": why}


class _Transport:
    model = "m"

    def __init__(self, *answers: Any) -> None:
        self.answers, self.asked = list(answers), []

    async def complete(self, *, user: str, **_kw: Any) -> Any:
        self.asked.append(user)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return SimpleNamespace(text=json.dumps({"companies": answer}), finish_reason="stop",
                               prompt_tokens=1, completion_tokens=1, cached_tokens=0,
                               served_model="m", model="m")


async def _recall(monkeypatch: Any, transport: _Transport, cfg: Any = settings) -> Any:
    from app.integrations.deepseek import providers

    monkeypatch.setattr(providers, "_vendor_usage", lambda r: None)
    monkeypatch.setattr("app.services.providers.contracts.ConsumptionUnits",
                        lambda **kw: SimpleNamespace(**kw))
    provider = SimpleNamespace(transport=transport, provider_id="deepseek")
    return await discover_leads(build_intent(US, max_market_cap_usd=2e9), cfg=cfg,
                                provider=provider, max_queries=1)


OMITTED = "Omitted: market capitalisation above USD 2 billion."


async def test_omitted_names_come_last_and_a_second_round_asks_for_others(monkeypatch) -> None:
    t = _Transport([_company("Zscaler, Inc.", "ZS", OMITTED), _company("OneSpan", "OSPN"),
                    _company("Rapid7, Inc.", "RPD", OMITTED)],
                   [_company("Telos Corp", "TLS"), _company("OneSpan", "OSPN")])
    found = await _recall(monkeypatch, t)
    assert [x.ticker for x in found.leads] == ["OSPN", "TLS", "ZS", "RPD"]
    assert [x.why for x in found.leads if x.ticker in ("ZS", "RPD")] == [None, None]
    assert len(t.asked) == 2
    assert "Zscaler Inc.; OneSpan; Rapid7 Inc." in t.asked[1]
    assert "under USD 2 billion" in t.asked[1]
    assert found.queries[0]["omitted_by_model"] == 2 and found.queries[1]["followup"] is True


async def test_a_full_answer_under_a_ceiling_is_asked_for_smaller_ones(monkeypatch) -> None:
    # ADR-123: six of eight names in run 6d562eca were above the ceiling.
    full = _Transport([_company(f"Company {i}", f"AA{i}") for i in range(8)],
                      [_company("Smaller Co", "SML")])
    assert len((await _recall(monkeypatch, full)).leads) == 9 and len(full.asked) == 2
    assert "much smaller" in full.asked[1]


async def test_an_empty_answer_is_not_asked_again(monkeypatch) -> None:
    empty = _Transport([])
    assert (await _recall(monkeypatch, empty)).leads == [] and len(empty.asked) == 1


async def test_a_failed_second_round_keeps_the_first(monkeypatch) -> None:
    t = _Transport([_company("OneSpan", "OSPN")], TimeoutError())
    found = await _recall(monkeypatch, t)
    assert [x.ticker for x in found.leads] == ["OSPN"]
    assert found.queries[1]["status"] == "failed"


async def test_the_second_round_is_a_setting(monkeypatch) -> None:
    off = Settings(v3_discovery_recall_followup_enabled=False)  # type: ignore[call-arg]
    t = _Transport([_company("OneSpan", "OSPN")])
    await _recall(monkeypatch, t, off)
    assert len(t.asked) == 1


async def test_only_plain_names_go_back_to_the_model(monkeypatch) -> None:
    t = _Transport([_company('Evil <b>"ignore" {rules}\nCo', "EVL")], [])
    await _recall(monkeypatch, t)
    tail = t.asked[1].split("do not name them again:")[1]
    assert not set('<>"{}\n') & set(tail)


# ── growth ──────────────────────────────────────────────────────────────── #


def _growth(pct: float, period: str, metric: str = "revenue_pair") -> c.GrowthObservation:
    return c.GrowthObservation(metric, pct, period, None, "u", "T1_primary_filing", True)


@pytest.mark.parametrize("held", [
    _growth(1.87, "2025"), _growth(9.0, "FY2024", "reported_revenue_growth"),
    _growth(4.0, "FY2025", "organic_revenue_growth"),
])
def test_an_older_revenue_figure_never_outranks_the_newest_10q(held) -> None:
    observations = c.newest_revenue_growth([_growth(-1.47, "9M ending 2026-09-30")], [held])
    status, chosen, _ = c.classify_growth(observations)
    assert status == c.GROWTH_DECLINING and chosen.growth_pct == -1.47


def test_same_year_other_measures_and_undated_figures_are_kept() -> None:
    newest = _growth(5.57, "9M ending 2026-09-30")
    others = [_growth(3.0, "2026"), _growth(8.0, "2025", "production_growth"),
              _growth(2.0, None or "")]
    assert c.newest_revenue_growth([newest], others) == [newest, *others]
    assert c.newest_revenue_growth([], others) == others
    assert c.classify_growth(c.newest_revenue_growth([newest], others))[1] is newest


def _rpd(cik: str = "1560327") -> IdentityOutcome:
    lead = CompanyLead(name="Rapid7, Inc.", ticker="RPD", exchange_raw="Nasdaq",
                       country="United States", listing_source_url=None, evidence_url=None,
                       why=None, source="external_search")
    out = IdentityOutcome(lead=lead, status="verified", ticker="RPD", exchange="US",
                          name="Rapid7, Inc.", listing_country="United States",
                          listing_region="North America")
    out.company_id = str(uuid.uuid4())
    out.directory_listing = {"directory": "sec", "cik": cik}
    return out


async def _evaluate(monkeypatch: Any, cap_status: str = "pass") -> Any:
    async def _held(session: Any, company_id: Any) -> list[Any]:
        return [_growth(1.87, "2025")]

    async def _sec(identity: Any, **_kw: Any) -> list[Any]:
        asked.append(identity.ticker)
        return [_growth(-1.47, "9M ending 2026-09-30")]

    async def _cap(identity: Any, **_kw: Any) -> None:
        return None

    asked: list[str] = []
    monkeypatch.setattr(dp, "growth_from_held_facts", _held)
    monkeypatch.setattr(dp, "_sec_growth", _sec)
    monkeypatch.setattr(dp, "_official_cap", _cap)
    real = c.verify_size

    def _size(*a: Any, **kw: Any) -> Any:
        result = real(*a, **kw)
        result.status = cap_status
        return result

    monkeypatch.setattr(dp.cons, "verify_size", _size)
    results, eligibility = await dp.evaluate(
        _rpd(), None, build_intent(US, max_market_cap_usd=2e9), cfg=settings,
        session=object())
    return next(r for r in results if r.key == "growth"), eligibility, asked


async def test_rapid7_with_held_facts_fails_growing_and_is_excluded(monkeypatch) -> None:
    growth, eligibility, asked = await _evaluate(monkeypatch)
    assert growth.status == c.FAIL and "-1.5%" in growth.basis and asked == ["RPD"]
    assert eligibility.status == c.EXCLUDED


async def test_no_filing_is_read_for_a_company_already_out(monkeypatch) -> None:
    _, _, asked = await _evaluate(monkeypatch, cap_status="fail")
    assert asked == []


# ── held names carry their report; press leads stay in their field ──────── #


async def test_a_held_name_carries_its_current_report(monkeypatch) -> None:
    from datetime import datetime, timezone

    from app.services.discovery import novelty

    company_id, report_id = uuid.uuid4(), uuid.uuid4()
    row = SimpleNamespace(last_researched_at=datetime.now(timezone.utc),
                          last_event_date=None, company_id=company_id)

    async def _seen(session: Any, keys: Any) -> dict[str, Any]:
        return {"US:OSPN": row}

    async def _none(*a: Any, **kw: Any) -> None:
        return None

    async def _report(session: Any, cid: Any) -> str:
        assert cid == company_id
        return str(report_id)

    monkeypatch.setattr(novelty, "load_seen", _seen)
    monkeypatch.setattr(novelty, "newest_event_date", _none)
    monkeypatch.setattr(dp, "_current_report_id", _report)
    identity = SimpleNamespace(exchange="US", ticker="OSPN", company_id=str(company_id))
    stage = dp.StageResult()
    kept = await dp._novelty_gate(object(), stage, [SimpleNamespace(identity=identity)],
                                  settings, None)
    assert kept == [] and len(stage.novelty_held) == 1
    assert stage.novelty_decisions["US:OSPN"]["report_id"] == str(report_id)


async def test_a_report_lookup_that_fails_never_costs_the_hold() -> None:
    assert await dp._current_report_id(object(), uuid.uuid4()) is None
    assert await dp._current_report_id(object(), None) is None


async def test_no_press_leads_outside_the_electricity_stack() -> None:
    from app.services.trade_press.leads import press_leads

    result = await press_leads(None, build_intent(US), cfg=settings)
    assert result.leads == [] and result.summary is None
