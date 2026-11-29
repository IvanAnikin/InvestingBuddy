"""External company discovery: LEADS, never candidates — V3.19.4.

THE LIMIT THIS REMOVES
======================
A discovery universe could only ever contain the ~60 companies hard-coded in
``THEME_COMPANY_REGISTRY``: a "European luxury" run returned the same eight names every
time, a "gallium and germanium" run returned US copper miners, and the V3.18 peer set was
"whatever the platform already holds". Nothing the platform did not already know could be
researched.

WHAT THIS DOES
==============
Asks the configured external research provider's MODEL — a plain JSON completion with
**no web access** (``_ask``; since V3.19.10 this is model RECALL, not a search: the
provider's builtin web search stopped issuing queries on 2026-09-26) — for listed
companies that fit the Discovery Intent, a bounded number of times, and parses its answer
into ``CompanyLead``s labelled ``discovery_mode="model_recall"``. Nothing here searches
the web, and no lead from this module may ever be labelled ``search`` (spec §22.3).

A lead is a CLAIM that a company exists, is listed, and fits. It is not a candidate:
``discovery.identity`` must verify the listing on a page the platform fetches itself before
a lead can enter a universe. So a lead may come from anywhere the provider went — an
aggregator, a news article, the model's recall — because nothing here is trusted.

WHAT IS SENT OUT
================
Queries are built from the intent's CLOSED vocabulary (theme labels, material names,
region names, size words) and, for a free-form segment (V3.21.1, ADR-107), from its
SANITISED segment terms and synonyms only — never from the user's raw text, the same rule
V3.18 applied to thesis questions: what a user typed is theirs. A segment term is a
bounded string of letters, digits, spaces and hyphens extracted deterministically
(``market_thesis_parser.extract_segment_terms``); the free text itself never travels.
"""

from __future__ import annotations

import json
import re
import uuid
from dataclasses import asdict, dataclass, field
from typing import Any

from app.services.discovery.intent import SOFT, DiscoveryIntent

#: Hard ceilings (spec §7). Settings may narrow them, never widen past these.
HARD_MAX_LEAD_QUERIES = 8
HARD_MAX_RAW_LEADS = 100
DEFAULT_MAX_LEAD_QUERIES = 4
DEFAULT_MAX_RAW_LEADS = 60
#: Companies asked for per query — enough to find the long tail, few enough to answer
#: inside one output budget.
COMPANIES_PER_QUERY = 8

COMPANY_LEAD_SYSTEM_PROMPT = (
    "You are a research contractor for an evidence-first investment research platform. "
    "Your job is to FIND publicly listed companies that match a research brief. You are not "
    "recommending anything; every company you name will be independently verified.\n"
    'Return JSON: {"companies": [{"legal_name": str, "ticker": str, "exchange": str, '
    '"country": str|null, "listing_source_url": str|null, "evidence_url": str|null, '
    '"why": str}]}.\n'
    "Rules you must follow:\n"
    "- Only companies whose shares are CURRENTLY listed on a stock exchange. No private "
    "companies, no delisted companies, no ETFs or funds.\n"
    "- `ticker` and `exchange` exactly as the exchange lists them (e.g. exchange 'Euronext "
    "Paris', 'ASX', 'TSX Venture', 'London Stock Exchange AIM', 'Nasdaq', 'NYSE'). If you "
    "are not sure of the ticker, omit the company rather than guessing.\n"
    "- `listing_source_url`: a page on the EXCHANGE's own website, or on the COMPANY's own "
    "investor-relations website, that states the ticker. Not a news article, not a data "
    "aggregator. Null if you are not sure of it.\n"
    "- `evidence_url`: a page (ideally the company's own) that shows why it matches the "
    "brief. `why`: one sentence, the words that page uses.\n"
    "- Prefer smaller and less-covered companies over household names when the brief asks "
    "for smaller companies; include every good match you find, not only famous ones.\n"
    "- Every company in the list must match the WHOLE brief, its size included. Never list "
    "a company to say that it does not match, is too large or was left out: leave it out "
    "of the JSON silently.\n"
    "- Do not invent anything. An empty list is an acceptable answer."
)

#: ADR-121 (run daf17cee): 14 of 16 named companies carried "Omitted: market
#: capitalisation above USD 2 billion" — the model listing what it left OUT. Such a name
#: is not a suggestion. It stays a lead (the model's size is not evidence: it "omitted"
#: one company that is inside the mandate) but comes last, without that reason.
_OMITTED_RE = re.compile(
    r"^\s*(?:omitted|excluded|not\s+included|left\s+out|skipped|does\s+not\s+match)\b", re.I)
#: The follow-up names what is already known, so the model spends its answer elsewhere.
MAX_FOLLOWUP_NAMES = 30
_NAME_UNSAFE_RE = re.compile(r"[^\w\s.&'\-]+")

_THEME_WORDS: dict[str, str] = {
    "luxury_goods": "luxury goods (fashion and leather goods, jewellery, watches, eyewear, "
    "cosmetics and fragrances, premium spirits, luxury retail)",
    "critical_materials": "critical and strategic materials",
    "mining_materials": "mining, processing and refining",
    "defense": "defence and aerospace",
    "semiconductors": "semiconductors and semiconductor equipment",
    "nuclear_energy": "nuclear energy and uranium",
    "grid_electrification": "power grid and electrification equipment",
    "robotics_automation": "robotics and industrial automation",
    "biotech_pharma": "biotechnology and pharmaceuticals",
    "healthcare_technology": "medical imaging and healthcare technology",
    "banks_fintech": "banks and fintech",
    "ai_infrastructure": "AI infrastructure and data centres",
}
_SIZE_WORDS: dict[str, str] = {
    "micro_cap": "micro-cap (market capitalisation below USD 300 million)",
    "small_cap": "small-cap (market capitalisation USD 300 million to 2 billion)",
    "mid_cap": "mid-cap (USD 2 to 10 billion)",
    "large_cap": "large-cap (above USD 10 billion)",
    "mega_cap": "mega-cap (above USD 200 billion)",
}
_END_MARKET_WORDS: dict[str, str] = {
    "semiconductors": "semiconductors",
    "ai_data_centres": "AI hardware and data centres",
    "electric_vehicles": "electric vehicles and batteries",
    "electrification": "electrification",
    "defence": "defence",
    "renewables": "renewable energy",
    "nuclear_energy": "nuclear energy",
}
_CATALYST_WORDS: dict[str, str] = {
    "permitting": "permitting milestones",
    "government_funding": "government funding or grants",
    "offtake": "offtake agreements",
    "production": "production start or ramp-up",
    "contracts": "contract awards",
    "orders": "orders",
    "regulatory_approval": "regulatory approvals",
}


@dataclass(frozen=True)
class LeadQuery:
    text: str
    focus: str
    geography: str


@dataclass
class CompanyLead:
    name: str
    ticker: str | None
    exchange_raw: str | None
    country: str | None
    listing_source_url: str | None
    evidence_url: str | None
    why: str | None
    source: str  # external_search | curated_registry | platform_registry
    discovery_query: str | None = None
    provider: str | None = None
    task_id: str | None = None
    lead_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    #: Carried for registry-sourced leads: the curated/held classification.
    registry_item: dict[str, Any] | None = None
    #: How the lead was produced: ``model_recall`` (no retrieval) or ``search``.
    discovery_mode: str | None = None
    #: Open-web W6b: the lead's search provenance (``discovery_web_lead/1`` — sightings,
    #: mention passages, evidence ids). Set ONLY by the web stage, and only for a lead a
    #: fetched page named; ``None`` for every other source.
    web: dict[str, Any] | None = None
    #: ADR-061 — every listed security ONE source named for this issuer, in the order
    #: printed (``[{"ticker": "ALCLS", "venue_raw": "Euronext Growth"}, {"ticker": "CLLS",
    #: "venue_raw": "NASDAQ"}]``). Each is verified on its own venue; never collapsed into
    #: one ticker. ``None`` when only ``ticker`` / ``exchange_raw`` were observed.
    securities: list[dict[str, Any]] | None = None

    def to_dict(self) -> dict[str, Any]:
        out = asdict(self)
        return {k: v for k, v in out.items() if v not in (None, "", [], {})}


@dataclass
class LeadDiscoveryResult:
    available: bool
    leads: list[CompanyLead] = field(default_factory=list)
    queries: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    consumption: list[Any] = field(default_factory=list)  # ConsumptionUnits per call


def _bounded(value: Any, default: int, hard: int) -> int:
    try:
        n = int(value) if value else default
    except (TypeError, ValueError):
        n = default
    return max(1, min(n, hard))


def _usd_amount(amount: float) -> str:
    if amount >= 1e9:
        return f"USD {amount / 1e9:g} billion"
    return f"USD {amount / 1e6:g} million"


def plan_lead_queries(intent: DiscoveryIntent, *, max_queries: int) -> list[LeadQuery]:
    """Bounded queries from the intent's closed vocabulary. Deterministic."""
    focus_parts: list[str] = []
    if intent.materials:
        names = [m.replace("_", " ") for m in intent.materials]
        # Materials in groups of three: one query per group keeps each answer focused.
        groups = [names[i : i + 3] for i in range(0, len(names), 3)]
        focus_parts = [
            "companies producing, developing, processing or recycling "
            + ", ".join(group)
            for group in groups
        ]
    else:
        for theme in intent.themes:
            words = _THEME_WORDS.get(theme)
            if words and "companies in " + words not in focus_parts:
                focus_parts.append("companies in " + words)
        # V3.21.1 — a free-form segment: its sanitised terms are the focus, one query
        # per term, synonyms named as alternative wording.
        if not focus_parts and intent.segment_terms:
            synonyms = list(intent.segment_synonyms[:4])
            for term in intent.segment_terms:
                part = "companies in " + term
                if synonyms:
                    part += " (also described as " + ", ".join(synonyms) + ")"
                focus_parts.append(part)
        if not focus_parts and intent.industries:
            focus_parts.append("companies in " + ", ".join(intent.industries[:3]))
    if not focus_parts:
        return []

    geographies = [*intent.regions, *intent.countries] or ["any country"]
    # Several geographies: one query each (a single "Europe or Australia" query answers
    # with the most famous names of the first). One geography: split by focus instead.
    size_clause = ""
    if intent.size is not None and intent.size.max_usd is not None:
        # V3.21.1 (ADR-108) — under a ceiling the NUMBER decides the size; naming bands
        # ("USD 300 million to 2 billion") would cut the micro caps under it.
        size_clause = f" Size: market capitalisation under {_usd_amount(intent.size.max_usd)}."
    elif intent.size is not None:
        bands = [_SIZE_WORDS[b] for b in intent.size.requested if b in _SIZE_WORDS]
        if bands:
            size_clause = (
                " Size: "
                + ("preferably " if intent.size.hardness == SOFT else "")
                + " or ".join(bands)
                + "."
            )
    context = ""
    if intent.end_markets:
        context += " End markets of interest: " + ", ".join(
            _END_MARKET_WORDS.get(m, m) for m in intent.end_markets
        ) + "."
    if intent.catalysts:
        context += " Useful context (not required): " + ", ".join(
            _CATALYST_WORDS.get(c, c) for c in intent.catalysts
        ) + "."

    queries: list[LeadQuery] = []
    pairs = [(f, g) for g in geographies for f in focus_parts]
    for focus, geography in pairs[:max_queries]:
        where = (
            "listed anywhere"
            if geography == "any country"
            else f"headquartered or listed in {geography}"
        )
        queries.append(
            LeadQuery(
                text=(
                    f"Find up to {COMPANIES_PER_QUERY} publicly listed {focus}, {where}."
                    f"{size_clause}{context} Give each company's exact ticker and exchange."
                ),
                focus=focus,
                geography=geography,
            )
        )
    return queries


def parse_company_leads(
    text: str | None, *, query: LeadQuery, provider: str | None, task_id: str | None
) -> tuple[list[CompanyLead], list[str]]:
    """``CompanyLead``s from the provider's JSON answer. Untrusted input; never raises."""
    from app.integrations.deepseek.providers import _json_object

    parsed = _json_object(text)
    if parsed is None:
        return [], ["the provider returned no parseable JSON object"]
    raw = parsed.get("companies")
    if not isinstance(raw, list):
        return [], [f"the provider's answer carried no companies list; keys {sorted(parsed)[:6]}"]
    leads: list[CompanyLead] = []
    for item in raw[: COMPANIES_PER_QUERY * 2]:
        if not isinstance(item, dict):
            continue
        name = _clean(item.get("legal_name") or item.get("name"), 200)
        if not name:
            continue
        leads.append(
            CompanyLead(
                name=name,
                ticker=_clean_ticker(item.get("ticker")),
                exchange_raw=_clean(item.get("exchange"), 80),
                country=_clean(item.get("country"), 80),
                listing_source_url=_clean_url(item.get("listing_source_url")),
                evidence_url=_clean_url(item.get("evidence_url")),
                why=_clean(item.get("why"), 400),
                source="external_search",
                discovery_query=query.text,
                discovery_mode="model_recall",
                provider=provider,
                task_id=task_id,
            )
        )
    return leads, []


def _clean(value: Any, limit: int) -> str | None:
    if value is None:
        return None
    text = re.sub(r"\s+", " ", str(value)).strip()
    return text[:limit] or None


def _clean_ticker(value: Any) -> str | None:
    text = _clean(value, 24)
    if not text:
        return None
    # "ASX: XYZ", "XYZ.AX", "EPA:KER" → the bare symbol; the exchange travels separately.
    text = re.sub(r"^[A-Za-z .]+:\s*", "", text).strip()
    return text.upper() or None


def _clean_url(value: Any) -> str | None:
    text = _clean(value, 600)
    if not text or not text.lower().startswith("https://"):
        return None
    return text.split("#", 1)[0]


def is_omitted(lead: CompanyLead) -> bool:
    """True when the model named this company only to say it was left out."""
    return bool(lead.why and _OMITTED_RE.match(lead.why))


def followup_query(
    query: LeadQuery, leads: list[CompanyLead], *, smaller: bool = False
) -> LeadQuery:
    """The same brief once more, without the companies the model already named.

    ``smaller`` (ADR-123): the brief has a size ceiling, so the second answer is asked to
    go further down in size. Six of the eight names in run 6d562eca were above it.

    Only names from the model's OWN first answer are sent back, reduced to plain
    characters; nothing the platform or the user holds leaves with them.
    """
    names: list[str] = []
    for lead in leads:
        name = " ".join(_NAME_UNSAFE_RE.sub(" ", lead.name).split())[:60]
        if name and name not in names:
            names.append(name)
    listed = "; ".join(names[:MAX_FOLLOWUP_NAMES])
    return LeadQuery(
        text=(query.text + " Already known, do not name them again: " + listed + ". Name "
              "other companies that match the whole brief, including little-known ones."
              + (" Go clearly below the size limit this time: companies much smaller than "
                 "the well-known names of the segment." if smaller else "")),
        focus=query.focus, geography=query.geography,
    )


async def discover_leads(
    intent: DiscoveryIntent,
    *,
    cfg: Any,
    provider: Any = None,
    max_queries: int | None = None,
    max_leads: int | None = None,
) -> LeadDiscoveryResult:
    """Run the bounded lead queries. Never raises; an absent provider is stated."""
    import asyncio

    if provider is None:
        from app.services.agents.routing import research_provider_for

        provider = research_provider_for(cfg)
    if provider is None or getattr(provider, "transport", None) is None:
        return LeadDiscoveryResult(
            available=False,
            warnings=[
                "model-recall company discovery is off: no research-model provider is "
                "configured and enabled (a statement about this platform, not the web; "
                "a live web search, when it ran, is reported separately)"
            ],
        )
    queries = plan_lead_queries(
        intent,
        max_queries=_bounded(
            max_queries if max_queries is not None
            else getattr(cfg, "v3_discovery_max_lead_queries", None),
            DEFAULT_MAX_LEAD_QUERIES,
            HARD_MAX_LEAD_QUERIES,
        ),
    )
    limit = _bounded(
        max_leads if max_leads is not None else getattr(cfg, "v3_discovery_max_raw_leads", None),
        DEFAULT_MAX_RAW_LEADS,
        HARD_MAX_RAW_LEADS,
    )
    result = LeadDiscoveryResult(available=True)
    if not queries:
        result.warnings.append("the intent names nothing a company search can be built from")
        return result

    async def _one(query: LeadQuery) -> tuple[LeadQuery, Any, str | None]:
        try:
            return query, await _ask(provider, query, cfg), None
        except Exception as exc:  # noqa: BLE001 - one failed query costs its leads only
            return query, None, type(exc).__name__

    omitted: list[CompanyLead] = []
    named_keys: set[Any] = set()

    def _take(query: LeadQuery, answer: Any, error: str | None, *, followup: bool
              ) -> list[CompanyLead]:
        """Record one answer; returns every lead it named (also the omitted ones)."""
        record: dict[str, Any] = {"query": query.text, "focus": query.focus,
                                  "geography": query.geography}
        if followup:
            record["followup"] = True
        if error or answer is None:
            record["status"] = "failed"
            record["error"] = error or "no answer"
            result.queries.append(record)
            return []
        leads, warnings = parse_company_leads(
            answer["text"], query=query, provider=answer["provider"], task_id=answer["task_id"]
        )
        record.update(
            status="completed" if not answer["truncated"] else "partial",
            leads=len(leads),
            opened_urls=answer["opened_urls"][:20],
            warnings=warnings + answer["warnings"],
        )
        fresh: list[CompanyLead] = []
        for lead in leads:
            # A follow-up may repeat a name; one answer is one lead.
            keys = {("t", lead.ticker, (lead.exchange_raw or "").lower())
                    if lead.ticker else None, ("n", lead.name.casefold())} - {None}
            if followup and keys & named_keys:
                continue
            named_keys.update(keys)
            fresh.append(lead)
        leads = fresh
        left_out = [x for x in leads if is_omitted(x)]
        if left_out:
            record["omitted_by_model"] = len(left_out)
        result.queries.append(record)
        result.consumption.append(answer["consumption"])
        result.leads.extend(x for x in leads if not is_omitted(x))
        for lead in left_out:
            lead.why = None
        omitted.extend(left_out)
        return leads

    answers = await asyncio.gather(*(_one(q) for q in queries))
    followups: list[LeadQuery] = []
    capped = intent.size is not None and intent.size.max_usd is not None
    for query, answer, error in answers:
        before = len(result.leads)
        named = _take(query, answer, error, followup=False)
        # A thin answer (few companies that match, or a list of what was left out) is
        # asked once more; an empty answer is an answer and is not. Under a size ceiling a
        # full answer is too: the model's idea of size is unreliable, and most of its names
        # may be rejected by the verified one (ADR-123).
        if named and (capped or len(result.leads) - before < COMPANIES_PER_QUERY):
            followups.append(followup_query(query, named, smaller=capped))
    if followups and getattr(cfg, "v3_discovery_recall_followup_enabled", False):
        for query, answer, error in await asyncio.gather(*(_one(q) for q in followups)):
            _take(query, answer, error, followup=True)
    result.leads = [*result.leads, *omitted][:limit]
    return result


async def _ask(provider: Any, query: LeadQuery, cfg: Any) -> dict[str, Any]:
    """One bounded call with the company-lead prompt, measured like any other.

    V3.19.10 — model RECALL through a plain JSON completion. On 2026-09-26 the provider's
    builtin web search stopped issuing searches (every model, every prompt: the tool is
    accepted and never called), and the retrieval path then spent its whole 12,000-token
    output budget reasoning and returned nothing. Leads do not need retrieval to be
    useful: every one is verified against the exchange's OWN directory before it may
    enter a universe (``discovery.identity``), so a recalled name is exactly as
    trustworthy as a searched one — which is to say, not at all until verified. The
    provenance says ``model_recall``.
    """
    from app.integrations.deepseek.providers import _vendor_usage
    from app.services.providers.contracts import ConsumptionUnits

    transport = provider.transport
    timeout = int(cfg.v3_external_search_timeout_seconds)
    response = await transport.complete(
        system=COMPANY_LEAD_SYSTEM_PROMPT
        + "\nAnswer from what you know; you have no web access in this call. Reply in json.",
        user=query.text,
        max_tokens=2000,
        temperature=0.2,
        timeout=min(max(10, timeout), 300),
        json_mode=True,
        # A company list needs no deliberation, and with thinking on the model spent
        # every output token reasoning and returned an empty message (measured
        # 2026-09-26: 4,000 tokens, finish "length", no text; off: 234 tokens).
        thinking=False,
    )
    truncated = (response.finish_reason or "").lower() in {"length", "max_tokens"}
    return {
        "text": response.text,
        "provider": getattr(provider, "provider_id", None),
        "task_id": str(uuid.uuid4()),
        "truncated": truncated,
        "opened_urls": [],
        "mode": "model_recall",
        "warnings": (["the answer was cut off; its list is partial, not exhaustive"]
                     if truncated else []),
        "consumption": ConsumptionUnits(
            model_calls=1,
            model_input_tokens=response.prompt_tokens,
            model_output_tokens=response.completion_tokens,
            cached_tokens=response.cached_tokens,
            by_vendor=(_vendor_usage(response),),
        ),
    }


def leads_to_json(leads: list[CompanyLead]) -> str:
    return json.dumps([lead.to_dict() for lead in leads])


__all__ = [
    "COMPANY_LEAD_SYSTEM_PROMPT",
    "CompanyLead",
    "LeadDiscoveryResult",
    "LeadQuery",
    "discover_leads",
    "parse_company_leads",
    "plan_lead_queries",
]
