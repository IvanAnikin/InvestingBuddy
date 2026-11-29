"""V3.21.13 (ADR-123): what run ``6d562eca`` and report ``22ae2d91`` (Tactile) got wrong.

Every figure asserted here is the issuer's own, from SEC XBRL (fixtures trimmed from
companyfacts of 2026-11-29).
"""

from __future__ import annotations

import json
import uuid
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from app.core.config import settings
from app.services.classification.resolver import resolve_classification
from app.services.discovery import constraints as cons
from app.services.discovery.directories import sec_revenue_growth
from app.services.discovery.leads import LeadQuery, followup_query
from app.services.discovery.screening import readable_clause
from app.services.pipeline import held_reading as hr
from app.services.pipeline.enterprise_value_step import trailing_ebit
from app.services.pipeline.market_implied_step import trailing_cash_flow
from app.services.quantifier_check import corrected, unsupported_dominance
from app.services.sources.document_fetcher import DocumentFetchResult
from app.services.valuation.enterprise_value import enterprise_value_block
from app.services.valuation.trailing import latest_period_block, trailing_twelve_months

FIXTURES = Path(__file__).parent / "fixtures"
TODAY = date(2026, 11, 29)


def _facts(name: str) -> dict[str, Any]:
    return json.loads((FIXTURES / f"sec_{name}_companyfacts_2026q3.json").read_text())


# ── growth ──────────────────────────────────────────────────────────────── #


def _concepts(facts: dict[str, Any]) -> Any:
    async def fetch(url, **kw):  # noqa: ANN001, ANN202
        concept = url.rsplit("/", 1)[1].removesuffix(".json")
        body = facts["facts"]["us-gaap"].get(concept)
        return DocumentFetchResult(
            requested_url=url, final_url=url, status_code=200 if body else 404,
            content_type="application/json", document_type="html",
            content=json.dumps(body).encode() if body else None)

    return fetch


async def test_inogen_growth_is_the_newest_total_with_the_newest_quarter() -> None:
    obs = await sec_revenue_growth("1294133", fetcher=_concepts(_facts("ingn")), today=TODAY)
    assert obs.growth_pct == 2.82 and obs.period == "9M ending 2026-09-30"
    assert obs.latest_quarter_pct == -2.4
    assert obs.source_url.endswith("/us-gaap/Revenues.json")
    status, _chosen, basis = cons.classify_growth([obs])
    assert status == cons.GROWTH_ESTABLISHED
    assert basis == "revenue pair +2.8% (9M ending 2026-09-30); newest quarter -2.4%"


async def test_tactile_growth_is_unchanged_and_names_its_quarter() -> None:
    obs = await sec_revenue_growth("1027838", fetcher=_concepts(_facts("tcmd")), today=TODAY)
    assert obs.growth_pct == 11.9 and obs.latest_quarter_pct == 7.12


# ── newest period and trailing twelve months ────────────────────────────── #


def test_the_newest_quarter_shows_tactiles_profit_decline() -> None:
    block = latest_period_block(_facts("tcmd"), source_url="u", today=TODAY)
    quarter = {r["key"]: (r["value"], r["prior"], r["change_pct"]) for r in block["quarter"]}
    assert quarter["operating_profit"] == (9_591_000, 10_963_000, -12.5)
    assert quarter["eps_diluted"] == (0.31, 0.36, -13.9)
    ytd = {r["key"]: r["change_pct"] for r in block["year_to_date"]}
    assert ytd["operating_cash_flow"] == -41.6 and ytd["revenue"] == 11.9


def test_trailing_figures_are_year_plus_ytd_minus_prior_ytd() -> None:
    ttm = trailing_twelve_months(_facts("tcmd"), "operating_profit")
    assert ttm["value"] == 33_658_000 and ttm["period"] == "TTM to 2026-09-30"
    assert trailing_twelve_months(_facts("tcmd"), "operating_cash_flow")["value"] == 32_189_000


def test_a_loss_has_no_percentage_change() -> None:
    block = latest_period_block(_facts("ingn"), source_url="u", today=TODAY)
    row = next(r for r in block["quarter"] if r["key"] == "operating_profit")
    assert row["value"] == -15_584_000 and row["change_pct"] is None


def test_a_stale_filer_and_a_newer_annual_report_give_no_block() -> None:
    assert latest_period_block(_facts("tcmd"), source_url="u", today=date(2027, 12, 1)) is None
    facts = _facts("tcmd")
    facts["facts"]["us-gaap"]["Revenues"]["units"]["USD"].append(
        {"start": "2026-01-01", "end": "2026-12-31", "val": 1.0, "form": "10-K",
         "filed": "2027-02-17"})
    assert latest_period_block(facts, source_url="u", today=date(2027, 3, 1)) is None
    assert latest_period_block({}, source_url="u", today=TODAY) is None


def test_the_trailing_multiple_stands_beside_the_fiscal_one() -> None:
    block = latest_period_block(_facts("tcmd"), source_url="u", today=TODAY)
    held = trailing_twelve_months(_facts("tcmd"), "operating_profit")["fiscal_year_value"]
    ebit = {"value": held, "currency": "USD", "period": "FY2025"}
    out = enterprise_value_block(
        market_cap={"amount": 630_374_636, "currency": "USD", "as_of": "2026-11-27"},
        balance={"period": "2026-09-30", "currency": "USD", "total_debt": 0,
                 "cash": 75_110_000, "filed": "2026-11-02"},
        ebit=ebit, trailing_ebit=trailing_ebit(block, ebit))
    values = {m["key"]: m["value"] for m in out["multiples"]}
    assert values["ev_to_ebit"] == 18.96 and values["ev_to_ebit_ttm"] == 16.5


def test_trailing_is_refused_when_the_tag_is_not_the_held_figure() -> None:
    block = latest_period_block(_facts("tcmd"), source_url="u", today=TODAY)
    assert trailing_ebit(block, {"value": 1_000_000, "currency": "USD"}) is None
    assert trailing_ebit(None, {"value": 1_000_000, "currency": "USD"}) is None
    annual = {"operating_cash_flow": 42_811_000, "capital_expenditure": 2_380_000,
              "currency": "USD"}
    ttm = trailing_cash_flow(block, annual)
    assert float(ttm["operating_cash_flow"] - ttm["capital_expenditure"]) == 29_024_000
    assert trailing_cash_flow(block, {**annual, "operating_cash_flow": 1.0}) is None


# ── sector, recall, wording ─────────────────────────────────────────────── #


@pytest.mark.parametrize(("text", "sector"), [
    ("Surgical & Medical Instruments & Apparatus", "Healthcare"),
    ("Electromedical & Electrotherapeutic Apparatus", "Healthcare"),
    ("Instruments For Meas & Testing of Electricity & Elec Signals", "Technology"),
    ("Electronic Computers", "Technology"),
])
def test_a_medical_instrument_maker_is_healthcare(text: str, sector: str) -> None:
    assert resolve_classification(sic_code="3841" if "Medical" in text else None,
                                  sic_description=text).sector == sector


def test_the_capped_second_round_asks_for_smaller_companies() -> None:
    lead = SimpleNamespace(name="GE HealthCare")
    query = LeadQuery(text="Find companies.", focus="f", geography="g")
    assert "much smaller" in followup_query(query, [lead], smaller=True).text
    assert "much smaller" not in followup_query(query, [lead]).text


def test_a_clause_that_starts_mid_sentence_is_readable() -> None:
    assert readable_clause("(“we,” “us,” and “our”) is a medical technology company") == (
        "The company is a medical technology company")
    assert readable_clause("Our devices treat lymphedema") == "Our devices treat lymphedema"


def test_dominance_must_agree_with_the_shares() -> None:
    wrong = ("Government payers dominate: Medicare 24% and Veterans Administration 9% of "
             "total FY2025 revenue (FY2024: 18% and 11%).")
    assert corrected(wrong) == (
        "Medicare 24% and Veterans Administration 9% of total FY2025 revenue "
        "(FY2024: 18% and 11%).")
    right = "Private insurers dominate: 51% of total FY2025 revenue."
    assert corrected(right) == right
    inline = "Medicare is the majority payer with 24% of revenue."
    assert corrected(inline).endswith("(the shares stated sum to 24%, less than half).")
    no_share = "Management expects pneumatic devices to dominate the market."
    assert corrected(no_share) == no_share


def test_the_editor_may_not_add_dominance() -> None:
    cited = "Medicare 24% and Veterans Administration 9% of total FY2025 revenue."
    assert unsupported_dominance("Government payers dominate revenue.", cited)
    assert not unsupported_dominance("Copper dominates sales.", "Copper was 77% of sales.")
    assert not unsupported_dominance("Government payers matter.", cited)


# ── reading the held passages ───────────────────────────────────────────── #


def test_core_reads_absorb_gap_topics_and_unknown_questions_are_skipped() -> None:
    reads = hr.plan_reads(
        ["material_risks", "valuation_inputs"],
        [{"question_key": "material_risks", "topics": ["governance"]},
         {"question_key": "valuation_inputs", "topics": ["share_count"]},
         {"question_key": "not_planned", "topics": ["legal"]},
         {"question_key": "valuation_inputs", "topics": []}])
    assert [(r.question_key, r.topics) for r in reads] == [
        ("material_risks", ("legal", "governance")), ("valuation_inputs", ("share_count",))]
    keys = [r.question_key for r in hr.CORE_READS]
    assert len(hr.plan_reads(keys, [])) == len(keys) <= hr.MAX_READS


def _hit(ident: str, day: str, text: str) -> dict[str, Any]:
    return {"evidence_id": ident, "published_at": day, "text": text}


LEGAL = "Legal proceedings: the qui tam litigation was dismissed with prejudice."


def test_passages_carry_the_topic_and_the_newest_filing_leads() -> None:
    hits = [_hit("old", "2026-02-17", LEGAL), _hit("new", "2026-11-02", LEGAL),
            _hit("new", "2026-11-02", LEGAL), _hit("off", "2026-11-02", "Our offices.")]
    assert [p["evidence_id"] for p in hr.choose_passages(hits, ["legal"])] == ["new", "old"]


async def test_no_indexed_document_reads_nothing() -> None:
    out = await hr.read_held_passages(
        None, SimpleNamespace(id=uuid.uuid4()), plan=SimpleNamespace(questions=[]),
        inventory=[], search=None, write_up=None)
    assert out.findings == 0 and out.stopped_by == "no_indexed_primary_document"


# ── the earnings release ────────────────────────────────────────────────── #


def _event(form: str, day: str, items: list[str] | None = None) -> Any:
    return SimpleNamespace(form_type=form, filing_date=day, item_numbers=items or [],
                           accession_number="0001104659-26-121315", report_date=None)


async def _results(monkeypatch: Any, events: list[Any], entries: list[dict[str, Any]],
                   newest: str = "2026-11-02") -> tuple[Any, list[dict[str, Any]]]:
    from app.services.corpus import filing_evidence as fe

    asked: list[dict[str, Any]] = []

    async def ensure(session, **kw):  # noqa: ANN001, ANN202
        asked.append(kw)
        return SimpleNamespace(to_dict=lambda: {"state": "ready"})

    async def index(cik, accession, *, cfg):  # noqa: ANN001, ANN202
        return entries

    monkeypatch.setattr(fe, "ensure_filing_corpus_evidence", ensure)
    cfg = settings.model_copy(update={"primary_document_sec_body_enabled": True})
    out = await fe._ensure_results_8k(
        None, company=SimpleNamespace(id=uuid.uuid4()), cfg=cfg, events=events, cik="1027838",
        out={"quarterly": {"filing_date": newest}}, exhibit_index=index)
    return out, asked


EX = [{"name": "tcmd-8k.htm", "type": "8-K"}, {"name": "tcmd-ex99d1.htm", "type": "EX-99.1"}]


async def test_the_newest_release_is_read_by_its_exhibit(monkeypatch) -> None:
    out, asked = await _results(monkeypatch, [
        _event("8-K", "2026-11-20", ["5.02"]), _event("8-K", "2026-11-02", ["2.02", "9.01"])], EX)
    assert out["state"] == "ready" and out["document"] == "tcmd-ex99d1.htm"
    assert asked[0]["document_name"] == "tcmd-ex99d1.htm"


async def test_an_old_release_or_one_without_an_exhibit_is_not_read(monkeypatch) -> None:
    out, asked = await _results(monkeypatch, [_event("8-K", "2026-08-03", ["2.02"])], EX)
    assert out is None and asked == []
    out, asked = await _results(monkeypatch, [_event("8-K", "2026-11-02", ["2.02"])], EX[:1])
    assert out["reason"] == "no_press_release_exhibit" and asked == []


# ── the whole reading step, over a real ledger and the real write-up ─────── #

DECLINE = ("Operating income for the three months ended September 30, 2026 was $9.6 million "
           "compared to $11.0 million a year earlier.")


class _ThinkingModel:
    """Cut off while reasoning; answers in full with reasoning off."""

    def __init__(self) -> None:
        self.calls: list[tuple[bool | None, str]] = []

    async def complete(self, *, system: str, user: str, max_tokens: int, timeout: int,
                       json_mode: bool = False, thinking: bool | None = None) -> Any:
        self.calls.append((thinking, system))
        cut = thinking is None
        return SimpleNamespace(
            payload={} if cut else {"findings": [
                {"statement": DECLINE, "mechanism": "m", "direction": "adverse",
                 "confidence": 0.9, "statement_kind": "actual", "period": "Q3 2026",
                 "evidence_ids": ["11111111-1111-1111-1111-111111111111"]},
                {"statement": "Invented.", "evidence_ids": ["not-given"]}],
                "gaps": [{"description": "g", "why_it_matters": "w"}]},
            payload_parsed=not cut, truncated=cut, finish_reason="length" if cut else "stop")


async def test_a_held_passage_becomes_a_finding_once() -> None:
    from sqlalchemy import select

    from app.models.ledger import ResearchFinding, ResearchGap
    from app.services.agents.investigator import LLMInvestigator
    from app.services.director.planner import PlannedQuestion
    from app.services.ledger import store as ledger
    from tests.test_report_reconciliation import session as session_fixture

    agen = session_fixture.__wrapped__()
    session = await agen.__anext__()
    try:
        run = await ledger.open_run(session, mode="standard")
        model = _ThinkingModel()
        worker = LLMInvestigator(session=None, company_id=uuid.uuid4(), ticker="TCMD",
                                 exchange="US", client=model, company_name="Tactile")

        async def write_up(role, question, passages):  # noqa: ANN001, ANN202
            assert "operating income" in question.text
            return await worker.read_passages(role, question, passages)

        async def search(query):  # noqa: ANN001, ANN202
            return [{"evidence_id": "11111111-1111-1111-1111-111111111111",
                     "text": DECLINE, "published_at": "2026-11-02", "form": "10-Q",
                     "document_type": "interim_report"}]

        plan = SimpleNamespace(questions=[PlannedQuestion(
            key="profitability", text="How profitable is it?", origin="base",
            domain="financial_capacity", owner_role="financial_analyst")])
        kw = {"plan": plan, "inventory": [{"indexed_chunks": 3}], "search": search,
              "write_up": write_up}
        first = await hr.read_held_passages(session, run, **kw)
        again = await hr.read_held_passages(session, run, **kw)
        assert (first.findings, again.findings) == (1, 0)
        rows = (await session.execute(select(ResearchFinding))).scalars().all()
        assert [r.statement for r in rows] == [DECLINE]
        assert rows[0].question_key == "profitability" and rows[0].direction == "adverse"
        # The write-up's own gaps are not the run's, and the invented id is refused.
        assert (await session.execute(select(ResearchGap))).scalars().all() == []
        # Cut off while reasoning → asked again with reasoning off, for the FULL answer.
        assert [c[0] for c in model.calls[:2]] == [None, False]
        assert "YOUR PREVIOUS REPLY WAS CUT OFF" not in model.calls[1][1]
        assert worker.diagnostics.retries_recovered >= 1
    finally:
        await agen.aclose()
