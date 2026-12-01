"""V3.21.14 (ADR-125): what run ``60964bd7`` and report ``24bafd37`` (Tactile) got wrong."""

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
from app.services.classification.service import ensure_company_classification
from app.services.discovery.directories import sec_revenue_growth
from app.services.pipeline import gap_answers as ga
from app.services.pipeline import held_reading as hr
from app.services.pipeline import professional_research as pr
from app.services.sources.document_fetcher import DocumentFetchResult
from app.services.valuation.trailing import latest_period_block, trailing_twelve_months

FIXTURES = Path(__file__).parent / "fixtures"
TODAY = date(2026, 11, 30)
LMAT = json.loads((FIXTURES / "sec_lmat_companyfacts_2026q3.json").read_text())


# ── LeMaitre: revenue under another tag since 2026 ──────────────────────── #


async def _fetch(url: str, **_kw: Any) -> DocumentFetchResult:
    body = LMAT["facts"]["us-gaap"].get(url.rsplit("/", 1)[1].removesuffix(".json"))
    return DocumentFetchResult(
        requested_url=url, final_url=url, status_code=200 if body else 404,
        content_type="application/json", document_type="html",
        content=json.dumps(body).encode() if body else None)


async def test_lemaitre_growth_is_the_newest_period_not_the_abandoned_tag() -> None:
    obs = await sec_revenue_growth("1158895", fetcher=_fetch, today=TODAY)
    assert obs.growth_pct == 10.67 and obs.period == "9M ending 2026-09-30"
    assert obs.latest_quarter_pct == 11.34


def test_lemaitre_newest_block_and_trailing_revenue() -> None:
    block = latest_period_block(LMAT, source_url=None, today=TODAY)
    quarter = {q["key"]: q for q in block["quarter"]}
    assert quarter["revenue"]["value"] == 67_970_000
    assert quarter["revenue"]["change_pct"] == 11.3
    assert trailing_twelve_months(LMAT, "revenue")["value"] == (
        249_602_000 + 204_903_000 - 185_149_000)


async def test_annual_chart_uses_the_concept_with_the_newest_year(monkeypatch) -> None:  # noqa: ANN001
    from app.services import report_market_data_service as rm

    def payload(years: list[int]) -> dict[str, Any]:
        return {"units": {"USD": [
            {"start": f"{y}-01-01", "end": f"{y}-12-31", "val": y, "form": "10-K",
             "filed": f"{y + 1}-02-01"} for y in years]}}

    held = {"RevenueFromContractWithCustomerExcludingAssessedTax": payload([2021, 2022]),
            "RevenueFromContractWithCustomerIncludingAssessedTax": payload([2022, 2023])}

    async def read(_cik: str, concept: str) -> tuple[bool, Any]:
        return True, held.get(concept)

    monkeypatch.setattr(rm, "_read_concept", read)
    ok, url, facts = await rm._revenue_facts("1")
    assert ok and url.endswith("IncludingAssessedTax.json") and max(facts) == "2023-12-31"


# ── sector: an own estimate is recomputed, a source is kept ─────────────── #

SIC_WORDS = "Surgical & Medical Instruments & Apparatus"


def test_a_stored_estimate_follows_the_corrected_rule() -> None:
    got = resolve_classification(
        sic_code="3841", stored_sector="Technology", stored_industry_raw=SIC_WORDS,
        stored_tier="T6_model_estimate")
    assert (got.sector, got.source, got.is_inferred) == ("Healthcare", "inferred_from_text", True)
    assert got.matching_sector is None  # an estimate still selects no methodology


@pytest.mark.parametrize("tier", [None, "T5_api_aggregator", "T2_regulator_or_gov"])
def test_a_sourced_sector_is_kept(tier: str | None) -> None:
    got = resolve_classification(
        sic_code="3841", stored_sector="Technology", stored_industry_raw=SIC_WORDS,
        stored_tier=tier)
    assert got.sector == "Technology"


def test_an_estimate_is_kept_when_its_words_name_no_sector() -> None:
    got = resolve_classification(
        stored_sector="Technology", stored_industry_raw="Misc", stored_tier="T6_model_estimate")
    assert got.sector == "Technology"


async def test_the_corrected_sector_is_persisted() -> None:
    class Nested:
        async def __aenter__(self) -> None: ...
        async def __aexit__(self, *_a: Any) -> None: ...

    async def flush() -> None: ...

    session = SimpleNamespace(begin_nested=lambda: Nested(), flush=flush)
    company = SimpleNamespace(
        ticker="TCMD", exchange="US", sector="Technology", industry=None,
        industry_raw=SIC_WORDS, sic_code="3841", classification_tier="T6_model_estimate",
        classification_updated_at=None)
    await ensure_company_classification(session, company, allow_fetch=False)
    assert company.sector == "Healthcare" and company.classification_tier == "T6_model_estimate"


# ── gaps the findings answer ────────────────────────────────────────────── #

GUIDE = ("Tactile guides FY2026 total revenue of $360-366 million and Adjusted EBITDA of "
         "$50-52 million, raised from $49-51 million.")
SPLIT = ("Q3 2026 revenue was $91.9M, of which lymphedema products contributed $81.8M (89%) "
         "and airway clearance products $10.0M (11%).")
SPLIT_FY = ("FY2025 revenue rose $36.5M: lymphedema sales +$19.0M (7%) and airway clearance "
            "sales +$17.5M (52%).")
SUBJECT = ga.terms_of("TACTILE SYSTEMS TECHNOLOGY INC")


def _check(gap: str, *statements: str, verdict: str = ga.ANSWERED) -> str | None:
    return ga.check({"description": gap}, [{"statement": s} for s in statements], verdict,
                    SUBJECT)


@pytest.mark.parametrize(("gap", "finding"), [
    ("No company guidance or outlook for FY2026 revenue, growth or capex appears.", GUIDE),
    ("Only cautionary language on non-GAAP measures appears; no Adjusted EBITDA or other "
     "non-GAAP figure value is stated.", GUIDE),
    ("No Q3 2026 product-line split (lymphedema vs airway clearance); product figures are "
     "FY2025 only.", SPLIT),
])
def test_the_reports_own_contradictions_may_close(gap: str, finding: str) -> None:
    assert _check(gap, finding) is None


@pytest.mark.parametrize(("gap", "finding", "why"), [
    ("No Q3 2026 product-line split (lymphedema vs airway clearance).", SPLIT_FY,
     "period_not_stated"),
    ("No peer revenue split between lymphedema and airway clearance.", SPLIT,
     "needs_a_non_issuer_source"),
    ("No dividend policy is stated.", GUIDE, "no_shared_subject"),
    ("No capacity figure for the lymphedema plant.",
     "The company states no figure is attached to the lymphedema plant capacity.",
     "finding_only_denies"),
    ("The lymphedema clearance cost is not quantified.",
     "The lymphedema clearance was received in April 2026.", "no_figure_stated"),
])
def test_a_wrong_proposal_is_refused(gap: str, finding: str, why: str) -> None:
    assert _check(gap, finding) == why


def test_the_company_name_is_not_a_shared_subject() -> None:
    assert _check("Tactile Systems dividend plans are absent.", GUIDE) == "no_shared_subject"


def test_unknown_ids_and_malformed_rows_are_refused() -> None:
    gaps = [{"id": "g", "description": "No FY2026 revenue outlook or Adjusted EBITDA."}]
    findings = [{"id": "f", "statement": GUIDE}]
    rows = [{"gap": "G9", "verdict": "answered", "findings": ["F1"]},
            {"gap": "G1", "verdict": "answered", "findings": ["F1", "F7"]},
            {"gap": "G1", "verdict": "maybe", "findings": ["F1"]}, "x"]
    answers, refused = ga.parse({"answers": rows}, gaps, findings)
    assert answers == [] and sum(refused.values()) == 3
    assert ga.parse(None, gaps, findings) == ([], {})
    answers, _ = ga.parse(
        {"answers": [{"gap": "G1", "verdict": "answered", "findings": ["F1"]}]}, gaps, findings)
    assert answers == [ga.Answer("g", ("f",), ga.ANSWERED)]


# ── synthesis and catalysts ─────────────────────────────────────────────── #

BY_LABEL = {"F1": {"statement": "Q3 2026 operating income fell to $9.6M from $11.0M."}}


@pytest.mark.parametrize("text", [
    "In the newest quarter operating income fell while revenue rose [F1].",
    "Operating income fell in the third quarter against a year earlier [F1].",
    "Cash from operations fell over the first nine months of the year [F1].",
    "A product received 510(k) clearance and reached the market [F1].",
])
def test_period_words_are_not_figures(text: str) -> None:
    assert pr.validate_sentence(text, BY_LABEL) == (True, None)


@pytest.mark.parametrize("text", [
    "Medicare was a quarter of the revenue in the last fiscal year [F1].",
    "Revenue rose by a quarter against the year before [F1].",
    "Operating income fell to nine million in the newest quarter [F1].",
    "Operating income fell by 13 percent in the newest quarter [F1].",
])
def test_figures_stay_refused(text: str) -> None:
    assert pr.validate_sentence(text, BY_LABEL) == (False, "states_a_figure")


def _report() -> dict[str, Any]:
    return {"subject": {}, "sections": [
        {"key": "executive_synthesis", "sentences": [], "author": "deterministic"},
        {"key": "financial_capacity", "title": "Financial capacity", "findings": [
            {"label": "F1", "statement": BY_LABEL["F1"]["statement"]},
            {"label": "F2", "statement": "Net income in the newest period fell on costs."}],
         "latest_period": {"period_end": "2026-09-30", "quarter": [
             {"key": "revenue", "label": "Revenue", "value": 91.9, "prior": 85.8},
             {"key": "operating_profit", "label": "Operating profit", "value": 9.6,
              "prior": 11.0},
             {"key": "net_income", "label": "Net income", "value": 7.2, "prior": 8.2}]}},
    ]}


def test_the_newest_quarter_is_stated_in_words_with_its_finding() -> None:
    sentence = pr.newest_quarter_sentence(_report())
    assert sentence["text"].startswith(
        "In the newest reported quarter revenue rose, operating profit fell and net income fell")
    assert sentence["labels"] == ["F1"]
    assert pr.newest_quarter_sentence({"sections": []}) is None


@pytest.mark.parametrize(("value", "prior", "words"), [
    (-2.0, -3.0, "stayed negative, a smaller loss"), (-4.0, -3.0, "a larger loss"),
    (1.0, -3.0, "turned positive"), (-1.0, 3.0, "turned negative"),
    (100.2, 100.0, "was little changed")])
def test_directions_of_losses(value: float, prior: float, words: str) -> None:
    assert words in str(pr._direction({"label": "Net income", "value": value, "prior": prior}))


class _Editor:
    def __init__(self, *payloads: Any) -> None:
        self.payloads, self.calls = list(payloads), 0

    async def complete_json(self, *_a: Any, **_k: Any) -> Any:
        self.calls += 1
        return self.payloads.pop(0)


async def test_a_sentence_lost_to_a_figure_is_rewritten_once() -> None:
    editor = _Editor(
        {"synthesis": ["Operating income fell to $9.6M in the newest quarter [F1].",
                       "Net income fell on higher operating costs in the period [F2]."]},
        {"synthesis": ["Operating income fell in the newest quarter against a year ago [F1].",
                       "Something else entirely is true about this company [F2]."]})
    report = await pr.edit(_report(), editor)
    texts = [s["text"] for s in report["sections"][0]["sentences"]]
    assert "Operating income fell in the newest quarter against a year ago." in texts
    assert len(texts) == 2 and editor.calls == 2  # the added label is not a rewrite
    assert report["editor"]["sentences_rewritten"] == 1


def _cat(label: str, text: str) -> dict[str, Any]:
    return {"label": label, "domain": "catalysts", "statement": text}


def test_catalysts_lead_with_events_and_leave_out_amendments() -> None:
    admin = _cat("F1", "Amendment No. 1 on Form 10-Q/A adding Rule 10b5-1 disclosure.")
    fact = _cat("F2", "The company paid for an exclusive distribution agreement.")
    event = _cat("F3", "AffloVest Gen 6 received 510(k) clearance in April 2026.")
    assert pr.catalyst_labels([admin, fact, event]) == ["F3", "F2"]
    assert pr.catalyst_labels([admin]) == ["F1"]


def test_products_and_credit_terms_have_their_own_reads() -> None:
    reads = hr.plan_reads([r.question_key for r in hr.CORE_READS], [])
    catalysts = [r for r in reads if r.question_key == "upcoming_catalysts"]
    assert [r.topics for r in catalysts] == [("guidance",), ("regulatory_status",)]
    assert "510(k)" in catalysts[1].query
    assert "maturity" in next(r for r in reads if r.question_key == "balance_sheet_risk").query


# ── the step, on the ledger ─────────────────────────────────────────────── #


async def _ledger_run(session: Any) -> tuple[Any, dict[str, Any], Any]:
    from app.services.ledger import store as ledger

    run = await ledger.open_run(session, mode="standard")
    finding = await ledger.record_finding(
        session, run, statement=SPLIT, evidence_ids=[str(uuid.uuid4())],
        question_key="business_model")
    gaps = {}
    for key, text in (
        ("split", "No Q3 2026 product-line split (lymphedema vs airway clearance)."),
        ("part", "No lymphedema or airway clearance unit volumes or revenue by region."),
        ("dividend", "No dividend policy is stated."),
        ("discard", "A statement was discarded because lymphedema airway scopes disagree."),
    ):
        gaps[key] = await ledger.record_gap(
            session, run, description=text, question_key="business_model",
            gap_type=ledger.GAP_EVIDENCE_UNAVAILABLE)
    return run, gaps, finding


async def test_an_answered_gap_is_closed_by_naming_its_finding() -> None:
    from app.services.ledger import store as ledger
    from app.services.pipeline import v3_pipeline
    from tests.test_report_reconciliation import session as session_fixture

    agen = session_fixture.__wrapped__()
    session = await agen.__anext__()
    try:
        run, gaps, finding = await _ledger_run(session)
        # G1 split, G2 part, G3 dividend; the discard is not asked about.
        client = _Editor({"answers": [
            {"gap": "G1", "verdict": "answered", "findings": ["F1"]},
            {"gap": "G2", "verdict": "partly", "findings": ["F1"]},
            {"gap": "G3", "verdict": "answered", "findings": ["F1"]}]})
        outcome = SimpleNamespace(gap_reconciliation={
            "gaps": [{"gap_id": str(gaps["split"].id), "status": "still_open"}],
            "counts": {"still_open": 4}}, gap_answers={}, degraded=[])
        await v3_pipeline.gap_answers_step(
            session, run, company=SimpleNamespace(name="Tactile Systems"), outcome=outcome,
            cfg=settings, client=client)
        assert outcome.degraded == []
        assert gaps["split"].status == ledger.GAP_CLOSED
        assert gaps["split"].closed_by_finding_id == finding.id
        assert gaps["part"].status == ledger.GAP_OPEN
        assert gaps["part"].reconciliation_json["gap_status"] == "PARTIALLY_CLOSED"
        assert gaps["dividend"].status == ledger.GAP_OPEN
        # "No dividend policy" has no finding that could answer it: it is not asked.
        assert outcome.gap_answers["open"] == 3 and outcome.gap_answers["asked"] == 2
        assert outcome.gap_answers["verdicts"] == 2
        assert outcome.gap_reconciliation["gaps"][0]["gap_status"] == "CLOSED"
        assert outcome.gap_reconciliation["counts"]["closed"] == 1
    finally:
        await agen.aclose()


async def test_a_failed_check_leaves_the_gaps_open_and_says_so() -> None:
    from app.services.ledger import store as ledger
    from app.services.pipeline import v3_pipeline
    from tests.test_report_reconciliation import session as session_fixture

    agen = session_fixture.__wrapped__()
    session = await agen.__anext__()
    try:
        run, gaps, _finding = await _ledger_run(session)
        outcome = SimpleNamespace(gap_reconciliation={}, gap_answers={}, degraded=[])
        await v3_pipeline.gap_answers_step(
            session, run, company=SimpleNamespace(name="T"), outcome=outcome,
            cfg=settings, client=_Editor())
        assert gaps["split"].status == ledger.GAP_OPEN and len(outcome.degraded) == 1
        off = SimpleNamespace(v3_gap_answers_enabled=False)
        await v3_pipeline.gap_answers_step(
            session, run, company=None, outcome=outcome, cfg=off, client=_Editor())
        assert len(outcome.degraded) == 1
    finally:
        await agen.aclose()
