"""V3.23 (ADR-133) — investor brief: relative valuation, competitors, selection, paragraphs."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

import pytest

from app.services.pipeline import investor_brief as ib
from app.services.pipeline import professional_research as pr
from app.services.valuation import relative as rel

# ── companyfacts fixtures ────────────────────────────────────────────────── #


def _fact(start: str | None, end: str, val: float, form: str, filed: str) -> dict[str, Any]:
    row = {"end": end, "val": val, "form": form, "filed": filed, "accn": f"acc-{form}-{end}"}
    if start:
        row["start"] = start
    return row


def _flow(fy: float, ytd: float, prior_ytd: float, prior_fy: float | None = None) -> list[dict]:
    rows = [
        _fact("2025-01-01", "2025-12-31", fy, "10-K", "2026-02-17"),
        _fact("2026-01-01", "2026-09-30", ytd, "10-Q", "2026-11-02"),
        _fact("2025-01-01", "2025-09-30", prior_ytd, "10-Q", "2026-11-02"),
    ]
    if prior_fy is not None:
        rows.append(_fact("2024-01-01", "2024-12-31", prior_fy, "10-K", "2026-02-17"))
    return rows


def facts(*, revenue=(329.5e6, 252.8e6, 225.9e6, 293.0e6), ebit=(30e6, 25e6, 21.4e6),
          da=(6e6, 5e6, 4.2e6), ni=(19.1e6, 16e6, 11.3e6), ocf=(30e6, 14.9e6, 25.5e6),
          capex=(3e6, 2e6, 1.8e6), include_da=True) -> dict[str, Any]:
    us = {
        "RevenueFromContractWithCustomerExcludingAssessedTax": {"units": {"USD": _flow(*revenue)}},
        "OperatingIncomeLoss": {"units": {"USD": _flow(*ebit)}},
        "NetIncomeLoss": {"units": {"USD": _flow(*ni)}},
        "NetCashProvidedByUsedInOperatingActivities": {"units": {"USD": _flow(*ocf)}},
        "PaymentsToAcquirePropertyPlantAndEquipment": {"units": {"USD": _flow(*capex)}},
    }
    if include_da:
        us["DepreciationDepletionAndAmortization"] = {"units": {"USD": _flow(*da)}}
    return {"cik": 1027838, "facts": {"us-gaap": us}}


CAP = {"amount": 680e6, "price": 28.97, "price_date": "2026-12-18", "shares": 23.47e6,
       "shares_as_of": "2026-10-31"}


# ── relative valuation arithmetic ───────────────────────────────────────── #


def test_trailing_twelve_months_and_ebitda_from_the_same_filings() -> None:
    row = rel.company_row(facts(), name="Tactile", ticker="TCMD", cik="1", role="subject",
                          market_cap=CAP, balance={"total_debt": 0.0, "cash": 75.1e6},
                          debt_tagged=True)
    assert row["revenue_ttm"] == pytest.approx(329.5e6 + 252.8e6 - 225.9e6)
    assert row["ebit_ttm"] == pytest.approx(33.6e6)
    assert row["ebitda_ttm"] == pytest.approx(33.6e6 + 6.8e6)
    assert row["fcf_ttm"] == pytest.approx((30e6 + 14.9e6 - 25.5e6) - 3.2e6)
    assert row["ev"] == pytest.approx(680e6 - 75.1e6)
    assert row["net_debt_basis"] == "tagged"
    assert row["ev_sales"] == pytest.approx(round(row["ev"] / row["revenue_ttm"], 2))
    assert row["pe"] == pytest.approx(round(680e6 / row["net_income_ttm"], 2))
    assert row["revenue_growth_pct"] == pytest.approx(11.9, abs=0.05)
    assert "9 months" in row["revenue_growth_basis"]


def test_no_da_means_no_ebitda_never_ebit_alone() -> None:
    row = rel.company_row(facts(include_da=False), name="X", ticker="X", cik="1",
                          role="peer", market_cap=CAP, balance={"total_debt": 0.0, "cash": 1e6},
                          debt_tagged=True)
    assert row["ebitda_ttm"] is None and row["ev_ebitda"] is None
    assert row["ev_ebit"] is not None


def test_negative_denominator_is_not_meaningful() -> None:
    row = rel.company_row(facts(ebit=(-30e6, -25e6, -20e6), da=(1e6, 1e6, 1e6),
                                ni=(-5e6, -4e6, -3e6)),
                          name="X", ticker="X", cik="1", role="peer", market_cap=CAP,
                          balance={"total_debt": 10e6, "cash": 1e6}, debt_tagged=True)
    assert row["ev_ebit"] is None and row["ev_ebitda"] is None and row["pe"] is None
    assert {"ev_ebit", "ev_ebitda", "pe"} <= set(row["not_meaningful"])


def test_a_filer_with_no_debt_tagged_is_valued_and_flagged() -> None:
    row = rel.company_row(facts(), name="X", ticker="X", cik="1", role="peer", market_cap=CAP,
                          balance={"total_debt": None, "cash": 50e6}, debt_tagged=False)
    assert row["net_debt_basis"] == "no_debt_tagged" and row["ev"] == pytest.approx(630e6)
    assert "no_debt_tagged" in row["flags"]
    # Debt tagged but no usable total: no EV rather than a guess.
    row = rel.company_row(facts(), name="X", ticker="X", cik="1", role="peer", market_cap=CAP,
                          balance={"total_debt": None, "cash": 50e6}, debt_tagged=True)
    assert row["ev"] is None


def _peer(name: str, cap: float, ev_sales: float, *, rev: float = 300e6, **extra: Any) -> dict:
    return {"name": name, "ticker": name, "cik": name, "market_cap": cap, "revenue_ttm": rev,
            "ev_sales": ev_sales, "ev_ebitda": ev_sales * 8, "ev_ebit": None, "ev_fcf": None,
            "pe": None, "revenue_growth_pct": 10.0, "ebitda_margin_pct": 15.0,
            "ebit_margin_pct": 8.0, "price_date": "2026-12-18", "flags": [], **extra}


def test_median_needs_three_comparable_peers_and_excludes_outliers() -> None:
    subject = _peer("S", 700e6, 2.0)
    peers = [_peer("A", 800e6, 3.0), _peer("B", 600e6, 4.0),
             _peer("BIG", 900e9, 9.0, rev=30e9), _peer("C", 500e6, 5.0)]
    block = rel.relative_valuation_block(subject, peers)
    assert block is not None
    big = next(p for p in block["peers"] if p["name"] == "BIG")
    assert {"size_outlier", "conglomerate"} <= set(big["flags"]) and not big["in_median"]
    assert block["medians"]["ev_sales"] == 4.0 and block["medians_n"]["ev_sales"] == 3
    assert block["vs_median_pct"]["ev_sales"] == -50.0
    assert block["medians"]["ev_ebit"] is None  # nobody has it
    two = rel.relative_valuation_block(subject, peers[:2])
    assert two is not None and two["medians"]["ev_sales"] is None


def test_outlier_multiple_kept_out_of_the_median() -> None:
    subject = _peer("S", 700e6, 2.0)
    peers = [_peer("A", 800e6, 3.0), _peer("B", 600e6, 4.0), _peer("C", 500e6, 5.0),
             _peer("D", 500e6, 150.0, flags=["outlier:ev_sales"])]
    block = rel.relative_valuation_block(subject, peers)
    assert block is not None and block["medians"]["ev_sales"] == 4.0


def test_no_subject_market_cap_gives_no_table() -> None:
    assert rel.relative_valuation_block({**_peer("S", 1, 1), "market_cap": None}, []) is None


# ── the figure check and the sentence validator ─────────────────────────── #


def test_figure_check_allows_rounding_of_cited_figures_only() -> None:
    cited = "EV/Sales 1.65x against a peer median of 3.40x; revenue USD 356.4m in 2026"
    assert ib.figure_check("It trades at 1.7x against 3.4x [F901].", cited)
    assert ib.figure_check("Revenue was USD 356m in 2026 [F901].", cited)
    assert not ib.figure_check("It trades at 2.1x [F901].", cited)


def test_validate_sentence_with_figures_and_language() -> None:
    by_label = {"F1": {"label": "F1", "statement": "FY2026 guidance is revenue of $360M-$366M."}}
    ok, _ = pr.validate_sentence(
        "The company expects revenue of $360M-$366M for the year [F1].", by_label,
        figure_check=ib.figure_check)
    assert ok
    ok, reason = pr.validate_sentence(
        "The company expects revenue of $400M for the year [F1].", by_label,
        figure_check=ib.figure_check)
    assert not ok and reason == "figure_not_in_cited_findings"
    ok, reason = pr.validate_sentence(
        "The shares look undervalued against the guidance of $360M [F1].", by_label,
        figure_check=ib.figure_check)
    assert not ok and reason == "prohibited_language"
    # The editor's rule is unchanged without the check.
    ok, reason = pr.validate_sentence(
        "The company expects revenue of $360M-$366M for the year [F1].", by_label)
    assert not ok and reason == "states_a_figure"


# ── competitors ──────────────────────────────────────────────────────────── #

TCMD_ITEM1 = (
    "Item 1. Business Overview We are a medical technology company. " + "x " * 600
    + "customers. Competition The pneumatic compression pump market is composed of a number "
    "of manufacturers. Our most significant manufacturing competitors are Bio Compression "
    "Systems, Inc. and Lympha Press USA. Manufacturing companies compete for sales primarily "
    "based on product features and service. Competitors within the airway clearance market "
    "consist of Electromed, Inc. and others. Government Regulation Our products are devices.")


def test_competition_passage_found_after_its_heading() -> None:
    passage = ib.competition_passage(TCMD_ITEM1)
    assert passage is not None and passage.startswith("Competition The pneumatic")
    assert "Electromed, Inc." in passage


def test_competition_passage_none_without_competition() -> None:
    assert ib.competition_passage("Item 1. Business We sell devices. " * 50) is None


def _listing(name: str, ticker: str, cik: str) -> Any:
    return SimpleNamespace(name=name, ticker=ticker, cik=cik, mic="Nasdaq")


LISTINGS = [_listing("ELECTROMED, INC.", "ELMD", "1488917"),
            _listing("TACTILE SYSTEMS TECHNOLOGY INC", "TCMD", "1027838"),
            _listing("CrowdStrike Holdings, Inc.", "CRWD", "1535527")]


def test_resolve_by_name_and_by_ticker() -> None:
    assert ib._resolve("Electromed, Inc.", None, LISTINGS).ticker == "ELMD"  # noqa: SLF001
    assert ib._resolve("CrowdStrike", "CRWD", LISTINGS).ticker == "CRWD"  # noqa: SLF001
    assert ib._resolve("Lympha Press USA", None, LISTINGS) is None  # noqa: SLF001


class StubClient:
    """Answers each call with the next payload; records the prompts."""

    def __init__(self, *payloads: dict[str, Any]) -> None:
        self.payloads = list(payloads)
        self.calls: list[str] = []

    async def complete_json(self, system: str, user: str, **_: Any) -> dict[str, Any]:
        self.calls.append(user)
        return self.payloads.pop(0) if self.payloads else {}


def test_competitor_set_keeps_verbatim_listed_names_and_verified_recall(monkeypatch) -> None:
    async def fake_item1(cik, **_):
        return TCMD_ITEM1, "https://www.sec.gov/Archives/edgar/data/1027838/x.htm"

    async def fake_load(*_a, **_k):
        return LISTINGS + [_listing("InMode Ltd.", "INMD", "1742692"),
                           _listing("Veeva Systems Inc", "VEEV", "1393052")]

    sics = {"1488917": "3841", "1742692": "3845", "1393052": "7372", "1535527": "7372"}

    async def fake_submissions(cik, **_):
        return {"sic": sics.get(str(int(cik))), "sicDescription": "x"}

    from app.services.discovery import directories

    monkeypatch.setattr(ib, "item1_text", fake_item1)
    monkeypatch.setattr(ib, "submissions", fake_submissions)
    monkeypatch.setattr(directories, "load", fake_load)
    client = StubClient(
        {"names": ["Bio Compression Systems, Inc.", "Lympha Press USA", "Electromed, Inc.",
                   "Medtronic"]},
        {"competitors": [{"name": "InMode", "ticker": "INMD"},
                         {"name": "Veeva Systems", "ticker": "VEEV"},
                         {"name": "Not Real Corp", "ticker": "NRC"}]})
    steps: list[dict] = []
    cfg = SimpleNamespace(v3_competitor_recall_enabled=True)
    out = asyncio.run(ib.competitor_set(
        subject={"name": "Tactile Systems Technology Inc", "ticker": "TCMD", "cik": "1027838"},
        profile={"sic_code": "3841", "sic_title": "Surgical"}, cfg=cfg, client=client,
        steps=steps))
    names = {r["ticker"]: r["origin"] for r in out["rows"]}
    assert names == {"ELMD": "issuer_named", "INMD": "model_recall_verified"}
    reasons = {e["name"]: e["reason"] for e in out["excluded"]}
    assert "not written in the passage" in reasons["Medtronic"]
    assert "SEC's list" in reasons["Lympha Press USA"]
    assert "not in the company's group" in reasons["Veeva Systems Inc"]
    assert "Not Real Corp" in reasons


# ── selection of catalysts and risks ─────────────────────────────────────── #


def _report(catalysts: list[dict], risks: list[dict], bear: list[str] | None = None) -> dict:
    return {
        "subject": {"name": "Tactile Systems Technology Inc", "ticker": "TCMD"},
        "sections": [
            {"key": "growth_and_catalysts", "findings": catalysts},
            {"key": "risks_and_counter_thesis", "findings": risks},
            {"key": "what_would_change_the_thesis",
             "catalyst_labels": [f["label"] for f in catalysts]},
        ],
        "self_critique": {"bear_case": [{"label": x} for x in bear or []]},
    }


TCMD_CATALYSTS = [
    {"label": "F33", "domain": "catalysts", "statement": (
        "Tactile's FY2026 guidance is total revenue of $360M-$366M (~9-11% growth vs $329.5M "
        "in 2025) and Adjusted EBITDA of $50M-$52M, raised from $49M-$51M.")},
    {"label": "F35", "domain": "catalysts", "statement": (
        "At September 30, 2026, $12.5M of the company's $25.0M share repurchase program "
        "remained available; the program expires November 3, 2027.")},
    {"label": "F36", "domain": "catalysts", "statement": (
        "Tactile Systems guided FY2026 total revenue of $360-366 million, ~9%-11% growth "
        "year-over-year, versus total revenue of $329.5 million in 2025.")},
]
RPD_CATALYSTS = [
    {"label": "F16", "domain": "catalysts", "statement": (
        "Rapid7's Q3 2026 results release reported ARR of $820 million and total revenue of "
        "$212 million.")},
    {"label": "F17", "domain": "catalysts", "statement": (
        "Same release: product subscriptions revenue $206 million; operating cash flow $30.1 "
        "million; free cash flow $26.5 million.")},
    {"label": "F18", "domain": "catalysts", "statement": (
        "Inducement PSUs tied to managed MDR and SIEM ARR goals have two measurement and "
        "vesting dates through March 31, 2029.")},
    {"label": "F19", "domain": "catalysts", "statement": (
        "Rapid7 lists a restructuring plan and development of an AI-first service model as "
        "forward-looking items.")},
]


def test_selection_drops_duplicates_reported_results_and_pay_schedules() -> None:
    tcmd = ib.select_items(_report(TCMD_CATALYSTS, []))
    assert tcmd["catalysts"] == ["F33", "F35"]
    assert {"label": "F36", "reason": "repeats F33"} in tcmd["dropped"]
    rpd = ib.select_items(_report(RPD_CATALYSTS, []))
    assert rpd["catalysts"] == ["F19"]
    dropped = {d["label"]: d["reason"] for d in rpd["dropped"]}
    assert "reported result" in dropped["F16"] and "reported result" in dropped["F17"]
    assert "compensation" in dropped["F18"]


def test_risks_with_figures_first_and_boilerplate_last() -> None:
    risks = [
        {"label": "F75", "statement": "FY2025 10-K groups its risks under government "
         "regulation headings, quantifying no exposure in the summary."},
        {"label": "F74", "statement": "Acquisitions may not be integrated successfully."},
        {"label": "F80", "statement": "Medicare accounted for 32% of revenue in FY2025."},
    ]
    out = ib.select_items(_report([], risks, bear=["F75", "F74", "F80"]))
    # Two specific risks are held, so the generic heading is left out altogether.
    assert out["risks"] == ["F80", "F74"]
    assert {"label": "F75", "reason": "a generic risk-factor statement"} in out["dropped"]


def test_issuer_risks_before_third_party_statements() -> None:
    risks = [
        {"label": "F76", "statement": "[estimate by deloitte.com] Deloitte cites CBO projecting "
         "ACA enrollment falling from 22.4 million to 13.1 million."},
        {"label": "F74", "statement": "Acquisitions may not be integrated and can carry "
         "goodwill that later requires impairment."},
        {"label": "F75", "statement": "The 10-K groups its risks under regulation headings."},
    ]
    out = ib.select_items(_report([], risks, bear=["F76", "F74", "F75"]))
    assert out["risks"] == ["F74", "F76"]


def test_boilerplate_risk_kept_when_little_else_is_held() -> None:
    risks = [{"label": "F75", "statement": "The 10-K groups its risks under regulation "
              "headings."},
             {"label": "F74", "statement": "Acquisitions may not be integrated."}]
    out = ib.select_items(_report([], risks, bear=["F75", "F74"]))
    assert out["risks"] == ["F74", "F75"]


def test_sentence_split_keeps_company_suffixes_and_display_names() -> None:
    parts = ib.split_sentences("It competes with Qualys, Inc. and Tenable Holdings, Inc. [F1]. "
                               "Growth slowed [F2].")
    assert len(parts) == 2 and parts[0].endswith("[F1].")
    assert ib.display_name("BECTON DICKINSON & CO") == "Becton Dickinson & Co"
    assert ib.display_name("Rapid7, Inc.") == "Rapid7, Inc."


# ── paragraphs ───────────────────────────────────────────────────────────── #

POOL = [{"label": "F33", "statement": TCMD_CATALYSTS[0]["statement"]},
        {"label": "F35", "statement": TCMD_CATALYSTS[1]["statement"]}]


def test_paragraph_keeps_checked_sentences_and_strips_labels_from_text() -> None:
    client = StubClient({"sentences": [
        "Tactile raised its FY2026 guidance to revenue of $360M-$366M [F33].",
        "With $12.5M of its buyback still available until November 3, 2027, it can keep "
        "returning cash [F35].",
        "The stock is cheap at these levels [F33].",
        "The company says revenue will reach $500M this coming year [F33].",
    ]})
    steps: list[dict] = []
    out = asyncio.run(ib.write_paragraph("catalysts", POOL, client=client,
                                         subject={"name": "Tactile", "ticker": "TCMD"},
                                         steps=steps))
    assert out is not None and out["author"] == ib.AUTHOR_MODEL
    assert len(out["sentences"]) == 2 and "[F" not in out["text"]
    assert {r["reason"] for r in out["refused"]} == {"prohibited_language",
                                                     "figure_not_in_cited_findings"}
    assert steps[0]["kept"] == 2 and steps[0]["refused"] == 2


def test_paragraph_drops_repeated_sentences_and_double_stops() -> None:
    repeated = ("The company says its FY2026 guidance projects revenue of $360M-$366M for "
                "the year [F33].")
    client = StubClient({"sentences": [
        repeated,
        "With $12.5M of its repurchase program still available, it may keep retiring shares of "
        "Tactile Systems, Inc. [F35].",
        repeated.replace("projects", "sets out"),
    ]})
    out = asyncio.run(ib.write_paragraph("catalysts", POOL, client=client,
                                         subject={"name": "Tactile", "ticker": "TCMD"},
                                         steps=[]))
    assert out is not None and len(out["sentences"]) == 2
    assert ".." not in out["text"]


def test_paragraph_with_too_few_kept_sentences_is_none() -> None:
    client = StubClient({"sentences": ["Shares are cheap [F33]."]}, {"sentences": []})
    out = asyncio.run(ib.write_paragraph("catalysts", POOL, client=client,
                                         subject={"name": "T"}, steps=[]))
    assert out is None


def test_platform_facts_and_deterministic_fallbacks() -> None:
    subject = {**_peer("Tactile", 680e6, 1.7), "price_date": "2026-12-18", "ev": 605e6,
               "period_end": "2026-09-30", "revenue_growth_basis": "9 months"}
    block = rel.relative_valuation_block(subject, [_peer("A", 800e6, 3.0),
                                                   _peer("B", 600e6, 4.0),
                                                   _peer("C", 500e6, 5.0)])
    assert block is not None
    block["state"] = "computed"
    profile = {"name": "Tactile", "city": "Minneapolis", "state_or_country": "MN",
               "country": "United States", "sic_title": "Surgical & Medical Instruments",
               "sic_code": "3841", "source_url": "https://data.sec.gov/submissions/x.json"}
    comps = {"rows": [{"name": "Electromed", "ticker": "ELMD", "origin": "issuer_named"}]}
    facts_ = ib.platform_facts(profile=profile, competitors=comps, valuation=block)
    assert facts_[0]["label"] == "F901" and "Minneapolis" in facts_[0]["statement"]
    company = ib.deterministic_company(profile, block, comps, facts_)
    assert company is not None and "Minneapolis" in company["text"]
    assert "[F" not in company["text"] and company["sentences"][0]["labels"] == ["F901"]
    val = ib.deterministic_valuation(block, facts_)
    assert val is not None and "EV/Sales 1.7x against a peer median of 4.0x" in val["text"]
    # Every deterministic sentence passes the same figure check against its facts.
    by_label = {f["label"]: f for f in facts_}
    for s in val["sentences"]:
        ok, reason = pr.validate_sentence(s["text"], by_label, figure_check=ib.figure_check)
        assert ok, reason


def test_screen_removes_a_paragraph_with_a_rating() -> None:
    block = {"narratives": {"catalysts": {"text": "Strong buy.", "sentences": []},
                            "risks": {"text": "A risk.", "sentences": []}},
             "facts": [{"label": "F901", "text": "BUY rating from a broker"}],
             "competitors": {"passage": "We compete."}}
    out = ib.screen_block(block)
    assert out["narratives"]["catalysts"] is None and out["narratives"]["risks"] is not None
    assert out["facts"] == [] and "narratives.catalysts" in out["screened_out"]


def test_every_flag_off_means_no_block() -> None:
    cfg = SimpleNamespace(v3_competitor_set_enabled=False, v3_relative_valuation_enabled=False,
                          v3_brief_narrative_enabled=False)
    assert asyncio.run(ib.build_investor_brief({}, subject={}, cfg=cfg, client=None)) is None


def test_is_building_expires() -> None:
    from datetime import datetime, timedelta, timezone

    now = datetime.now(timezone.utc)
    assert ib.is_building({"state": "building", "requested_at": now.isoformat()}, now)
    old = (now - timedelta(minutes=30)).isoformat()
    assert not ib.is_building({"state": "building", "requested_at": old}, now)
    assert not ib.is_building({"state": "ready"}, now)


# ── the admin route ─────────────────────────────────────────────────────── #


class _Report:
    def __init__(self, summary: dict | None) -> None:
        self.source_summary_json = summary


class _Db:
    def __init__(self, report: Any) -> None:
        self.report, self.commits = report, 0

    async def get(self, _model: Any, _id: Any) -> Any:
        return self.report

    async def commit(self) -> None:
        self.commits += 1


def _client(report: Any, monkeypatch: pytest.MonkeyPatch) -> Any:
    from fastapi.testclient import TestClient

    from app.api.v1.watchlists import require_admin
    from app.db.session import get_db
    from app.main import app

    calls: list[Any] = []

    async def fake_rebuild(report_id: Any, **_: Any) -> str:
        calls.append(report_id)
        return "ready"

    monkeypatch.setattr(ib, "rebuild_brief_for_report", fake_rebuild)
    monkeypatch.setattr("sqlalchemy.orm.attributes.flag_modified", lambda *_a, **_k: None)
    db = _Db(report)

    async def _db() -> Any:
        yield db

    app.dependency_overrides[get_db] = _db
    app.dependency_overrides[require_admin] = lambda: "admin-hash"
    client = TestClient(app)
    client.calls, client.db = calls, db  # type: ignore[attr-defined]
    return client


@pytest.fixture(autouse=True)
def _clear_overrides():
    yield
    from app.main import app

    app.dependency_overrides.clear()


URL = "/api/v1/admin/reports/9443130f-4058-475a-8a89-faffdef2f552/rebuild-brief"


def test_rebuild_route_queues_and_marks_building(monkeypatch) -> None:
    report = _Report({"v3_research": {"professional_research": {"sections": []}}})
    client = _client(report, monkeypatch)
    resp = client.post(URL)
    assert resp.status_code == 202 and resp.json()["state"] == "queued"
    block = report.source_summary_json["v3_research"]["professional_research"]["investor_brief"]
    assert block["state"] == "building" and client.calls
    # A second click while it builds is refused.
    assert client.post(URL).status_code == 409


def test_rebuild_route_404_and_422(monkeypatch) -> None:
    assert _client(None, monkeypatch).post(URL).status_code == 404
    assert _client(_Report({"v3_research": {}}), monkeypatch).post(URL).status_code == 422


def test_rebuild_route_requires_an_admin() -> None:
    from fastapi.testclient import TestClient

    from app.main import app

    assert TestClient(app).post(URL).status_code in (401, 403)
