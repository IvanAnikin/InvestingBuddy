"""The dynamic discovery stage: leads → verified issuers → screening → eligibility. V3.19.4.

Runs once per intent-driven thesis run, BEFORE the per-ticker signal scan, and replaces the
run's universe with the eligible, ranked, bounded shortlist. Everything it looked at —
every lead, every rejection with its reason, every excluded company with the constraint it
failed — is persisted on the run (``universe_json["dynamic"]``): rejected companies are
learning data (CLAUDE.md rule 8), and "why is this company here?" must be answerable for
every candidate.

Sources of leads, all treated alike downstream:
* the curated registry (T3 reference data already on record — ``platform_registry``);
* companies the platform already holds whose classification matches the intent;
* external discovery (``discovery.leads``), verified by ``discovery.identity``.

Nothing here writes a ``companies`` row. Only the returned candidates reach
``ensure_company``, in the existing scan (spec §5.3 lifecycle).
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from app.services.discovery import constraints as cons
from app.services.discovery.fx import usd_rate
from app.services.discovery.identity import (
    IDENTITY_REJECTED,
    REJECT_ABOVE_SIZE,
    REJECT_BUDGET,
    REJECT_DUPLICATE,
    REJECT_NO_LISTING_EVIDENCE,
    ROLE_UNLINKED,
    IdentityOutcome,
    dedup_key,
    normalise_venue,
    normalised_name,
    observed_securities,
    platform_identity,
    verify_identity,
)
from app.services.discovery.intent import HARD, DiscoveryIntent
from app.services.discovery.leads import CompanyLead, _bounded, discover_leads
from app.services.discovery.screening import ScreeningResult, screen_issuers
from app.services.exchange_registry import country_for_exchange, region_for_country

logger = logging.getLogger(__name__)

STAGE_KEY = "dynamic"
HARD_MAX_VERIFIED = 40
DEFAULT_MAX_VERIFIED = 30
DEFAULT_MAX_CANDIDATES = 10
_HELD_COMPANY_SCAN = 500
#: Web-search states in which live search ran (so recall must be corroborated).
_LIVE_SEARCH_STATES = ("ok", "web_search_degraded")


@dataclass
class CandidateRecord:
    """Everything the run knows about one screened issuer — the ``v319`` payload."""

    identity: IdentityOutcome
    results: list[cons.ConstraintResult]
    eligibility: cons.Eligibility
    screening: ScreeningResult | None
    provenance: dict[str, Any]
    registry_item: dict[str, Any] | None = None
    #: Open-web W6b: ``v3_web`` — search provenance + admission (A1–A4). ``None`` with the
    #: web flag off, so the persisted ``v319`` payload is byte-identical to V3.19.
    web: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        verified = cons.verified_attributes(self.results)
        provenance = dict(self.provenance)
        # The lead's own reason was written against the user's brief ("a fast-growing
        # small-cap jeweller"); it is shown only if it attributes nothing unverified.
        why = provenance.get("why")
        if why:
            from app.services.discovery.attribute_guard import (
                CandidateAttributes,
                check_sentence,
            )

            own = CandidateAttributes([{"ticker": self.identity.ticker,
                                        "verified_attributes": verified}])
            reason = check_sentence(str(why), own, own.all[0])
            if reason:
                provenance["why"] = None
                provenance["why_withheld"] = reason
        payload: dict[str, Any] = {
            "schema": "discovery_candidate/1",
            "identity": self.identity.identity_record(),
            "provenance": provenance,
            "constraint_results": [r.to_dict() for r in self.results],
            "verified_attributes": verified,
            "unknown_constraints": [
                r.key for r in self.results if r.status == cons.UNKNOWN
            ],
            "failed_constraints": [r.key for r in self.results if r.status == cons.FAIL],
            "eligibility": self.eligibility.to_dict(),
            "screening": self.screening.to_dict() if self.screening else {"status": "not_screened"},
        }
        if self.web is not None:
            payload["v3_web"] = self.web
        return payload


@dataclass
class StageResult:
    candidates: list[CandidateRecord] = field(default_factory=list)  # returned, ranked
    excluded: list[CandidateRecord] = field(default_factory=list)
    rejected: list[IdentityOutcome] = field(default_factory=list)
    queries: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    funnel: dict[str, int] = field(default_factory=dict)
    consumption: Any = None
    external_available: bool = False
    elapsed_seconds: float = 0.0
    #: Open-web W6b: the run-level web summary (state, counts, families, cost units) and
    #: the ``eligible_unverified(theme)`` leads shown as "also surfaced". ``None`` / empty
    #: with the flag off.
    web: dict[str, Any] | None = None
    also_surfaced: list[CandidateRecord] = field(default_factory=list)
    #: V3.20 D1 — issuers that met every other hard requirement but whose market cap
    #: could not be verified. Shown as "size unverified", never shortlisted.
    size_unverified: list[CandidateRecord] = field(default_factory=list)
    #: V3.20 slice 6.4 — names held back by the novelty gate (researched recently, no
    #: change event since), each with its decision; and names the diversity quota moved
    #: behind the others. Both empty unless the gate / quota acted.
    novelty_held: list[CandidateRecord] = field(default_factory=list)
    novelty_decisions: dict[str, dict[str, Any]] = field(default_factory=dict)
    diversity_moved: list[CandidateRecord] = field(default_factory=list)
    #: Where this run's leads could come from and whether each source actually ran: web
    #: search (provider + executed queries), model recall, the registries, and the
    #: screening investigation. ``external_discovery`` is the union, so "unavailable" is
    #: said only when NO source beyond the registries ran. Web-on runs only.
    lead_sources: dict[str, Any] | None = None
    #: V3.21.6 — what the press-lead source did (``trade_press.leads``); ``None`` when it
    #: did not apply, so every other run persists the same shape.
    trade_press: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        out = self._base_dict()
        if self.web is not None:
            out["web"] = self.web
            out["also_surfaced"] = [c.to_dict() for c in self.also_surfaced][:40]
            if self.lead_sources is not None:
                out["lead_sources"] = self.lead_sources
            # Every rejected lead says which source named it, so a model's suggestion is
            # never shown as a web-search find (and a registry duplicate as neither).
            for row, outcome in zip(out["rejected_leads"], self.rejected):
                row["origin"] = lead_origin(outcome.lead)
        return out

    def _base_dict(self) -> dict[str, Any]:
        out = self._v319_base_dict()
        if self.size_unverified:
            # V3.20 D1 — only present when a size mandate left names unverified, so a
            # run without one persists exactly the V3.19 shape.
            out["size_unverified"] = [c.to_dict() for c in self.size_unverified][:40]
        if self.trade_press is not None:
            out["trade_press_leads"] = dict(self.trade_press)
        if self.novelty_held or self.diversity_moved:
            # V3.20 slice 6.4 — only when the gate or the quota acted.
            from app.services.discovery.novelty import issuer_key

            held = []
            for c in self.novelty_held[:40]:
                row = c.to_dict()
                key = issuer_key(c.identity.exchange, c.identity.ticker) or ""
                row["novelty"] = self.novelty_decisions.get(key)
                held.append(row)
            out["anti_convergence"] = {
                "novelty_held": held,
                "diversity_moved": [
                    {"exchange": c.identity.exchange, "ticker": c.identity.ticker,
                     "cell": _record_cell(c)} for c in self.diversity_moved[:40]],
            }
        return out

    def _v319_base_dict(self) -> dict[str, Any]:
        return {
            "schema": "discovery_dynamic_stage/1",
            "status": "completed",
            "external_discovery": "available" if self.external_available else "unavailable",
            "funnel": dict(self.funnel),
            "queries": self.queries,
            "excluded": [c.to_dict() for c in self.excluded],
            "rejected_leads": [
                {
                    "name": _safe_text(r.lead.name, 200),
                    "ticker": r.lead.ticker,
                    "exchange_raw": r.lead.exchange_raw,
                    "exchange": r.exchange,
                    "source": r.lead.source,
                    "listing_source_url": r.lead.listing_source_url,
                    "why": _safe_text(r.lead.why, 200),
                    "rejection_reason": r.rejection_reason,
                    "detail": r.detail,
                    **({"discovery_mode": r.lead.discovery_mode,
                        "admission": (r.lead.web or {}).get("admission")}
                       if r.lead.web else {}),
                }
                for r in self.rejected
            ][:120],
            "warnings": self.warnings[:40],
            "elapsed_seconds": round(self.elapsed_seconds, 1),
        }


def lead_origin(lead: CompanyLead) -> str:
    """``web_search`` | ``model_recall`` | ``trade_press`` | ``curated_registry`` |
    ``platform_registry``."""
    if lead.discovery_mode == "search":
        return "web_search"
    if lead.discovery_mode == "model_recall":
        return "model_recall"
    if lead.discovery_mode == "trade_press":
        return "trade_press"
    return str(lead.source or "unknown")


def _registry_leads(run_universe: dict[str, Any] | None) -> list[CompanyLead]:
    items = ((run_universe or {}).get("items")) or []
    leads = []
    for item in items:
        if not item.get("ticker"):
            continue
        leads.append(
            CompanyLead(
                name=str(item.get("company_name") or item.get("ticker")),
                ticker=str(item.get("ticker")),
                exchange_raw=str(item.get("exchange") or ""),
                country=item.get("country"),
                listing_source_url=None,
                evidence_url=None,
                why=item.get("relevance_reason"),
                source="curated_registry",
                registry_item=dict(item),
            )
        )
    return leads


async def _held_companies(session: Any) -> list[Any]:
    from sqlalchemy import select

    from app.models.company import Company

    try:
        async with session.begin_nested():
            rows = (await session.execute(select(Company).limit(_HELD_COMPANY_SCAN))).scalars()
            return list(rows)
    except Exception:  # noqa: BLE001 - the held registry is an optional source
        return []


def _held_leads(held: list[Any], intent: DiscoveryIntent) -> list[CompanyLead]:
    """Companies the platform already holds whose CLASSIFICATION matches the intent.

    The theme recorded is the one whose OWN industry list names the company's industry —
    never simply the intent's first theme — so a held company's industry PASS rests on its
    stored classification, not on a label this function wrote.
    """
    from app.services.market_thesis_parser import _THEME_TABLE
    from app.services.sector_taxonomy import normalize_industry

    if not intent.themes:
        return []
    out = []
    for company in held:
        industry = getattr(company, "industry", None)
        canonical = normalize_industry(industry) or industry
        theme = next(
            (t for t in intent.themes
             if canonical and canonical in (_THEME_TABLE.get(t, {}).get("industries") or [])),
            None,
        )
        if theme is None:
            continue
        out.append(
            CompanyLead(
                name=str(company.name or company.ticker),
                ticker=company.ticker,
                exchange_raw=company.exchange,
                country=getattr(company, "country", None),
                listing_source_url=None,
                evidence_url=None,
                why=f"held company classified {industry}",
                source="platform_registry",
                registry_item={
                    "ticker": company.ticker, "exchange": company.exchange,
                    "company_name": company.name, "industry": industry,
                    "sector": getattr(company, "sector", None),
                    "country": getattr(company, "country", None),
                    "theme": theme,
                    "universe_source": "platform_company_registry",
                    "source_tier": "T3_curated_reference_list",
                },
            )
        )
    return out[:20]


def _registry_match(lead: CompanyLead, intent: DiscoveryIntent) -> dict[str, Any] | None:
    """A curated/held classification naming a requested theme — T3 reference data."""
    item = lead.registry_item or {}
    theme = item.get("theme")
    if lead.source in ("curated_registry", "platform_registry") and theme in intent.themes:
        return {"theme": theme, "industry": item.get("industry"),
                "source": item.get("universe_source") or lead.source,
                "tier": item.get("source_tier") or "T3_curated_reference_list"}
    return None


def _sic_classification(lead: CompanyLead) -> dict[str, Any] | None:
    """ADR-129 — the SEC's industry code for a recalled lead, as a classification."""
    sic = (lead.web or {}).get("sec_sic") if lead.discovery_mode == "model_recall" else None
    if not sic:
        return None
    return {"theme": sic["term"], "industry": f"SIC {sic['code']} {sic['description']}".strip(),
            "source": "the SEC's industry code (SIC)", "tier": "T2_regulator_or_gov"}


async def _registrant_sic(
    identity: IdentityOutcome, intent: DiscoveryIntent, *, cfg: Any, fetcher: Any,
) -> dict[str, Any] | None:
    """ADR-130 — the SEC industry code of a non-search US filer as a classification, when
    the segment has a code table (``sec_business.SIC_SEGMENTS``). Never raises.

    A search lead is excluded: its theme is A3's to establish from fetched passages."""
    if cfg is None:
        from app.core.config import settings as cfg  # noqa: PLW0127
    if (identity.lead.discovery_mode == "search"
            or not getattr(cfg, "v3_discovery_recall_sic_enabled", False)):
        return None
    from app.services.discovery import sec_business as sb
    from app.services.discovery.screening import _terms

    terms = list(_terms(intent))
    if not any(words.search(t) for t in terms for words, _codes in sb.SIC_SEGMENTS):
        return None  # no request for an SEC read the answer could not use
    cik = sb.issuer_cik(identity)
    if cik is None:
        return None
    try:
        if sb.sic_of(cik) is None:
            await sb.sec_business_section(cik, cfg=cfg, fetcher=fetcher)
        sic = sb.sic_of(cik)
    except Exception:  # noqa: BLE001 - no code is no classification
        return None
    term = sb.sic_match(terms, sic)
    if term is None or sic is None:
        return None
    return {"theme": term, "industry": f"SIC {sic[0]} {sic[1]}".strip(),
            "source": "the SEC's industry code (SIC)", "tier": "T2_regulator_or_gov"}


_PRIMARY_DOCUMENT_TIERS = ("T1_primary_filing", "T1_primary_company_source",
                           "T2_regulator_or_gov")


async def growth_from_held_facts(session: Any, company_id: Any) -> list[cons.GrowthObservation]:
    """Revenue growth from the company's OWN primary documents the platform already read.

    Validated, active, group-scope ANNUAL revenue facts (``extracted_facts``) for two
    consecutive fiscal years in one currency and scale → a revenue-pair growth
    observation, sourced to the issuer's filing. Never raises; [] when there is no pair.
    """
    if not company_id:
        return []
    try:
        from sqlalchemy import select

        from app.models.extracted_document import ExtractedDocument, ExtractedFact
        from app.services.sources.company_documents import company_documents_clause
        from app.services.sources.fact_scope import SCOPE_TYPE_GROUP
        from app.services.sources.financial_period import (
            PERIOD_TYPE_ANNUAL,
            PERIOD_TYPE_SPLIT_YEAR,
            parse_period,
        )

        async with session.begin_nested():
            rows = (
                await session.execute(
                    select(ExtractedFact, ExtractedDocument.canonical_url,
                           ExtractedDocument.source_tier)
                    .join(ExtractedDocument,
                          ExtractedFact.extracted_document_id == ExtractedDocument.id)
                    .where(company_documents_clause(company_id),
                           ExtractedFact.label == "revenue",
                           ExtractedFact.is_active.is_(True),
                           ExtractedFact.validation_status == "validated",
                           ExtractedDocument.source_tier.in_(_PRIMARY_DOCUMENT_TIERS))
                    .order_by(ExtractedFact.created_at.desc())
                    .limit(200)
                )
            ).all()
    except Exception:  # noqa: BLE001 - a held company's facts are an optional source
        return []
    # Keyed by (document, period type, year). A pair is taken from ONE document — an
    # annual report prints the year and its comparative side by side — so two documents
    # about different issuers can never be spliced into one growth figure. An annual year
    # pairs only with an annual year, a split fiscal year ("2024/25") only with a split.
    by_doc: dict[Any, dict[tuple[str, int], tuple[float, str, str, str | None, str | None,
                                                  str]]] = {}
    for fact, url, tier in rows:
        if fact.scope_type != SCOPE_TYPE_GROUP or fact.value_numeric is None:
            continue
        period = parse_period(fact.period)
        if (period.period_type not in (PERIOD_TYPE_ANNUAL, PERIOD_TYPE_SPLIT_YEAR)
                or period.year is None or not fact.currency):
            continue
        # Newest extraction wins per period (rows are newest-first).
        by_doc.setdefault(fact.extracted_document_id, {}).setdefault(
            (period.period_type, period.year),
            (float(fact.value_numeric), fact.currency, fact.scale or "", url, tier,
             fact.period or ""))
    best: tuple[tuple, tuple] | None = None
    for by_year in by_doc.values():
        # The newest period in this document that HAS a same-type, same-currency,
        # same-scale predecessor.
        for latest in sorted(by_year, key=lambda key: key[1], reverse=True):
            prior = by_year.get((latest[0], latest[1] - 1))
            current = by_year[latest]
            if prior is not None and prior[1:3] == current[1:3]:
                if best is None or latest[1] > best[0][1]:
                    best = ((latest[0], latest[1]), (current, prior))
                break
    if best is None:
        return []
    current, prior = best[1]
    observation = cons.growth_from_revenue_pair(
        current[0], prior[0], period=current[5], base_period=prior[5],
        source_url=current[3], source_tier=current[4], verified=True,
    )
    return [observation] if observation is not None else []


async def _sec_growth(identity: IdentityOutcome, *, cfg: Any, fetcher: Any) -> list[Any]:
    """A US filer's newest revenue growth (10-Q year to date, else annual) from its XBRL."""
    row = identity.directory_listing or {}
    if row.get("directory") != "sec" or not _sec_growth_enabled(cfg):
        return []
    from app.services.discovery.directories import sec_revenue_growth

    observation = await sec_revenue_growth(row.get("cik"), cfg=cfg, fetcher=fetcher)
    return [observation] if observation is not None else []


def _sec_growth_enabled(cfg: Any) -> bool:
    if cfg is None:
        from app.core.config import settings as cfg  # noqa: PLW0127
    return bool(getattr(cfg, "v3_discovery_sec_revenue_growth_enabled", False))


def _shares_x_price_enabled(cfg: Any) -> bool:
    if cfg is None:
        from app.core.config import settings as cfg  # noqa: PLW0127
    return bool(getattr(cfg, "v3_discovery_shares_x_price_enabled", False))


async def _official_cap(identity: IdentityOutcome, *, cfg: Any, fetcher: Any):
    """The exchange's own market capitalisation for this listing, when it publishes one."""
    row = identity.directory_listing
    if not row:
        return None
    from app.services.discovery.directories import DirectoryListing, official_market_cap

    try:
        listing = DirectoryListing(**row)
        amount, currency, url, basis = await official_market_cap(listing, cfg=cfg,
                                                                 fetcher=fetcher)
    except Exception:  # noqa: BLE001 - an official figure that cannot be read is absent
        return None
    if (not amount or not currency) and listing.directory == "sec":
        from app.services.discovery.directories import sec_public_float, sec_shares_x_price

        if _shares_x_price_enabled(cfg):
            # An actual figure first: the float floor can prove only "above a band".
            figure, _basis = await sec_shares_x_price(listing.cik, listing.ticker, cfg=cfg,
                                                      fetcher=fetcher)
            if figure is not None:
                return cons.MarketCapObservation(
                    amount=figure.amount, currency="USD", as_of=figure.price_date,
                    as_of_basis="stated", source_url=figure.shares_url,
                    source_tier=listing.tier, verified=True,
                    method=cons.SHARES_X_PRICE_METHOD, components=figure.components(),
                )
        floor = await sec_public_float(listing.cik, cfg=cfg, fetcher=fetcher)
        if floor is None:
            return None
        return cons.MarketCapObservation(
            amount=floor[0], currency="USD", as_of=floor[1], as_of_basis="stated",
            source_url=floor[2], source_tier=listing.tier, verified=True,
            method=cons.FLOAT_FLOOR_METHOD,
        )
    if not amount or not currency:
        return None
    return cons.MarketCapObservation(
        amount=amount, currency=currency, as_of=listing.as_of, as_of_basis="fetch_date",
        source_url=url, source_tier=listing.tier, verified=True,
        method="exchange_directory" if "published" in basis else "admitted_shares_x_price",
    )


async def evaluate(
    identity: IdentityOutcome,
    screening: ScreeningResult | None,
    intent: DiscoveryIntent,
    *,
    cfg: Any,
    fx_fetcher: Any = None,
    session: Any = None,
) -> tuple[list[cons.ConstraintResult], cons.Eligibility]:
    """Constraint results + eligibility for one issuer. Deterministic given its inputs."""
    results = [cons.verify_listing(identity.identity_record())]
    listing_source = identity.listing_source
    # ADR-061 — the issuer's domicile (an ordinary-share ISIN, the regulator's record) and
    # headquarters are its geography, each its own observation; the venue is not.
    screened_hq = screening.hq_country if screening else None
    results.append(
        cons.verify_geography(
            intent.geography,
            listing_country=identity.listing_country,
            listing_source=listing_source,
            hq_country=screened_hq or identity.hq_country,
            hq_source=(screening.hq_source if screened_hq and screening
                       else identity.hq_source),
            domicile_country=identity.domicile_country,
            domicile_source=identity.domicile_source,
            other_listing_countries=identity.other_listing_countries,
        )
    )
    results.append(
        cons.verify_industry(
            intent.industry,
            screening.exposures if screening else [],
            registry_match=(_registry_match(identity.lead, intent)
                            or _sic_classification(identity.lead)),
        )
    )
    if results[-1].status == cons.UNKNOWN:
        # ADR-130 — a registry, held or recalled US filer no statement classifies: the SEC's
        # own industry code, for a segment with a code table.
        held_sic = await _registrant_sic(identity, intent, cfg=cfg, fetcher=fx_fetcher)
        if held_sic is not None:
            results[-1] = cons.verify_industry(intent.industry, [], registry_match=held_sic)
    observation = await _official_cap(identity, cfg=cfg, fetcher=fx_fetcher)
    screened_cap = screening.market_cap if screening else None
    # A lower bound yields to an actual verified figure; an official figure never does.
    if observation is None or (observation.method == cons.FLOAT_FLOOR_METHOD
                               and screened_cap is not None and screened_cap.verified):
        observation = screened_cap or observation
    rate = None
    reason = None
    if observation is not None and observation.verified:
        from datetime import date

        # Only a date the PAGE states dates the rate. A fetch-date observation uses the
        # latest published rate: H.10 lags about a week, and "today" would find none.
        as_of = None
        if observation.as_of_basis == "stated" and observation.as_of:
            try:
                as_of = date.fromisoformat(str(observation.as_of)[:10])
            except ValueError:
                as_of = None
        rate, reason = await usd_rate(observation.currency, as_of, cfg=cfg, fetcher=fx_fetcher)
    results.append(cons.verify_size(intent.size, observation, rate, fx_unavailable_reason=reason))
    growth = list(screening.growth) if screening else []
    if session is not None and identity.company_id:
        growth.extend(await growth_from_held_facts(session, identity.company_id))
    if intent.growth is not None and not any(
            r.hardness == HARD and r.status == cons.FAIL for r in results):
        # ADR-121 — asked even when something else verified growth: a held annual pair
        # ("+1.9% (2025)") must not stand for a company whose newest 10-Q shows a decline.
        growth = cons.newest_revenue_growth(
            await _sec_growth(identity, cfg=cfg, fetcher=fx_fetcher), growth)
    results.append(cons.verify_growth(intent.growth, growth))
    if intent.profitability is not None:
        results.append(
            cons.ConstraintResult(
                "profitability", list(intent.profitability.requested),
                intent.profitability.hardness, cons.UNKNOWN,
                basis="profitability is not verified by the screening pass",
            )
        )
    if intent.coverage is not None:
        # ADR-120 — a preference only; the obscurity block in the report shows what is known.
        results.append(
            cons.ConstraintResult(
                "coverage", list(intent.coverage.requested), intent.coverage.hardness,
                cons.UNKNOWN,
                basis="analyst coverage is not verified here (no analyst-count source); "
                "it ranks candidates and never excludes one",
            )
        )
    return results, cons.decide_eligibility(results)


async def run_dynamic_stage(
    session: Any,
    *,
    intent: DiscoveryIntent,
    run_universe: dict[str, Any] | None,
    cfg: Any,
    provider: Any = None,
    fetcher: Any = None,
    max_candidates: int | None = None,
    external: bool = True,
    run_id: Any = None,
    web_deps: Any = None,
    progress: Any = None,
    commit: Any = None,
    plan_date: Any = None,
    expansion_loader: Any = None,
    expansion_saver: Any = None,
    relevance: Callable[[CandidateRecord], float | None] | None = None,
) -> StageResult:
    """The whole stage. Never raises for a single lead's failure.

    ``relevance`` scores a record's thesis fit. It breaks ties within an eligibility
    tier BEFORE the shortlist cap (ADR-073), so the cap keeps the best-fitting names
    rather than whichever source happened to be listed first.

    Open-web W6b: with ``V3_DISCOVERY_WEB_SEARCH_ENABLED`` on (and ``external``), wave 1 of
    the open-web flow adds a ``discovery_mode="search"`` lead source AFTER the curated and
    held leads and BEFORE model recall, and admission rules A1–A4 gate those leads. With
    the flag off every line below behaves exactly as in V3.19.
    """
    started = time.monotonic()
    stage = StageResult()
    if provider is None and external:
        from app.services.agents.routing import research_provider_for

        provider = research_provider_for(cfg)

    # 1. Leads, in priority order: curated registry, held companies, web search (W6b),
    #    then model recall.
    held = await _held_companies(session)
    registry = _registry_leads(run_universe)
    leads: list[CompanyLead] = [*registry, *_held_leads(held, intent)]
    web_result: Any = None
    web_leads: list[CompanyLead] = []
    if external and _web_enabled(cfg):
        from app.services.web_research.discovery_stage import (
            DiscoveryWebContext,
            run_discovery_web_stage,
        )

        known_domains, known_keys = _known_names(leads, held)
        web_result = await run_discovery_web_stage(
            session, intent,
            DiscoveryWebContext(run_id=run_id, known_domains=known_domains,
                                known_keys=known_keys, commit=commit, plan_date=plan_date,
                                expansion_loader=expansion_loader,
                                expansion_saver=expansion_saver),
            cfg=cfg, deps=web_deps, progress=progress,
        )
        stage.web = dict(web_result.summary)
        web_leads = list(web_result.leads)
    # V3.21.6 (ADR-113) — press leads: names in recent trade-press items matching the
    # segment terms or layers, extracted by ONE bounded model call, verified below like
    # every external lead. Nothing changes when the source does not apply.
    press_leads: list[CompanyLead] = []
    press_units: list[Any] = []
    if external:
        from app.services.trade_press.leads import press_leads as _press_leads

        press = await _press_leads(
            session, intent, cfg=cfg, provider=provider, today=plan_date,
            known_names=[x.name for x in [*leads, *web_leads]])
        press_leads = list(press.leads)
        press_units = list(press.consumption)
        stage.warnings.extend(press.warnings)
        stage.trade_press = press.summary
    external_leads: list[CompanyLead] = []
    recall_available = False
    if external:
        found = await discover_leads(intent, cfg=cfg, provider=provider)
        recall_available = found.available
        # Open discovery is available when ANY source beyond the registries ran: model
        # recall or a live web search. Recall being off is not "discovery unavailable"
        # when the web search looked (the run stores which source did what).
        stage.external_available = found.available or (
            web_result is not None and web_result.state in _LIVE_SEARCH_STATES
        )
        stage.queries = found.queries
        stage.warnings.extend(found.warnings)
        external_leads = found.leads
        units = list(found.consumption)
    else:
        units = []
    units.extend(press_units)
    if web_result is not None and web_result.ran:
        units.append(web_result.units)
    recall_live = web_result is not None and web_result.state in _LIVE_SEARCH_STATES
    recall_corroborated: dict[str, dict[str, Any]] = {}
    recall_executed: frozenset[str] = frozenset()
    if recall_live:
        # Owner rule: with live search available, a model-named company is a FINAL candidate
        # only if an executed search + a fetched page also surface it (A1), its listing is
        # verified (A2) and a fetched passage ties it to the theme (A3). Targeted, budgeted
        # verification searches look for the recalled names no search found by itself.
        from app.services.web_research.discovery_stage import (
            DiscoveryWebContext,
            corroborate_recall_leads,
        )

        known_names = {normalised_name(x.name) for x in [*leads, *web_leads]}
        known_keys_now = {
            dedup_key(x.ticker, normalise_venue(x.exchange_raw) or x.exchange_raw)
            for x in [*leads, *web_leads]
        }
        to_check = [
            x for x in external_leads
            if x.discovery_mode == "model_recall"
            and normalised_name(x.name) not in known_names
            and dedup_key(x.ticker, normalise_venue(x.exchange_raw) or x.exchange_raw)
            not in known_keys_now
        ]
        found_by = await corroborate_recall_leads(
            session, intent, to_check,
            DiscoveryWebContext(run_id=run_id, known_domains=known_domains, commit=commit,
                                plan_date=plan_date),
            cfg=cfg, deps=web_deps, progress=progress,
        )
        recall_corroborated = found_by.by_lead
        recall_executed = found_by.executed_query_ids
        units.append(found_by.units)
        stage.web = {**(stage.web or {}), "recall_verification": {
            "attempted": found_by.attempted, "corroborated": len(found_by.by_lead),
            "notes": found_by.notes[:4]}}
        for x in to_check:
            if x.lead_id in recall_corroborated:
                x.web = recall_corroborated[x.lead_id]
    raw_count = len(leads) + len(web_leads) + len(press_leads) + len(external_leads)

    # 2. Dedup — cheap, before any fetch. A lead matching a HELD company inherits its
    #    identity (reference data on record) and is not re-verified.
    held_by_key = {dedup_key(c.ticker, c.exchange): c for c in held}
    seen_keys: set[str] = set()
    seen_names: set[str] = set()
    first_by_key: dict[str, CompanyLead] = {}
    first_by_name: dict[str, CompanyLead] = {}
    #: dedup key / normalised name -> the search provenance that corroborates an EARLIER
    #: (registry / held) lead. The lead keeps its true label; the passages are context.
    corroboration: dict[str, dict[str, Any]] = {}
    web_on = web_result is not None
    to_verify: list[CompanyLead] = []
    identities: list[IdentityOutcome] = []
    executed_query_ids = (
        (web_result.executed_query_ids if web_result is not None else frozenset())
        | recall_executed
    )
    for lead in [*leads, *web_leads, *press_leads, *external_leads]:
        venue = normalise_venue(lead.exchange_raw) or (lead.exchange_raw or None)
        key = dedup_key(lead.ticker, venue)
        # ADR-061 — a lead naming several listings of one issuer duplicates a lead on ANY
        # of them (a registry ``SAN`` on Paris and a search ``SNY`` on Nasdaq are one).
        if lead.securities:
            for sec_ticker, sec_venue in observed_securities(lead):
                other = dedup_key(sec_ticker, normalise_venue(sec_venue) or sec_venue)
                if other and other in seen_keys:
                    key = other
                    break
        name_key = normalised_name(lead.name)
        if lead.discovery_mode == "search":
            # A1, BEFORE any verification is spent: a lead labelled ``search`` must show an
            # EXECUTED query row and a FETCHED page. The label is a claim about the
            # network, and the network is checked.
            from app.services.discovery import admission as adm

            if not adm.search_lead_has_provenance(lead.web, executed_query_ids):
                a1_decision = adm.decide(discovery_mode="search", has_provenance=False,
                                         identity_verified=False)
                _attach_admission(lead, a1_decision.to_dict())
                stage.rejected.append(
                    IdentityOutcome(lead=lead, status=IDENTITY_REJECTED, ticker=lead.ticker,
                                    exchange=venue, name=lead.name,
                                    rejection_reason=adm.CODE_NO_SEARCH_PROVENANCE,
                                    detail=a1_decision.detail or "")
                )
                continue
        name_dup = bool(name_key and name_key in seen_names)
        if name_dup and key:
            # ADR-061: the same NAME on another listing is not yet the same issuer (a
            # namesake, or the issuer's other line). Both are verified; one issuer's lines
            # are merged after verification, a namesake never is.
            named = first_by_name.get(name_key)
            named_key = dedup_key(
                named.ticker, normalise_venue(named.exchange_raw) or named.exchange_raw
            ) if named is not None else None
            name_dup = named_key is None or named_key == key
        if (key and key in seen_keys) or name_dup:
            earlier = (first_by_key.get(key) if key else None) or first_by_name.get(name_key)
            if (lead.discovery_mode == "model_recall" and earlier is not None
                    and earlier.discovery_mode == "search"):
                # A search found it independently, so the search lead stands (a truer label
                # than the model's); the recall is recorded on it, not rejected as a duplicate.
                earlier.web = {**(earlier.web or {}), "also_named_by_recall": True}
                continue
            if lead.discovery_mode == "search" and earlier is not None and lead.web:
                # The search surfaced a company a registry / held / earlier lead already
                # names. That lead keeps its true label; the search provenance is attached
                # as corroboration (and its passages are A3 context), not as a rejection.
                # Bound to the LISTING: a page about a different venue:ticker that happens to
                # share the normalised name is not corroboration of this company.
                earlier_key = dedup_key(
                    earlier.ticker, normalise_venue(earlier.exchange_raw) or earlier.exchange_raw
                )
                if key is None or earlier_key is None or key == earlier_key:
                    for ident in (key, name_key):
                        if ident:
                            corroboration.setdefault(ident, lead.web)
                continue
            stage.rejected.append(
                IdentityOutcome(lead=lead, status=IDENTITY_REJECTED, ticker=lead.ticker,
                                exchange=venue, name=lead.name,
                                rejection_reason=REJECT_DUPLICATE,
                                detail="the same company is already in this run")
            )
            continue
        if key:
            seen_keys.add(key)
            first_by_key[key] = lead
        if name_key:
            seen_names.add(name_key)
            first_by_name[name_key] = lead
        # A HELD company is inherited only on the same listing (venue + ticker). A name
        # match alone is not an identity: the lead is verified like any other.
        held_match = held_by_key.get(key) if key else None
        if lead.source != "external_search" or held_match is not None:
            identities.append(
                platform_identity(
                    lead if held_match is None else CompanyLead(
                        name=held_match.name or lead.name, ticker=held_match.ticker,
                        exchange_raw=held_match.exchange, country=lead.country,
                        listing_source_url=lead.listing_source_url,
                        evidence_url=lead.evidence_url, why=lead.why,
                        # Provenance keeps where the lead CAME FROM; the identity status
                        # says it matched a held listing.
                        source=lead.source,
                        discovery_query=lead.discovery_query, provider=lead.provider,
                        registry_item=lead.registry_item,
                    ),
                    exchange=(held_match.exchange if held_match is not None else venue),
                    company_id=str(held_match.id) if held_match is not None else None,
                )
            )
        else:
            to_verify.append(lead)

    # 3. Verify external leads' listings, bounded.
    limit = _bounded(getattr(cfg, "v3_discovery_max_verified", None), DEFAULT_MAX_VERIFIED,
                     HARD_MAX_VERIFIED)
    gate = asyncio.Semaphore(4)

    async def _verify(lead: CompanyLead) -> IdentityOutcome:
        async with gate:
            return await verify_identity(lead, cfg=cfg, fetcher=fetcher,
                                         directory_fetcher=fetcher)

    to_verify, above_size = await _size_prefilter(to_verify, intent, cfg=cfg, fetcher=fetcher,
                                                  gate=gate)
    for lead, basis in above_size:
        stage.rejected.append(
            IdentityOutcome(lead=lead, status=IDENTITY_REJECTED, ticker=lead.ticker,
                            name=lead.name, rejection_reason=REJECT_ABOVE_SIZE, detail=basis)
        )
        if web_on and lead.discovery_mode == "search":
            _attach_admission(lead, {"state": "rejected", "codes": [REJECT_ABOVE_SIZE]})
    inside, outside = _by_venue_country(to_verify, intent)
    to_verify = [*_verification_order(inside, limit, size_capped=_size_capped(intent)), *outside]
    verified_external = await asyncio.gather(*(_verify(lead) for lead in to_verify[:limit]))

    # V3.19.10 — curated and held companies are looked up in their exchange's own
    # directory too: it confirms the listing and carries the official market data.
    from app.services.discovery.directories import find_listing

    async def _enrich(identity: IdentityOutcome) -> None:
        async with gate:
            row, _reason = await find_listing(
                name=identity.name, ticker=identity.ticker, venue=identity.exchange,
                cfg=cfg, fetcher=fetcher,
            )
        if row is not None:
            identity.directory_listing = row.to_dict()

    await asyncio.gather(*(_enrich(i) for i in identities))
    # A curated identity for a company the platform already holds carries its id, so
    # the company's own extracted facts can serve as evidence.
    for identity in identities:
        if identity.company_id is None:
            held_row = held_by_key.get(dedup_key(identity.ticker, identity.exchange))
            if held_row is not None:
                identity.company_id = str(held_row.id)
    for lead in to_verify[limit:]:
        stage.rejected.append(
            IdentityOutcome(lead=lead, status=IDENTITY_REJECTED, ticker=lead.ticker,
                            name=lead.name, rejection_reason=REJECT_BUDGET,
                            detail=f"beyond the {limit}-verification bound")
        )
    # ADR-061 — two leads that resolve to ONE issuer (a search's ``ALCLS`` and a recalled
    # ``CLLS``; a held ``SHEL`` on LSE and a searched ``SHEL`` on NYSE) are one candidate.
    # Settled before any official-page, regulated-document or candidate-search budget is
    # spent; the later one is recorded as the same issuer's other listing.
    kept: list[IdentityOutcome] = []
    for outcome in verified_external:
        same = next((e for e in [*identities, *kept]
                     if outcome.verified and e.verified and _same_issuer_in_run(outcome, e)),
                    None)
        if same is None:
            kept.append(outcome)
            continue
        outcome.status = IDENTITY_REJECTED
        outcome.rejection_reason = REJECT_DUPLICATE
        outcome.detail = (f"{same.ticker} on {same.exchange} is already in this run "
                          "(the same issuer's other listing)")
        if web_on and outcome.lead.discovery_mode in ("search", "model_recall"):
            _attach_admission(outcome.lead, {"state": "rejected", "codes": [REJECT_DUPLICATE]})
        stage.rejected.append(outcome)
    verified_external = kept
    if web_on:
        from app.services.web_research.discovery_stage import DiscoveryWebContext as _Ctx

        await _attach_official_domains(
            verified_external, cfg=cfg, fetcher=fetcher, gate=gate, session=session,
            intent=intent,
            ctx=_Ctx(run_id=run_id, known_domains=known_domains, commit=commit,
                     plan_date=plan_date),
            web_deps=web_deps, progress=progress, executed_query_ids=executed_query_ids,
        )
        # PATH C: the issuer's own REGULATED documents (SEC filing, ASX announcement, FCA NSM
        # filing), fetched directly from the regulator / exchange, may tie it to the theme —
        # no issuer website needed, so a bot-blocked site no longer decides the lead.
        await _attach_regulated_passages(
            verified_external, intent=intent, cfg=cfg, fetcher=fetcher, gate=gate,
            executed_query_ids=executed_query_ids,
        )
        # PATH B: an independent fetched source may identify a verified company by its legal
        # name (no official domain, no printed ticker needed) — see ``entity_match``. The
        # run's own passages are searched first; a lead that still has no theme evidence gets
        # a small candidate-specific query family (never an open-ended search).
        path_b_passages = list(getattr(web_result, "passages", None) or [])
        path_b_passages += await _search_candidate_evidence(
            verified_external, session=session, intent=intent,
            ctx=_Ctx(run_id=run_id, known_domains=known_domains, commit=commit,
                     plan_date=plan_date),
            cfg=cfg, web_deps=web_deps, progress=progress,
            executed_query_ids=executed_query_ids,
        )
        await _attach_independent_matches(
            verified_external, path_b_passages, cfg=cfg, fetcher=fetcher, gate=gate,
        )
    if recall_live:
        await _attach_recall_filings(verified_external, intent=intent, cfg=cfg,
                                     fetcher=fetcher, gate=gate)
    unverifiable: list[IdentityOutcome] = []
    for outcome in verified_external:
        if web_on and outcome.lead.discovery_mode == "search":
            from app.services.discovery import admission as adm

            outcome = _strict_name_guard(outcome)
            if not outcome.verified and outcome.rejection_reason == REJECT_NO_LISTING_EVIDENCE:
                # No directory covers the venue and no OFFICIAL page confirmed the listing:
                # eligible_unverified(identity). Shown, never admitted, never rejected.
                # The reason is kept: a venue with a directory we could not READ is an
                # outage ("cannot check"), not "no directory".
                from app.services.discovery.directories import directory_for_venue

                has_directory = (directory_for_venue(outcome.exchange, cfg) is not None) or (
                    outcome.exchange == "LSE"
                )
                _attach_admission(
                    outcome.lead,
                    adm.decide_unverifiable_venue(
                        _a3_mentions(outcome.lead, outcome.name),
                        reason=(adm.CODE_DIRECTORY_UNAVAILABLE if has_directory
                                else adm.CODE_NO_OFFICIAL_DIRECTORY),
                    ).to_dict(),
                )
                unverifiable.append(outcome)
                continue
            decision = adm.decide(
                discovery_mode="search", has_provenance=True,
                identity_verified=outcome.verified,
                identity_reason=outcome.rejection_reason,
                mentions=_a3_mentions(outcome.lead, outcome.name),
            )
            _attach_admission(outcome.lead, decision.to_dict())
        elif recall_live and outcome.lead.discovery_mode == "model_recall":
            from app.services.discovery import admission as adm

            recall_decision = adm.decide_recall(
                has_provenance=adm.search_lead_has_provenance(outcome.lead.web,
                                                              executed_query_ids),
                identity_verified=outcome.verified,
                identity_reason=outcome.rejection_reason,
                mentions=_a3_mentions(outcome.lead, outcome.name),
                surfaced_by=((outcome.lead.web or {}).get("surfaced_by") or []),
                issuer_filing=any(
                    m.get("method") == METHOD_SEC_BUSINESS
                    for m in (outcome.lead.web or {}).get("mentions") or []),
                regulator_sic=bool((outcome.lead.web or {}).get("sec_sic")),
            )
            _attach_admission(outcome.lead, recall_decision.to_dict())
        (identities if outcome.verified else stage.rejected).append(outcome)
    if web_on:
        # Leads beyond the verification bound were never verified: record why.
        for lead in to_verify[limit:]:
            if lead.discovery_mode == "search":
                _attach_admission(lead, {"state": "rejected", "codes": [REJECT_BUDGET]})

    # 4. Cheap geography pre-filter: a verified listing clearly outside the requested
    #    geography (and a claimed country outside it too) is excluded without screening.
    to_screen: list[IdentityOutcome] = []
    records: list[CandidateRecord] = []
    also_surfaced: list[CandidateRecord] = []
    for identity in identities:
        if web_on and _admission_state(identity) == "also_surfaced":
            # A3 missing: ``eligible_unverified(theme)``. No screening is spent on it, and
            # it can never fill the quota; a hard-constraint failure still excludes it.
            results, eligibility = await evaluate(identity, None, intent, cfg=cfg,
                                                  fx_fetcher=fetcher)
            record = _make_record(identity, results, eligibility, None, corroboration, web_on)
            (records if eligibility.status == cons.EXCLUDED else also_surfaced).append(record)
            continue
        geo = cons.verify_geography(
            intent.geography, listing_country=identity.listing_country,
            listing_source=identity.listing_source,
            hq_country=identity.hq_country, hq_source=identity.hq_source,
            domicile_country=identity.domicile_country,
            domicile_source=identity.domicile_source,
            other_listing_countries=identity.other_listing_countries,
        )
        claimed = cons.verify_geography(
            intent.geography, listing_country=identity.lead.country,
            listing_source={"url": None, "tier": "claimed"},
        ) if identity.lead.country else None
        if (
            intent.geography is not None
            and intent.geography.hardness == "hard"
            and geo.status == cons.FAIL
            and (claimed is None or claimed.status == cons.FAIL)
        ):
            results, eligibility = await evaluate(identity, None, intent, cfg=cfg,
                                                  fx_fetcher=fetcher)
            records.append(_make_record(identity, results, eligibility, None, corroboration,
                                        web_on))
            continue
        to_screen.append(identity)

    # 5. Screen, bounded (curated and held first, then external in discovery order).
    screened: dict[str, ScreeningResult] = {}
    if external and provider is not None and to_screen:
        screened = await screen_issuers(to_screen, intent, cfg=cfg, provider=provider,
                                        fetcher=fetcher)
        for result in screened.values():
            units.extend(result.consumption)
    elif external and web_on and to_screen:
        stage.warnings.append(
            f"{len(to_screen)} verified issuer(s) were checked against the requirements from "
            "registry, exchange-directory and fetched-page evidence only: no screening "
            "investigation provider is enabled"
        )
    for identity in to_screen:
        screening = screened.get(f"{identity.exchange}:{identity.ticker}")
        results, eligibility = await evaluate(identity, screening, intent, cfg=cfg,
                                              fx_fetcher=fetcher, session=session)
        records.append(_make_record(identity, results, eligibility, screening, corroboration,
                                    web_on))

    for outcome in unverifiable:
        also_surfaced.append(_unverifiable_record(outcome, corroboration))

    # 6. Decide. Eligibility is final; the quota is never filled with excluded names.
    cap = _bounded(max_candidates, DEFAULT_MAX_CANDIDATES, 50)
    not_excluded = [r for r in records if r.eligibility.status != cons.EXCLUDED]
    # V3.20 D1 — under a numeric size MANDATE (the default or an explicit ceiling), a
    # size that could not be verified keeps the name OFF the shortlist: it is listed
    # apart as "size unverified". A size named only in words keeps the V3.19 ranking.
    mandate = intent.size is not None and (
        intent.size.max_usd is not None or intent.size.min_usd is not None
    )
    stage.size_unverified = [r for r in not_excluded if mandate and size_unverified(r)]
    included = [r for r in not_excluded if not (mandate and size_unverified(r))]
    # V3.20 slice 6.4 — anti-convergence: hold back names researched recently with no
    # change event since, then a per-cell diversity quota that reorders (never shrinks).
    included = await _novelty_gate(session, stage, included, cfg, plan_date)
    quota = int(getattr(cfg, "v3_discovery_diversity_max_per_cell", 0) or 0)
    if quota > 0:
        from app.services.discovery.novelty import apply_diversity_quota

        ordered, _ = shortlist(included, len(included), relevance)
        ordered, moved = apply_diversity_quota(ordered, _record_cell, max_per_cell=quota)
        stage.candidates, beyond_cap = ordered[:cap], ordered[cap:]
        moved_keys = {id(r) for r in moved}
        stage.diversity_moved = [r for r in ordered if id(r) in moved_keys]
        if stage.diversity_moved:
            stage.warnings.append(
                f"{len(stage.diversity_moved)} candidate(s) were moved behind the others "
                f"by the diversity quota (at most {quota} per layer x driver x regime): "
                + ", ".join(f"{r.identity.exchange}:{r.identity.ticker}"
                            for r in stage.diversity_moved[:20])
            )
    else:
        stage.candidates, beyond_cap = shortlist(included, cap, relevance)
    await _record_seen(session, cfg, [*included, *stage.novelty_held],
                       stage.candidates, run_id)
    if stage.size_unverified:
        stage.warnings.append(
            f"{len(stage.size_unverified)} issuer(s) failed no requirement but their "
            "market cap could not be verified, so they are listed as size unverified and "
            "not shortlisted: "
            + ", ".join(f"{r.identity.exchange}:{r.identity.ticker}"
                        for r in stage.size_unverified[:20]),
        )
    # Never silent: a name the cap cut is stated, with why (ADR-073). First, so the run's
    # truncated warning list keeps it.
    if beyond_cap:
        stage.warnings.insert(
            0,
            f"{len(beyond_cap)} candidate(s) met the requirements but were beyond the "
            f"shortlist cap of {cap}: "
            + ", ".join(f"{r.identity.exchange}:{r.identity.ticker}" for r in beyond_cap[:20])
        )
    stage.excluded = [r for r in records if r.eligibility.status == cons.EXCLUDED]
    stage.funnel = {
        "raw_leads": raw_count,
        "external_leads": len(external_leads),
        "registry_leads": len(leads),
        "verified_issuers": len(identities),
        "rejected_leads": len(stage.rejected),
        "screened": len(screened),
        "excluded": len(stage.excluded),
        "met_hard_constraints": sum(
            1 for r in records if r.eligibility.status in (cons.ELIGIBLE,
                                                           cons.INCLUDED_WITH_MISMATCH)
        ),
        "eligible_unverified": sum(
            1 for r in records if r.eligibility.status == cons.ELIGIBLE_UNVERIFIED
        ),
        "returned": len(stage.candidates),
        "beyond_cap": len(beyond_cap),
    }
    if mandate:
        stage.funnel["size_unverified"] = len(stage.size_unverified)
    if stage.novelty_held:
        stage.funnel["recently_researched"] = len(stage.novelty_held)
    if press_leads:
        stage.funnel["press_leads"] = len(press_leads)
    if web_on:
        stage.also_surfaced = also_surfaced
        stage.lead_sources = _lead_sources(
            web_result, stage.web or {}, web_leads=len(web_leads),
            recall_available=recall_available, recall_leads=len(external_leads),
            registry_leads=len(leads), screening_available=provider is not None,
            screened=len(screened),
        )
        stage.funnel.update(
            # Every verified issuer is checked against the hard requirements (a geography
            # pre-filter, or the full evaluation); stated so no surface infers it.
            checked_against_requirements=len(identities),
            web_leads=len(web_leads),
            web_admitted=sum(1 for r in records if _record_state(r) == "admitted"),
            web_also_surfaced=len(also_surfaced),
        )
        stage.web = {**(stage.web or {}),
                     "admission": _admission_summary(records, also_surfaced, stage.rejected),
                     "funnel": _path_funnel(records, also_surfaced, stage.rejected,
                                            len(web_leads), (stage.web or {}))}
    if units:
        from app.services.consumption import ConsumptionUnits

        total = ConsumptionUnits()
        for u in units:
            total = total + u
        stage.consumption = total
    stage.elapsed_seconds = time.monotonic() - started
    return stage


# --------------------------------------------------------------------------- #
# Open-web W6b helpers
# --------------------------------------------------------------------------- #


def size_unverified(record: CandidateRecord) -> bool:
    """True when a HARD size requirement is unverified for this record (V3.20 D1)."""
    return any(
        r.key == "size" and r.hardness == HARD and r.status == cons.UNKNOWN
        for r in record.results
    )


def _record_cell(record: CandidateRecord) -> dict[str, str] | None:
    """V3.20 slice 6.4 — the record's diversity cell (layer hint × driver × regime)."""
    from app.services.discovery.novelty import diversity_cell, layer_hint

    item = record.registry_item or {}
    layer = layer_hint(record.identity.name, record.identity.lead.name,
                       record.identity.lead.why, item.get("industry"),
                       item.get("sub_industry"), item.get("description"))
    driver = item.get("driver") or record.provenance.get("driver")
    return diversity_cell(layer=layer, driver=driver,
                          regime=record.identity.listing_country)


async def _current_report_id(session: Any, company_id: Any) -> str | None:
    """The company's current structured report, or None. Never raises."""
    if company_id is None:
        return None
    from app.services.current_research_resolver import resolve_current_research_report

    try:
        async with session.begin_nested():
            report = await resolve_current_research_report(session, company_id)
    except Exception:  # noqa: BLE001 - a link is optional, the hold stands without it
        return None
    return str(report.id) if report is not None else None


async def _novelty_gate(
    session: Any, stage: StageResult, included: list[CandidateRecord], cfg: Any,
    plan_date: Any,
) -> list[CandidateRecord]:
    """V3.20 slice 6.4 — drop recently researched, unchanged names from ``included`` into
    ``stage.novelty_held`` (stated in a warning). Off, or on any failure: unchanged."""
    if not getattr(cfg, "v3_discovery_novelty_gate_enabled", False) or not included:
        return included
    from datetime import datetime, timezone

    from app.services.discovery.novelty import (
        issuer_key,
        load_seen,
        newest_event_date,
        novelty_decision,
    )

    window = int(getattr(cfg, "v3_discovery_novelty_window_days", 90) or 90)
    now = datetime.now(timezone.utc)
    today = plan_date if plan_date is not None else now.date()
    try:
        keys = {id(r): issuer_key(r.identity.exchange, r.identity.ticker) for r in included}
        seen = await load_seen(session, [k for k in keys.values() if k])
        kept: list[CandidateRecord] = []
        for record in included:
            key = keys[id(record)]
            row = seen.get(key) if key else None
            newest = None
            if row is not None and row.last_researched_at is not None:
                newest = await newest_event_date(
                    session, row.company_id or record.identity.company_id, today=today)
            decision = novelty_decision(row, now=now, newest_event=newest,
                                        window_days=window)
            if key:
                stage.novelty_decisions[key] = decision
            if decision["state"] == "held":
                # ADR-121 — the report the hold refers to, so a reader can open it.
                decision["report_id"] = await _current_report_id(
                    session, row.company_id if row is not None else None)
            (stage.novelty_held if decision["state"] == "held" else kept).append(record)
    except Exception:  # noqa: BLE001 - the gate never costs the run its candidates
        logger.warning("discovery novelty gate failed")
        stage.novelty_held = []
        return included
    if stage.novelty_held:
        stage.warnings.append(
            f"{len(stage.novelty_held)} candidate(s) were researched in the last {window} "
            "days with no change event since, so they were not shortlisted again: "
            + ", ".join(f"{r.identity.exchange}:{r.identity.ticker}"
                        for r in stage.novelty_held[:20])
        )
    return kept


async def _record_seen(
    session: Any, cfg: Any, evaluated: list[CandidateRecord],
    shortlisted: list[CandidateRecord], run_id: Any,
) -> None:
    """V3.20 slice 6.4 — record every evaluated name in ``discovery_seen``."""
    if not getattr(cfg, "v3_discovery_seen_enabled", False) or not evaluated:
        return
    from app.services.discovery.novelty import issuer_key, record_seen

    picked = {id(r) for r in shortlisted}
    await record_seen(session, [
        {"key": issuer_key(r.identity.exchange, r.identity.ticker),
         "company_id": r.identity.company_id, "shortlisted": id(r) in picked,
         "cell": _record_cell(r)}
        for r in evaluated
    ], run_id=run_id)


def shortlist(
    included: list[CandidateRecord],
    cap: int,
    relevance: Callable[[CandidateRecord], float | None] | None = None,
) -> tuple[list[CandidateRecord], list[CandidateRecord]]:
    """(kept, beyond the cap): eligibility first, then verified passes, then thesis fit
    (ADR-073). Every record is still in exactly one of the two lists."""
    scores = {id(r): _relevance_of(relevance, r) for r in included}
    ordered = sorted(included, key=lambda r: cons.ranking_key(r.eligibility, scores[id(r)]))
    return ordered[:cap], ordered[cap:]


def _relevance_of(
    relevance: Callable[[CandidateRecord], float | None] | None, record: CandidateRecord
) -> float | None:
    """A record's thesis-fit score; a scorer failure ranks it as unscored, never aborts."""
    if relevance is None:
        return None
    try:
        return relevance(record)
    except Exception:  # noqa: BLE001 - ranking degrades to the old order for this record
        logger.warning("discovery_relevance_failed ticker=%s", record.identity.ticker)
        return None


def _lead_sources(
    web_result: Any,
    web: dict[str, Any],
    *,
    web_leads: int,
    recall_available: bool,
    recall_leads: int,
    registry_leads: int,
    screening_available: bool,
    screened: int,
) -> dict[str, Any]:
    """What each lead source did on this run, from what executed (never from a flag)."""
    queries = web.get("queries") or {}
    results = web.get("results") or {}
    return {
        "web_search": {
            "state": web_result.state if web_result is not None else "not_run",
            "provider": web.get("provider"),
            "queries_executed": int(queries.get("executed") or 0),
            "results_seen": int(results.get("seen") or 0),
            "companies_named": web_leads,
        },
        "model_recall": {
            "state": "ran" if recall_available else "unavailable",
            "companies_named": recall_leads,
        },
        "registry": {"companies_named": registry_leads},
        "screening_investigation": {
            "state": "ran" if screening_available and screened else (
                "not_needed" if screening_available else "unavailable"),
            "investigated": screened,
        },
    }


def _web_enabled(cfg: Any) -> bool:
    return bool(getattr(cfg, "v3_discovery_web_search_enabled", False))


def _known_names(
    leads: list[CompanyLead], held: list[Any]
) -> tuple[tuple[str, ...], frozenset[str]]:
    """IR / site domains and ``venue:ticker`` keys of the names this run already knows.

    Saturation (spec §5.3) and the novelty metric compare against these: a curated-registry
    or held name's own site is "known", and a candidate found elsewhere is "novel".
    """
    from app.services.sources.verified_issuer_sources import get_verified_issuer_source

    domains: list[str] = []
    keys: set[str] = set()
    pairs = [(lead.ticker, lead.exchange_raw) for lead in leads]
    pairs += [(c.ticker, c.exchange) for c in held]
    for ticker, exchange in pairs:
        venue = normalise_venue(exchange) or exchange
        key = dedup_key(ticker, venue)
        if key:
            keys.add(key)
        verified = get_verified_issuer_source(ticker, exchange)
        if verified is not None:
            for d in (verified.official_website_domain, *verified.allowed_domains,
                      *verified.document_domains):
                if d:
                    domains.append(d.lower().removeprefix("www."))
    return tuple(dict.fromkeys(domains)), frozenset(keys)


def _unverifiable_record(
    outcome: IdentityOutcome, corroboration: dict[str, dict[str, Any]]
) -> CandidateRecord:
    """``eligible_unverified(identity)``: shown in "also surfaced", never a candidate."""
    eligibility = cons.Eligibility(
        cons.ELIGIBLE_UNVERIFIED,
        ["identity: the listing is not confirmed by an official source for this venue"],
        0, 0, ["listing"], [],
    )
    results = [cons.verify_listing(outcome.identity_record())]
    web = dict(outcome.lead.web or {})
    web["mentions"] = _a3_mentions(outcome.lead, outcome.name)
    return CandidateRecord(
        outcome, results, eligibility, None, _provenance(outcome), None, web=web
    )


def _size_capped(intent: DiscoveryIntent) -> bool:
    """A hard size ceiling is asked for (a number, or bands that all have an upper edge)."""
    size = intent.size
    if size is None or size.hardness != HARD:
        return False
    if size.max_usd is not None:
        return True
    highs = [cons.SIZE_BANDS_USD[b][1] for b in size.requested if b in cons.SIZE_BANDS_USD]
    return bool(highs) and None not in highs


async def _size_prefilter(
    leads: list[CompanyLead], intent: DiscoveryIntent, *, cfg: Any, fetcher: Any, gate: Any,
) -> tuple[list[CompanyLead], list[tuple[CompanyLead, str]]]:
    """ADR-127 — ``(leads to verify, [(lead above the ceiling, basis)])``.

    Run 39501628 spent 22 of its 30 verifications on names a web search brings for any
    medical-device query (Johnson & Johnson, Abbott, Medtronic, Intuitive …) and left
    NeuroPace, Semler Scientific and Cutera unchecked. Under a hard ceiling each lead the
    SEC directory lists under its own name and ticker is asked one cheap question first:
    its public float, a LOWER bound on its market cap. Only a float that proves the size
    requirement FAILED (``verify_size``, half the float still above the ceiling) removes a
    lead, and it is listed with that basis. No listing, no float or a failed read keeps it.
    """
    if not _size_capped(intent) or not _size_prefilter_enabled(cfg):
        return leads, []
    from app.services.discovery.directories import find_listing, sec_public_float

    rate, _reason = await usd_rate("USD", None, cfg=cfg, fetcher=fetcher)
    if rate is None:
        return leads, []

    async def _above(lead: CompanyLead) -> str | None:
        venue = normalise_venue(lead.exchange_raw) or lead.exchange_raw
        if not lead.ticker or not venue:
            return None
        try:
            async with gate:
                row, _why = await find_listing(name=lead.name, ticker=lead.ticker, venue=venue,
                                               cfg=cfg, fetcher=fetcher)
                if row is None or row.directory != "sec":
                    return None
                floor = await sec_public_float(row.cik, cfg=cfg, fetcher=fetcher)
        except Exception:  # noqa: BLE001 - an unreadable figure keeps the lead
            return None
        if floor is None:
            return None
        result = cons.verify_size(intent.size, cons.MarketCapObservation(
            amount=floor[0], currency="USD", as_of=floor[1], as_of_basis="stated",
            source_url=floor[2], source_tier=row.tier, verified=True,
            method=cons.FLOAT_FLOOR_METHOD), rate)
        return result.basis if result.status == cons.FAIL else None

    found = await asyncio.gather(*(_above(x) for x in leads))
    return ([x for x, basis in zip(leads, found, strict=True) if basis is None],
            [(x, basis) for x, basis in zip(leads, found, strict=True) if basis is not None])


def _size_prefilter_enabled(cfg: Any) -> bool:
    if cfg is None:
        from app.core.config import settings as cfg  # noqa: PLW0127
    return bool(getattr(cfg, "v3_discovery_size_prefilter_enabled", False))


def _by_venue_country(
    leads: list[CompanyLead], intent: DiscoveryIntent,
) -> tuple[list[CompanyLead], list[CompanyLead]]:
    """``(inside, outside)`` by the country of the venue a lead names, under a hard
    geography. A foreign venue is not a foreign company, so an outside lead is verified
    last, never dropped."""
    if intent.geography is None or intent.geography.hardness != HARD:
        return leads, []
    inside: list[CompanyLead] = []
    outside: list[CompanyLead] = []
    for lead in leads:
        venues = [lead.exchange_raw] + [v for _t, v in observed_securities(lead)]
        countries = [country_for_exchange(normalise_venue(v) or v) for v in venues if v]
        known = [c for c in countries if c]
        fails = bool(known) and all(
            cons.verify_geography(intent.geography, listing_country=c,
                                  listing_source={"url": None, "tier": "claimed"}
                                  ).status == cons.FAIL for c in known)
        (outside if fails else inside).append(lead)
    return inside, outside


def _verification_order(
    leads: list[CompanyLead], limit: int, *, size_capped: bool = False,
) -> list[CompanyLead]:
    """Web leads first, but never ALL the slots: at least a quarter of the verification bound
    is kept for recalled leads (a flood of web leads must not starve them into
    ``verification_budget_exhausted``). Order within each group is the discovery order.

    ``size_capped`` (ADR-127): under a size ceiling the model is asked for names below it
    and a web search is not, so the recalled leads come first, up to two thirds of the bound."""
    other = [x for x in leads if x.discovery_mode != "search"]
    web = [x for x in leads if x.discovery_mode == "search"]
    share = (2 * limit) // 3 if size_capped else limit // 4
    reserve = min(len(other), max(1, share)) if other else 0
    chosen_web = web[: max(0, limit - reserve)]
    if size_capped:
        # First also in the screening order, whose bound is smaller still.
        return [*other[:reserve], *chosen_web, *other[reserve:], *web[len(chosen_web):]]
    # the chosen web leads, then the reserved (recalled) ones, then any leftover web leads
    return [*chosen_web, *other, *web[len(chosen_web) :]]


def _strict_name_guard(outcome: IdentityOutcome) -> IdentityOutcome:
    """A name collision on a real ticker, caught for WEB leads.

    The directory lookup accepts a listing when the ticker matched and the names share one
    distinctive word (an exchange abbreviates: "AIR LIQUIDE" for "L'Air Liquide"). That is
    right for a lead a model recalled; it is too lenient for a name read off a web page
    (the page's "Apex Metals" must not become the directory's "Apex Fisheries"). For a
    search lead verified through a directory the printed name must also agree under the
    STRICT rule — equal, or one the other plus generic trailing words.
    """
    listing = outcome.directory_listing
    if not outcome.verified or not listing:
        return outcome
    from app.services.discovery.directories import _expand, _names_agree

    ours, theirs = normalised_name(outcome.lead.name), normalised_name(str(listing.get("name")))
    if _names_agree(_expand(ours), _expand(theirs), ticker_matched=False):
        return outcome
    # A headline puts words before the name ("Rare Earth Miner Lynas (ASX: LYC)"): try the
    # TRAILING sub-names, longest first. The match is still strict on the sub-name itself,
    # so a different company cannot pass by sharing a word.
    words = ours.split()
    for size in range(len(words) - 1, 0, -1):
        sub = " ".join(words[-size:])
        if len(sub) >= 4 and _names_agree(_expand(sub), _expand(theirs), ticker_matched=False):
            outcome.lead.name = str(listing.get("name") or sub)
            return outcome
    return IdentityOutcome(
        lead=outcome.lead, status=IDENTITY_REJECTED, ticker=outcome.ticker,
        exchange=outcome.exchange, name=outcome.name,
        rejection_reason="name_mismatch_with_listing",
        detail=f"the page's name does not match the exchange's name for {outcome.ticker}",
    )


def _issuer_keys(identity: IdentityOutcome) -> set[str]:
    """Every listing key of ONE issuer: its primary line and each verified sibling line
    linked to it (never an ``unlinked`` one — a different company)."""
    keys = {dedup_key(identity.ticker, identity.exchange)}
    keys |= {
        dedup_key(row.get("ticker"), row.get("exchange")) for row in identity.securities
        if row.get("status") == "verified" and row.get("role") != ROLE_UNLINKED
    }
    return {k for k in keys if k}


def _same_issuer_in_run(outcome: IdentityOutcome, earlier: IdentityOutcome) -> bool:
    """The same issuer as an identity already in the run.

    Either they share a linked line, or — for a home exchange with no directory to link
    through (LSE, Xetra, Tokyo) — the exact same normalised name AND the regulator- or
    ISIN-stated place of one equals the other's domicile (its listing country when it has
    none). The standard ``_home_sibling`` applies; namesakes from two countries stay apart.
    """
    if _issuer_keys(outcome) & _issuer_keys(earlier):
        return True
    # The directories' / registry's names only — never a page's or a model's wording.
    if not (outcome.name and earlier.name
            and normalised_name(outcome.name) == normalised_name(earlier.name)):
        return False

    def placed_with(a: IdentityOutcome, b: IdentityOutcome) -> bool:
        home = a.domicile_country
        if not home:
            return False
        return (b.domicile_country == home) if b.domicile_country else (
            b.listing_country == home)

    return placed_with(outcome, earlier) or placed_with(earlier, outcome)


def _line_on(identity: IdentityOutcome, venues: tuple[str, ...]) -> tuple[str | None, str]:
    """(ticker, venue) of the issuer's line on one of ``venues``: the primary when it trades
    there, else a verified linked sibling (ADR-061 — a French issuer's Nasdaq ADS files with
    the SEC). The primary when none does."""
    venue = (identity.exchange or "").upper()
    if venue in venues:
        return identity.ticker, venue
    for row in identity.securities:
        if (row.get("status") == "verified" and row.get("role") != ROLE_UNLINKED
                and (row.get("exchange") or "").upper() in venues):
            return row.get("ticker"), (row.get("exchange") or "").upper()
    return identity.ticker, venue


def _attach_admission(lead: CompanyLead, decision: dict[str, Any]) -> None:
    lead.web = {**(lead.web or {}), "admission": decision}


def _a3_mentions(lead: CompanyLead, name: str | None) -> list[dict[str, Any]]:
    """The lead's mention passages, with a REGISTRY-verified issuer's own pages counted as
    issuer material.

    The classifier cannot know an unfamiliar issuer's domain, so a page on it reads as
    ``unknown_web`` and cannot carry A3. Only the platform's own verified-issuer registry
    (``verified_issuer_sources``) may say a domain IS the issuer's; a domain that merely
    looks like the company's name (``fakeco.se``) never is — anyone can register one.
    """
    from urllib.parse import urlsplit

    from app.services.sources.verified_issuer_sources import get_verified_issuer_source

    verified = get_verified_issuer_source(
        lead.ticker, normalise_venue(lead.exchange_raw) or lead.exchange_raw
    )
    hosts: list[str] = []
    if verified is not None:
        hosts.extend(
            d.lower().removeprefix("www.")
            for d in (verified.official_website_domain, *verified.allowed_domains)
            if d
        )
    # Domains the platform ESTABLISHED as the issuer's from an independent source
    # (``official_domains``: exchange profile, regulator record, an exchange-published
    # announcement's letterhead). Set only after the listing was verified. Only the issuer's
    # OWN voice counts: the domain, its www and its investor-relations hosts — never a
    # forum, community, blog or support subdomain that others write on.
    established: list[str] = []
    for item in (lead.web or {}).get("official_domains") or []:
        domain = str((item or {}).get("domain") or "").lower().removeprefix("www.")
        if domain:
            established.append(domain)
    from app.services.discovery.official_domains import is_issuer_voice

    out: list[dict[str, Any]] = []
    for mention in (lead.web or {}).get("mentions") or []:
        entry = dict(mention)
        host = (urlsplit(entry.get("url") or "").hostname or "").lower().removeprefix("www.")
        if (hosts and any(host == h or host.endswith("." + h) for h in hosts)) or any(
            is_issuer_voice(d, host) for d in established
        ):
            # The ISSUER's own words: evidence of what the company says it does (A3), never
            # independent corroboration of it.
            entry["source_class"] = "company_web_page"
            entry["issuer_origin"] = True
        out.append(entry)
    return out


#: At most this many issuers' official domains are looked up per run: each costs a few
#: guarded fetches from the exchange or regulator and one page fetch.
MAX_OFFICIAL_DOMAIN_LOOKUPS = 12
#: Mentions a lead carries after its official page's passages are added.
MAX_OFFICIAL_MENTIONS = 12


#: Candidate sites probed per lead for a hard-identifier match (rule E).
MAX_CANDIDATE_SITES = 2


async def _hard_identifier_entity(outcome: IdentityOutcome, *, cfg: Any, fetcher: Any) -> Any:
    """The verified entity IF an authoritative source gave it a hard identifier, else None."""
    from app.services.discovery.official_domains import resolve_entity

    try:
        entity = await resolve_entity(
            ticker=outcome.ticker, venue=outcome.exchange, name=outcome.name, cfg=cfg,
            fetcher=fetcher,
        )
    except Exception:  # noqa: BLE001 - no entity, no probe
        return None
    if entity.lei or entity.registration_numbers or entity.isin:
        return entity
    return None


def _candidate_hosts(outcome: IdentityOutcome) -> list[str]:
    """Registrable domains seen in this lead's own search results that could be its site.

    Never an exchange, wire, aggregator or shared host. Seen is not trusted: each is only a
    place to LOOK for the verified entity's hard identifiers.
    """
    from app.services.discovery.official_domains import _is_never_an_issuer, registrable_domain

    seen: list[str] = []
    for raw in ((outcome.lead.web or {}).get("domains") or []):
        domain = registrable_domain(str(raw).lower())
        if domain and not _is_never_an_issuer(domain) and domain not in seen:
            seen.append(domain)
    return seen


#: Independent passages kept per lead.
MAX_INDEPENDENT_MATCHES = 3


def _has_independent_theme_passage(outcome: IdentityOutcome) -> bool:
    from app.services.discovery import admission as adm

    return any(
        adm.is_a3_passage(m) and not adm.is_issuer_origin(m)
        for m in ((outcome.lead.web or {}).get("mentions") or [])
    )


MAX_REGULATED_LOOKUPS = 14


async def _search_candidate_evidence(
    outcomes: list[IdentityOutcome],
    *,
    session: Any,
    intent: Any,
    ctx: Any,
    cfg: Any,
    web_deps: Any,
    progress: Any,
    executed_query_ids: Any,
) -> list[dict[str, Any]]:
    """Path B search quality. For verified, search-found leads that neither the official page
    nor a regulated document tied to the theme, run the bounded candidate-specific query
    family and return the fetched pages' theme paragraphs. Never raises."""
    from app.services.discovery import admission as adm
    from app.services.web_research.discovery_stage import search_candidate_evidence

    if session is None or ctx is None:
        return []
    if not bool(getattr(cfg, "v3_discovery_candidate_evidence_enabled", True)):
        return []
    needy = [
        o for o in outcomes
        if o.verified and o.lead.discovery_mode == "search" and o.name
        and adm.search_lead_has_provenance(o.lead.web, executed_query_ids)
        and not any(adm.is_a3_passage(m) for m in (o.lead.web or {}).get("mentions") or [])
    ]
    if not needy:
        return []
    try:
        names = [(str(id(o.lead)), o.name or "") for o in needy]
        result = await search_candidate_evidence(
            session, intent, names, ctx, cfg=cfg, deps=web_deps, progress=progress)
    except Exception:  # noqa: BLE001 - the lead stays where it was
        return []
    searched = {k for k, _n in names[:6]}
    for o in needy:
        key = str(id(o.lead))
        o.lead.web = {**(o.lead.web or {}), "candidate_evidence_search": {
            "queries": result.by_lead_queries.get(key, 0) if key in searched else 0,
            "reason": None if key in searched else "lead_cap",
        }}
    return list(result.passages)


async def _attach_regulated_passages(
    outcomes: list[IdentityOutcome],
    *,
    intent: Any,
    cfg: Any,
    fetcher: Any,
    gate: Any,
    executed_query_ids: Any = (),
) -> None:
    """Path C. For each VERIFIED search-found lead (A1: an executed search) that no acceptable
    source yet ties to the theme, read its regulated documents and record the passages. Never
    raises; every attempt leaves a trace on the lead so no candidate vanishes silently."""
    from app.services.discovery import admission as adm
    from app.services.discovery.directories import find_listing
    from app.services.web_research.discovery_stage import read_regulated_documents

    eligible = [
        o for o in outcomes
        if o.verified and o.lead.discovery_mode == "search"
        and adm.search_lead_has_provenance(o.lead.web, executed_query_ids)
        and not any(adm.is_a3_passage(m) for m in (o.lead.web or {}).get("mentions") or [])
    ][:MAX_REGULATED_LOOKUPS]
    if not eligible:
        return
    targets: list[tuple[Any, ...]] = []
    by_id: dict[str, IdentityOutcome] = {}
    for o in eligible:
        ticker, venue = _line_on(o, _REGULATED_VENUES)
        cik = None
        if venue == "US":
            try:
                async with gate:
                    row, _r = await find_listing(
                        name=o.name, ticker=ticker, venue="US", cfg=cfg, fetcher=fetcher)
                cik = getattr(row, "cik", None)
            except Exception:  # noqa: BLE001
                cik = None
        lead_id = str(id(o.lead))
        by_id[lead_id] = o
        if venue in _REGULATED_VENUES and (venue != "US" or cik):
            targets.append((lead_id, o.name, ticker, venue, cik))
        else:
            o.lead.web = {**(o.lead.web or {}), "regulated_documents": {
                "read": False,
                "reason": "no_regulated_source_for_venue" if venue not in _REGULATED_VENUES
                else "no_sec_registrant_found",
                "venue": venue,
            }}
    if not targets:
        return
    result = await read_regulated_documents(intent, targets, cfg=cfg, fetcher=fetcher, gate=gate)
    for lead_id, o in by_id.items():
        status = result.status.get(lead_id)
        if status is None:
            continue
        entries = result.by_lead.get(lead_id) or []
        web = dict(o.lead.web or {})
        web["regulated_documents"] = {**status, "passages": len(entries)}
        if entries:
            web["mentions"] = [*entries, *(web.get("mentions") or [])][:MAX_OFFICIAL_MENTIONS]
        o.lead.web = web


#: ADR-128 — a sentence of the registrant's own "Item 1. Business".
METHOD_SEC_BUSINESS = "sec_business_statement"
MAX_RECALL_FILINGS = 20


async def _attach_recall_filings(
    outcomes: list[IdentityOutcome], *, intent: Any, cfg: Any, fetcher: Any, gate: Any,
) -> None:
    """ADR-128. For each VERIFIED recalled lead no fetched page ties to the theme: the
    business section of its newest annual report, read from EDGAR, and the sentence in
    which the registrant says it is or makes what the thesis asks for. Never raises."""
    if cfg is None:
        from app.core.config import settings as cfg  # noqa: PLW0127
    if not getattr(cfg, "v3_discovery_recall_filing_enabled", False):
        return
    from app.services.discovery import admission as adm
    from app.services.discovery import sec_business as sb
    from app.services.discovery.screening import _terms
    from app.services.web_research.discovery_stage import passage_ref

    terms = _terms(intent)
    if not terms or not sb.enabled(cfg):
        return

    async def _one(o: IdentityOutcome) -> None:
        cik = sb.issuer_cik(o)
        web = dict(o.lead.web or {})
        if cik is None:
            o.lead.web = {**web, "issuer_filing": {"read": False,
                                                   "reason": "no_sec_registrant_found"}}
            return
        try:
            async with gate:
                section, _n = await sb.sec_business_section(cik, cfg=cfg, fetcher=fetcher)
            found = sb.self_description(section.text, terms, name=o.name or o.lead.name
                                        ) if section else None
        except Exception as exc:  # noqa: BLE001 - one issuer costs that lead only
            o.lead.web = {**web, "issuer_filing": {"read": False,
                                                   "reason": type(exc).__name__[:60]}}
            return
        sic = sb.sic_of(cik) if getattr(cfg, "v3_discovery_recall_sic_enabled", False) else None
        sic_term = sb.sic_match(terms, sic) if found is None else None
        if sic_term is not None and sic is not None:
            # ADR-129: the regulator's own industry code, labelled as such.
            o.lead.web = {**web, "issuer_filing": {
                "read": section is not None, "url": section.url if section else None,
                "reason": "no_statement_of_the_theme"},
                "sec_sic": {"code": sic[0], "description": sic[1], "term": sic_term,
                            "url": f"https://{sb.SEC_DATA_HOST}/submissions/"
                                   f"CIK{int(cik):010d}.json"}}
            return
        if section is None or found is None:
            o.lead.web = {**web, "issuer_filing": {
                "read": section is not None, "url": section.url if section else None,
                "reason": ("no_statement_of_the_theme" if section
                           else "no_readable_annual_report")}}
            return
        term, sentence = found
        passage = _safe_text(sentence, 480) or ""
        ref = passage_ref(section.url.split("/")[-2], passage)  # the accession number
        web["mentions"] = [{
            "evidence_id": ref, "passage_ref": ref, "kind": "paragraph",
            "method": METHOD_SEC_BUSINESS, "source_class": "regulatory_filing",
            "issuer_origin": True, "url": section.url, "domain": sb.SEC_ARCHIVE_HOST,
            "hosts": [], "dimensions": ["theme_relevance"], "theme_terms": [term],
            "catalyst_terms": [], "risk_terms": [], "passage": passage,
            "injection_suspect": False, "query_id": None, "fetch_attempt_id": None,
            "regulated_document": {"document_id": section.url.split("/")[-2],
                                   "content_hash": None, "headline": f"Form {section.form}",
                                   "published_at": section.filed, "venue": "US",
                                   "source_system": "regulator_filing"},
        }, *(web.get("mentions") or [])][:MAX_OFFICIAL_MENTIONS]
        web["issuer_filing"] = {"read": True, "url": section.url, "form": section.form,
                                "filed": section.filed}
        o.lead.web = web

    await asyncio.gather(*(_one(o) for o in [
        o for o in outcomes
        if o.verified and o.lead.discovery_mode == "model_recall"
        and not any(adm.is_a3_passage(m) for m in (o.lead.web or {}).get("mentions") or [])
    ][:MAX_RECALL_FILINGS]))


#: Venues with an authoritative, permitted document source: SEC EDGAR, the ASX announcements
#: platform and the FCA National Storage Mechanism (LSE-listed issuers it covers). TSX/TSXV
#: (SEDAR+ is behind a bot manager) and AIM-only issuers (LSE RNS terms forbid scripted
#: access) have none: they are recorded, not guessed.
_REGULATED_VENUES = ("US", "AU", "ASX", "LSE")


async def _attach_independent_matches(
    outcomes: list[IdentityOutcome],
    passages: list[dict[str, Any]],
    *,
    cfg: Any,
    fetcher: Any,
    gate: Any,
) -> None:
    """Path B. For each VERIFIED search-found lead without independent theme evidence, find
    the run's fetched theme passages (independent source classes only) that unambiguously
    identify it through the entity master. Never raises; leaves a trace on every lead."""
    from app.services.discovery import admission as adm
    from app.services.discovery import entity_match as em
    from app.services.discovery.official_domains import relations_for, resolve_entity

    eligible = [
        o for o in outcomes
        if o.verified and o.lead.discovery_mode == "search"
        and not _has_independent_theme_passage(o)
    ]
    if not eligible:
        return
    # A list is not evidence about any one company in it: a paragraph that annotates three or
    # more listings (ticker/venue tags) or names three or more of this run's verified
    # companies is a price list, a watch list or stuffing — it admits nobody.
    verified_names = [em._fold(" ".join(em._tokens(o.name or ""))) for o in outcomes
                      if o.verified and o.name]

    def _is_a_list(text: str) -> bool:
        if len(em._LISTING_TAG.findall(text)) >= 3:
            return True
        folded = em._fold(text)
        return sum(1 for n in verified_names if n and em._phrase(folded, n)) >= 3

    usable = [
        p for p in passages
        if not _is_a_list(str(p.get("passage") or ""))
        and p.get("passage_ref") and adm.is_acceptable_source(
            p.get("source_class"), p.get("domain"), p.get("hosts") or ()
        ) and p.get("source_class") not in adm.ISSUER_ORIGIN_CLASSES
        and not _is_issuer_paid_host(p.get("domain"), p.get("hosts") or ())
    ]

    async def one(outcome: IdentityOutcome) -> None:
        try:
            async with gate:
                entity = await resolve_entity(
                    ticker=outcome.ticker, venue=outcome.exchange, name=outcome.name, cfg=cfg,
                    fetcher=fetcher,
                )
            # The master is built from the VERIFIED legal name only: a search- or
            # model-supplied label that the identity match merely tolerated is not a name
            # the exchange recognises (review M2).
            names = (outcome.name,) if outcome.name else ()
            own_domains = _issuer_domains_of(outcome)
            shared_name = bool(names) and any(
                " ".join(em._tokens(names[0])) == " ".join(em._tokens(o.name or ""))
                for o in outcomes if o is not outcome and o.name
            )
            master = em.EntityMaster(
                names=names, ticker=outcome.ticker, venue=outcome.exchange, isin=entity.isin,
                lei=entity.lei, cik=entity.cik, registration_numbers=entity.registration_numbers,
                projects=tuple(relations_for(outcome.ticker, outcome.exchange))
                + tuple(_page_relations(outcome)),
            )
            others = [
                " ".join(em._tokens(n)) for o in eligible if o is not outcome for n in
                (o.name,) if o.name
            ]
            kept: list[dict[str, Any]] = []
            seen = {m.get("passage_ref") for m in ((outcome.lead.web or {}).get("mentions") or [])}
            for p in usable:
                if len(kept) >= MAX_INDEPENDENT_MATCHES:
                    break
                if p["passage_ref"] in seen:
                    continue
                # Review M1: the issuer's own subdomains (news., media., press.) and any
                # host it is known to control are never independent of it.
                if _on_domains(p.get("domain"), p.get("hosts") or (), own_domains):
                    continue
                hit = em.match_entity(p["passage"], master)
                if hit is None:
                    continue
                # Review M2: a legal name that another entity in this run shares needs an
                # anchor (venue-tagged ticker or hard identifier), however full the name.
                if shared_name and not hit.anchors:
                    continue
                folded = em._fold(p["passage"])
                if hit.method == "project" and any(
                    o and em._phrase(folded, o) for o in others
                ):
                    continue  # another listed company's name sits in the same passage
                kept.append({
                    "evidence_id": p.get("chunk_id") or p["passage_ref"],
                    "passage_ref": p["passage_ref"], "kind": "paragraph",
                    "method": "independent_name_match", "source_class": p["source_class"],
                    "url": p["url"], "domain": p["domain"], "hosts": p.get("hosts") or [],
                    "dimensions": ["theme_relevance"], "theme_terms": p["theme_terms"][:6],
                    "catalyst_terms": [], "risk_terms": [], "passage": p["passage"],
                    "injection_suspect": False, "query_id": p.get("query_id"),
                    "fetch_attempt_id": p.get("attempt_id"),
                    "entity_match": {
                        "method": hit.method, "matched": hit.matched,
                        "anchors": list(hit.anchors),
                        "relationship": (
                            {"project": hit.relation.project,
                             "source_url": hit.relation.source_url,
                             "document_id": hit.relation.document_id,
                             "source_class": hit.relation.source_class}
                            if hit.relation else None
                        ),
                    },
                })
            web = dict(outcome.lead.web or {})
            web["independent_match"] = {"passages_checked": len(usable), "matched": len(kept)}
            if kept:
                web["mentions"] = [*(web.get("mentions") or []), *kept][:MAX_OFFICIAL_MENTIONS + 6]
            outcome.lead.web = web
        except Exception:  # noqa: BLE001 - an unmatched lead stays where it was
            return

    await asyncio.gather(*(one(o) for o in eligible), return_exceptions=True)


def _issuer_domains_of(outcome: IdentityOutcome) -> tuple[str, ...]:
    """Every domain the lead is known (or only suspected) to control."""
    web = outcome.lead.web or {}
    found = [d.get("domain") for d in (web.get("official_domains") or [])]
    found += [d.get("domain") for d in (web.get("domain_candidates") or [])]
    return tuple(str(d).lower() for d in found if d)


def _on_domains(domain: Any, hosts: Any, owned: tuple[str, ...]) -> bool:
    """``domain`` / any host is one of ``owned`` or a subdomain of one."""
    if not owned:
        return False
    for h in (domain, *tuple(hosts or ())):
        h = str(h or "").lower().removeprefix("www.")
        if h and any(h == o or h.endswith("." + o) for o in owned):
            return True
    return False


def _is_issuer_paid_host(domain: Any, hosts: Any) -> bool:
    """A PR wire / exchange announcement mirror publishes the ISSUER's words (spec §14.2)."""
    from app.services.web_research.trust import PR_WIRE_HOSTS

    return _on_domains(domain, hosts, tuple(PR_WIRE_HOSTS))


def _page_relations(outcome: IdentityOutcome) -> list[Any]:
    """Company↔project relationships the ISSUER's own official-page passages state."""
    from app.services.discovery import entity_match as em

    toks = [t for t in em._distinctive(em._tokens(outcome.name or "")) if t]
    out: list[Any] = []
    for m in ((outcome.lead.web or {}).get("mentions") or []):
        if m.get("method") != "official_domain_page":
            continue
        out.extend(em.relations_from_document(
            str(m.get("passage") or ""), name_tokens=toks, document_id=m.get("passage_ref"),
            url=m.get("url"), source_class=str(m.get("source_class") or "company_web_page"),
        ))
    return out


def _needs_official_domain(outcome: IdentityOutcome, *, provenance: bool = True) -> bool:
    """A verified lead that search surfaced (A1) and that no acceptable source yet ties to the
    theme: its own official page may."""
    from app.services.discovery import admission as adm

    if not outcome.verified or outcome.lead.discovery_mode not in ("search", "model_recall"):
        return False
    if not provenance:
        return False
    mentions = (outcome.lead.web or {}).get("mentions") or []
    return not any(adm.is_a3_passage(m) for m in mentions)


async def _attach_official_domains(
    outcomes: list[IdentityOutcome],
    *,
    cfg: Any,
    fetcher: Any,
    gate: Any,
    session: Any = None,
    intent: Any = None,
    ctx: Any = None,
    web_deps: Any = None,
    progress: Any = None,
    executed_query_ids: Any = (),
) -> None:
    """Establish each qualifying lead's official domain from INDEPENDENT sources, then READ
    that official page and record its theme passages. Never raises; a lead whose domain
    cannot be established, or whose page cannot be read, keeps the evidence it had.

    The page's passages are the company's own words on a domain the platform verified as the
    company's: they may satisfy A3 (theme evidence) and are never independent corroboration.
    """
    from app.services.discovery import admission as adm
    from app.services.discovery.directories import find_listing
    from app.services.discovery.official_domains import establish_official_domains

    # The strict name guard (search leads) runs BEFORE any spend: a lead it will demote to a
    # name mismatch must not cost fetches or carry an official domain.
    guarded = [
        _strict_name_guard(o) if o.lead.discovery_mode == "search" else o for o in outcomes
    ]
    qualifying = [
        o for o in guarded
        if _needs_official_domain(
            o,
            provenance=(
                o.lead.discovery_mode == "search"
                and adm.search_lead_has_provenance(o.lead.web, executed_query_ids)
            ) or o.lead.discovery_mode == "model_recall",
        )
    ]
    # Search-found leads are the ones that can be ADMITTED: they take the lookup budget first,
    # so a model-recalled name (which can never be admitted on this path) cannot starve them.
    qualifying.sort(key=lambda o: o.lead.discovery_mode != "search")
    todo = qualifying[:MAX_OFFICIAL_DOMAIN_LOOKUPS]
    # A lead that qualified but was not looked up says so, instead of silently carrying nothing.
    for o in qualifying[MAX_OFFICIAL_DOMAIN_LOOKUPS:]:
        o.lead.web = {
            **(o.lead.web or {}),
            "official_page": {"read": False, "reason": "lookup_cap", "passages": 0},
        }

    async def one(outcome: IdentityOutcome) -> None:
        async with gate:
            cik = None
            # The SEC registrant record names the issuer's website: read it through the US
            # line when the issuer has one, even when its home line is primary (ADR-061).
            ticker, venue = _line_on(outcome, ("US",))
            if venue == "US":
                row, _reason = await find_listing(
                    name=outcome.name, ticker=ticker, venue="US", cfg=cfg,
                    fetcher=fetcher,
                )
                cik = getattr(row, "cik", None)
            found = await establish_official_domains(
                ticker=ticker, venue=venue or outcome.exchange, verified=outcome.verified,
                cik=cik, cfg=cfg, fetcher=fetcher, name=outcome.name,
            )
        if found:
            outcome.lead.web = {
                **(outcome.lead.web or {}),
                "official_domains": [d.to_dict() for d in found],
            }

    await asyncio.gather(*(one(o) for o in todo), return_exceptions=True)

    # Read each established official page, one at a time (a shared session).
    if session is None or ctx is None:
        return
    targets: list[tuple[Any, ...]] = []
    by_id: dict[str, IdentityOutcome] = {}
    candidates: dict[str, Any] = {}
    for o in todo:
        domains = (o.lead.web or {}).get("official_domains") or []
        if domains:
            targets.append((
                o.lead.lead_id, str(domains[0]["domain"]), o.name or o.lead.name or "",
                o.ticker or "",
            ))
            by_id[o.lead.lead_id] = o
            continue
        # No independently established domain: a candidate site seen in this lead's own search
        # results may still PROVE itself by printing a hard identifier of the verified entity
        # (LEI / ISIN / company number from GLEIF or the exchange) beside a compatible legal
        # name. The page, not the hostname, is the proof — and an unproven page is discarded.
        entity = await _hard_identifier_entity(o, cfg=cfg, fetcher=fetcher)
        if entity is None:
            continue
        for host in _candidate_hosts(o)[:MAX_CANDIDATE_SITES]:
            targets.append((o.lead.lead_id, host, o.name or o.lead.name or "",
                            o.ticker or "", entity))
        by_id[o.lead.lead_id] = o
        candidates[o.lead.lead_id] = entity
    for o in todo:
        if o.lead.lead_id not in by_id:
            o.lead.web = {
                **(o.lead.web or {}),
                "official_page": {"read": False, "reason": "domain_not_established", "passages": 0},
            }
    if not targets:
        return
    from app.services.web_research.discovery_stage import read_official_pages

    pages = await read_official_pages(
        session, intent, targets, ctx, cfg=cfg, deps=web_deps, progress=progress
    )
    for lead_id, status in pages.status.items():
        outcome = by_id.get(lead_id)
        if outcome is None:
            continue
        proof = status.get("domain_proof")
        if proof and proof.get("status", "verified_official") != "verified_official":
            outcome.lead.web = {
                **(outcome.lead.web or {}), "domain_candidates": [proof],
            }
        elif proof:
            from app.services.discovery.official_domains import OfficialDomain

            outcome.lead.web = {
                **(outcome.lead.web or {}),
                "official_domains": [OfficialDomain(
                    proof["domain"], proof["method"], proof.get("source_url"), proof.get("detail"),
                    proof.get("verified_at"), method=proof["method"],
                    source_class=proof.get("source_class"),
                    matched_entity=proof.get("matched_entity"),
                    matched_identifiers=proof.get("matched_identifiers"),
                    confidence=proof.get("confidence"),
                    status=proof.get("status", "verified_official"),
                ).to_dict()],
            }
        web = dict(outcome.lead.web or {})
        entries = pages.by_lead.get(lead_id) or []
        # The issuer's passages first: they are the ones A3 may rest on, and a cap must not
        # drop them in favour of older passages.
        web["mentions"] = [*entries, *(web.get("mentions") or [])][:MAX_OFFICIAL_MENTIONS]
        # EVERY attempt leaves a trace, so a reader can follow query → entity → listing →
        # official domain → fetched page → passage, and see where it stopped.
        web["official_page"] = {**status, "passages": len(entries)}
        outcome.lead.web = web


def _admission_state(identity: IdentityOutcome) -> str | None:
    return ((identity.lead.web or {}).get("admission") or {}).get("state")


def _web_block(
    identity: IdentityOutcome,
    eligibility: cons.Eligibility,
    corroboration: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    from app.services.discovery import admission as adm

    lead = identity.lead
    has_admission = bool(((lead.web or {}).get("admission") or {}).get("state"))
    if lead.web and (lead.discovery_mode == "search" or has_admission):
        found = dict(lead.web)
        found.setdefault("discovery_mode", lead.discovery_mode)
        # Evidence ids use the passages as A3 saw them (issuer pages upgraded).
        found["mentions"] = _a3_mentions(lead, identity.name)
        found["admission"] = adm.apply_a4(
            dict(found.get("admission") or {}), status=eligibility.status,
            reasons=eligibility.reasons,
        )
        return found
    corr = (
        corroboration.get(dedup_key(identity.ticker, identity.exchange) or "")
        or corroboration.get(normalised_name(identity.name))
        or lead.web
    )
    labelled = adm.decide(
        discovery_mode=lead.discovery_mode,
        has_provenance=False,
        identity_verified=True,
        mentions=_a3_mentions(
            CompanyLead(name=identity.name or lead.name, ticker=lead.ticker,
                        exchange_raw=lead.exchange_raw, country=None, listing_source_url=None,
                        evidence_url=None, why=None, source=lead.source, web=corr),
            identity.name,
        ) if corr else [],
        lead_source=lead.source,
    )
    block: dict[str, Any] = {
        "schema": "discovery_web_lead/1",
        "discovery_mode": lead.discovery_mode or lead.source,
        "admission": adm.apply_a4(labelled.to_dict(), status=eligibility.status,
                                  reasons=eligibility.reasons),
    }
    if corr:
        block["corroborated_by_search"] = {
            "sightings": (corr.get("sightings") or [])[:4],
            "mentions": _a3_mentions(
                CompanyLead(name=identity.name or lead.name, ticker=lead.ticker,
                            exchange_raw=lead.exchange_raw, country=None,
                            listing_source_url=None, evidence_url=None, why=None,
                            source=lead.source, web=corr),
                identity.name,
            )[:6],
        }
    return block


def _make_record(
    identity: IdentityOutcome,
    results: list[cons.ConstraintResult],
    eligibility: cons.Eligibility,
    screening: ScreeningResult | None,
    corroboration: dict[str, dict[str, Any]],
    web_on: bool,
) -> CandidateRecord:
    return CandidateRecord(
        identity, results, eligibility, screening, _provenance(identity),
        identity.lead.registry_item,
        web=_web_block(identity, eligibility, corroboration) if web_on else None,
    )


def _record_state(record: CandidateRecord) -> str | None:
    return ((record.web or {}).get("admission") or {}).get("state")


def _path_funnel(
    records: list[CandidateRecord], also: list[CandidateRecord], rejected: list[IdentityOutcome],
    entity_candidates: int, web_summary: dict[str, Any],
) -> dict[str, Any]:
    """Where search-found recall goes: one count per stage, so a lead's disappearance is
    attributable. Counts SEARCH-found leads only (the curated registry is not the question)."""
    webs: list[dict[str, Any]] = []
    for r in [*records, *also]:
        w = r.web or {}
        if w.get("discovery_mode") == "search":
            webs.append(w)
    for o in rejected:
        w = o.lead.web or {}
        if o.lead.discovery_mode == "search":
            webs.append(w)

    def with_method(w: dict[str, Any], method: str) -> bool:
        return any(m.get("method") == method for m in w.get("mentions") or [])

    results = (web_summary.get("results") or {}).get("seen")
    fetched = (web_summary.get("fetch") or {}).get("fetched")
    verified = [w for w in webs if (w.get("admission") or {}).get("rules", {}).get("A2", {})
                .get("passed")]
    admitted = [w for w in webs if (w.get("admission") or {}).get("state") == "admitted"]

    def route(w: dict[str, Any]) -> str:
        if with_method(w, "official_domain_page"):
            return "A"
        if with_method(w, "regulated_document_passage"):
            return "C"
        if with_method(w, "independent_name_match"):
            return "B"
        return "search_mention"

    routes: dict[str, int] = {}
    for w in admitted:
        routes[route(w)] = routes.get(route(w), 0) + 1
    return {
        "search_results": results,
        "pages_fetched": fetched,
        "entity_candidates": entity_candidates,
        "listing_verified": len(verified),
        "regulated_documents_acquired": sum(
            int((w.get("regulated_documents") or {}).get("documents") or 0) for w in webs),
        "path_c_qualified": sum(1 for w in webs if with_method(w, "regulated_document_passage")),
        "official_domains_resolved": sum(1 for w in webs if w.get("official_domains")),
        "path_a_qualified": sum(1 for w in webs if with_method(w, "official_domain_page")),
        "path_b_qualified": sum(1 for w in webs if with_method(w, "independent_name_match")),
        "final_admitted": len(admitted),
        "admitted_by_route": routes,
    }


def _admission_summary(
    records: list[CandidateRecord], also: list[CandidateRecord], rejected: list[IdentityOutcome]
) -> dict[str, Any]:
    states: dict[str, int] = {}
    for r in [*records, *also]:
        state = _record_state(r) or "unknown"
        states[state] = states.get(state, 0) + 1
    codes: dict[str, int] = {}
    for o in rejected:
        admission = (o.lead.web or {}).get("admission")
        if admission:
            for code in admission.get("codes") or []:
                codes[str(code)] = codes.get(str(code), 0) + 1
    for r in also:
        for code in ((r.web or {}).get("admission") or {}).get("codes") or []:
            codes[f"also_surfaced:{code}"] = codes.get(f"also_surfaced:{code}", 0) + 1
    novel = sum(
        1 for r in records
        if r.identity.lead.discovery_mode == "search" and (r.web or {}).get("novel")
        and r.eligibility.status != cons.EXCLUDED
    )
    return {"by_state": states, "rejected_codes": dict(sorted(codes.items())),
            "novel_candidates": novel}


def _provenance(identity: IdentityOutcome) -> dict[str, Any]:
    lead = identity.lead
    return {
        "discovery_source": lead.source,
        "discovery_mode": lead.discovery_mode,
        "discovery_query": lead.discovery_query,
        "source_url": lead.evidence_url or lead.listing_source_url,
        "why": _safe_text(lead.why, 300),
        "verified_identity_source": (identity.listing_source or {}).get("url")
        or (identity.listing_source or {}).get("registry"),
        "identity_status": identity.status,
        "provider": lead.provider,
    }


def _safe_text(text: str | None, limit: int) -> str | None:
    from app.services.discovery.screening import _safe

    return _safe(text, limit)


def _theme_verified(record: CandidateRecord) -> bool:
    """A search lead's theme evidence is verified: the issuer's own text, an independent
    source, or several, name the requested theme (``discovery.admission``)."""
    from app.services.discovery.admission import THEME_INSUFFICIENT

    admission = (record.web or {}).get("admission") or {}
    status = (admission.get("theme_evidence") or {}).get("status")
    return bool(status) and status != THEME_INSUFFICIENT


def universe_item(record: CandidateRecord, intent: DiscoveryIntent) -> dict[str, Any]:
    """A shortlist entry in the SAME shape as a curated universe item, plus ``v319``."""
    identity = record.identity
    item = dict(record.registry_item or {})
    industry_result = next((r for r in record.results if r.key == "industry"), None)
    item.update(
        {
            "ticker": identity.ticker,
            "exchange": identity.exchange,
            "company_name": identity.name,
            # The ISSUER's country (ADR-061): a French company whose only verified line is
            # its Nasdaq ADS is French. The venue's own geography stays in ``v319.identity``.
            "country": identity.domicile_country or identity.listing_country
            or item.get("country"),
            "region": region_for_country(identity.domicile_country)
            or identity.listing_region,
            # A registry theme is the registry's classification. A search lead carries the
            # thesis theme it was searched for, marked UNVERIFIED unless its theme evidence
            # is (ADR-070): found by a thesis query is weak evidence of fit, not none, and
            # not the same as the issuer saying so.
            "theme": item.get("theme") or (intent.themes[0] if intent.themes else None),
            "theme_unverified": (
                not item.get("theme") and bool(intent.themes) and not _theme_verified(record)
            ),
            "matched_keywords": list((industry_result.value or {}).get("matched") or [])
            if industry_result and industry_result.value else [],
            "relevance_reason": (industry_result.basis if industry_result else None)
            or identity.lead.why,
            "universe_source": item.get("universe_source")
            or ("external_discovery" if identity.lead.source == "external_search"
                else identity.lead.source),
            "source_tier": item.get("source_tier")
            or (identity.listing_source or {}).get("tier"),
            "v319": record.to_dict(),
        }
    )
    return item


__all__ = [
    "CandidateRecord",
    "STAGE_KEY",
    "StageResult",
    "evaluate",
    "run_dynamic_stage",
    "universe_item",
]
