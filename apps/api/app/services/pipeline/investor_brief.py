"""V3.23 (ADR-133) — the investor brief block: profile, competitors, relative valuation,
the selection of catalysts and risks, and five checked paragraphs.

Built after the report (``professional_research.investor_brief``) or rebuilt later on a
stored report by an admin (``rebuild_brief_for_report``). Every step is additive: a
failure costs its own part of the block, never the report.

* **Profile** — the SEC submissions record (address, incorporation, SIC code).
* **Competitors** — first the companies the issuer names itself in the "Competition" part
  of 10-K Item 1 (a name must appear verbatim in the passage); then, when fewer than
  ``MIN_ISSUER_NAMED``, companies a model recalls, kept only when the SEC's directory
  lists them under that name and the SEC files them under the subject's industry group
  (the first three SIC digits). Every row carries its origin and evidence; refusals are
  recorded with their reason.
* **Relative valuation** — ``valuation.relative`` over ``valuation.peer_market`` inputs.
* **Price risk** — historical maximum drawdown, Value at Risk, expected shortfall and
  volatility from the share's end-of-day closes (``price_risk``, ADR-134), stored as the
  block's ``price_risk`` and as a platform fact the risks paragraph may cite.
* **Selection** — catalysts that are forward-looking (reported results, compensation
  schedules and duplicates dropped) and risks with a figure or a company-specific subject
  first.
* **Paragraphs** — one model call each, sentence by sentence through
  ``professional_research.validate_sentence`` with a figure check: a figure must appear
  in the findings or platform facts the sentence cites. Platform facts (profile, table,
  competitor list, the issuer's competition passage) carry labels from ``F901`` up and are
  stored in ``facts`` with their source. A paragraph with fewer than ``MIN_SENTENCES``
  kept sentences falls back to deterministic text, or to none.

Flags: ``V3_COMPETITOR_SET_ENABLED``, ``V3_COMPETITOR_RECALL_ENABLED``,
``V3_RELATIVE_VALUATION_ENABLED``, ``V3_BRIEF_NARRATIVE_ENABLED``.
"""

from __future__ import annotations

import json
import logging
import re
import time
from collections.abc import Mapping, Sequence
from datetime import date, datetime, timezone
from typing import Any

logger = logging.getLogger(__name__)

BLOCK_VERSION = "2026-12-30.1"
MAX_COMPETITORS = 8
MIN_ISSUER_NAMED = 4
MAX_ITEM1_CHARS = 250_000
COMPETITION_CHARS = 6_000
MIN_SENTENCES = 2
MAX_PARAGRAPH_SENTENCES = 6
#: A recalled competitor whose SEC public float exceeds this multiple of the subject's is
#: refused before any price is read: it is a group, not a peer of this size.
RECALL_FLOAT_RATIO = 10.0
MIN_IN_BAND_PEERS = 3
MAX_SELECTED = 6
WRITER_MAX_TOKENS = 4_000
WRITER_TIMEOUT = 120
FIRST_FACT_LABEL = 901

AUTHOR_MODEL = "brief_writer_model_checked"
AUTHOR_DETERMINISTIC = "deterministic"


# ── formatting ─────────────────────────────────────────────────────────────── #

def money(value: float | None) -> str:
    if value is None:
        return "—"
    v = float(value)
    sign = "-" if v < 0 else ""
    v = abs(v)
    if v >= 1e9:
        return f"{sign}USD {v / 1e9:.2f}bn"
    if v >= 1e6:
        return f"{sign}USD {v / 1e6:.1f}m"
    return f"{sign}USD {v:,.0f}"


def mult(value: float | None) -> str:
    return "—" if value is None else f"{float(value):.1f}x"


def pct(value: float | None) -> str:
    return "—" if value is None else f"{float(value):+.1f}%"


# ── SEC reads ─────────────────────────────────────────────────────────────── #

_SUBMISSIONS: dict[tuple[str, str], dict[str, Any] | None] = {}
_ITEM1: dict[tuple[str, str], tuple[str, str] | None] = {}


def _today() -> str:
    return datetime.now(timezone.utc).date().isoformat()


def reset_state() -> None:
    _SUBMISSIONS.clear()
    _ITEM1.clear()


async def submissions(cik: str, *, cfg: Any, fetcher: Any = None) -> dict[str, Any] | None:
    """The SEC submissions record, once per CIK per day. Never raises."""
    from app.services.discovery.sec_business import (
        MAX_SUBMISSIONS_BYTES,
        SEC_DATA_HOST,
        _get,
        _remember_sic,
    )

    if not str(cik or "").isdigit():
        return None
    key = (str(int(cik)), _today())
    if key in _SUBMISSIONS:
        return _SUBMISSIONS[key]
    raw = await _get(f"https://{SEC_DATA_HOST}/submissions/CIK{int(cik):010d}.json",
                     SEC_DATA_HOST, cfg=cfg, fetcher=fetcher,
                     max_bytes=MAX_SUBMISSIONS_BYTES, json_body=True)
    if raw is None:
        return None
    try:
        data = json.loads(raw)
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    _remember_sic(str(int(cik)), data)
    if len(_SUBMISSIONS) > 512:
        _SUBMISSIONS.clear()
    _SUBMISSIONS[key] = data
    return data


def profile_from_submissions(data: Mapping[str, Any] | None, cik: str,
                             *, name: str | None, ticker: str | None) -> dict[str, Any] | None:
    if not data:
        return None
    from app.services.discovery.directories import edgar_country

    business = ((data.get("addresses") or {}).get("business") or {})
    state = business.get("stateOrCountry")
    country = (business.get("stateOrCountryDescription") or "").strip() or None
    if state and re.fullmatch(r"[A-Z]{2}", str(state)):
        country = "United States"
    else:
        country = edgar_country(country) or country
    exchanges = [e for e in (data.get("exchanges") or []) if e]
    return {
        "name": str(data.get("name") or name or "").strip() or name,
        "ticker": ticker or ((data.get("tickers") or [None])[0]),
        "cik": str(int(cik)).zfill(10),
        "exchange": exchanges[0] if exchanges else None,
        "city": (str(business.get("city") or "").strip().title() or None),
        "state_or_country": state,
        "country": country,
        "incorporation": data.get("stateOfIncorporation") or None,
        "sic_code": str(data.get("sic") or "").zfill(4) if data.get("sic") else None,
        "sic_title": data.get("sicDescription") or None,
        "fiscal_year_end": data.get("fiscalYearEnd") or None,
        "source_url": f"https://data.sec.gov/submissions/CIK{int(cik):010d}.json",
    }


def item1_span(body: str, form: str) -> str | None:
    """The whole of Item 1 (Business): the heading with the longest span to the next item."""
    from app.services.discovery.sec_business import _SECTIONS

    start_re, end_re = _SECTIONS["20-F" if form.startswith("20-F") else "10-K"]
    best: tuple[int, int] | None = None
    for match in start_re.finditer(body or ""):
        end = end_re.search(body, match.end())
        stop = end.start() if end else len(body)
        if best is None or stop - match.end() > best[1] - best[0]:
            best = (match.end(), stop)
    if best is None or best[1] - best[0] < 1000:
        return None
    return body[best[0]: best[1]][:MAX_ITEM1_CHARS]


async def item1_text(cik: str, *, cfg: Any, fetcher: Any = None) -> tuple[str, str] | None:
    """``(Item 1 text, 10-K URL)`` once per CIK per day. Never raises."""
    import asyncio

    from app.services.discovery.official_domains import _filing_texts
    from app.services.discovery.sec_business import (
        MAX_FILING_BYTES,
        SEC_ARCHIVE_HOST,
        _get,
        latest_annual_document,
    )

    if not str(cik or "").isdigit():
        return None
    key = (str(int(cik)), _today())
    if key in _ITEM1:
        return _ITEM1[key]
    data = await submissions(cik, cfg=cfg, fetcher=fetcher)
    picked = latest_annual_document(data, str(int(cik))) if data else None
    if picked is None:
        return None
    form, url, _filed = picked
    content = await _get(url, SEC_ARCHIVE_HOST, cfg=cfg, fetcher=fetcher,
                         max_bytes=MAX_FILING_BYTES * 3)
    if content is None:
        return None
    try:
        _w, body = await asyncio.to_thread(_filing_texts, bytes(content))
    except Exception:  # noqa: BLE001
        return None
    text = item1_span(body, form)
    result = (text, url) if text else None
    _ITEM1[key] = result
    return result


_COMPETITION_HEADING = re.compile(
    r"(?<![a-z,;] )\b(?:Competition|Competitive\s+(?:Landscape|Environment|Conditions|Position)"
    r"|Our\s+Competitors|Competitors)\b\s*[:.\-–—]?\s+(?=[A-Z“\"])")


def competition_passage(item1: str | None) -> str | None:
    """The "Competition" part of Item 1, or None. The heading is followed by a capital
    (a new sentence); the passage must speak of competing."""
    if not item1:
        return None
    best: str | None = None
    for match in _COMPETITION_HEADING.finditer(item1):
        window = item1[match.start(): match.start() + COMPETITION_CHARS]
        if len(re.findall(r"compet", window[:2500], re.IGNORECASE)) >= 2:
            best = window
            break
    if best is None:
        m = re.search(r"[^.]{0,400}\b(?:compete[sd]?\s+with|competitors\s+include|"
                      r"principal\s+competitors|primary\s+competitors|main\s+competitors)\b",
                      item1, re.IGNORECASE)
        if m is None:
            return None
        best = item1[m.start(): m.start() + COMPETITION_CHARS // 2]
    return " ".join(best.split())


def display_name(name: str | None) -> str:
    """An SEC all-caps name in title case ("BECTON DICKINSON & CO" → "Becton Dickinson & Co")."""
    text = str(name or "").strip()
    letters = [c for c in text if c.isalpha()]
    if not letters or sum(c.isupper() for c in letters) / len(letters) < 0.8:
        return text
    return " ".join(w if not w.isalpha() and len(w) <= 2 else w.capitalize()
                    for w in text.split())


_ABBREVIATIONS_RE = re.compile(
    r"\b(Inc|Corp|Co|Ltd|Plc|Mr|Ms|Dr|No|vs|approx|e\.g|i\.e|U\.S|N\.V|S\.A|L\.P)\.",
    re.IGNORECASE)


def split_sentences(text: str) -> list[str]:
    """Sentences, without splitting after "Inc.", "Corp.", "U.S." and the like."""
    from app.services.pipeline import professional_research as pr

    guarded = _ABBREVIATIONS_RE.sub(lambda m: m.group(1) + "\u2024", text or "")
    return [x.replace("\u2024", ".") for x in pr._split_sentences(guarded)]  # noqa: SLF001


def _single_stops(text: str) -> str:
    return re.sub(r"(?<!\.)\.\.(?!\.)", ".", text)


def _words(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9$.%-]+", text.lower()))


def _without_repeats(kept: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Drop a sentence that repeats an earlier one (≥ 80 % of its words) and fix the double
    full stop a company suffix leaves ("SailPoint, Inc..")."""
    out: list[dict[str, Any]] = []
    for item in kept:
        item = {**item, "text": _single_stops(item["text"])}
        words = _words(item["text"])
        if any(len(words & _words(o["text"])) >= 0.8 * max(1, min(len(words),
                                                                  len(_words(o["text"]))))
               for o in out):
            continue
        out.append(item)
    return out


# ── model plumbing ───────────────────────────────────────────────────────── #

async def _ask(client: Any, system: str, user: str) -> dict[str, Any]:
    if client is None:
        return {}
    if hasattr(client, "complete_json"):
        out = await client.complete_json(system, user, max_tokens=WRITER_MAX_TOKENS,
                                         timeout=WRITER_TIMEOUT)
    else:
        response = await client.complete(system=system, user=user,
                                         max_tokens=WRITER_MAX_TOKENS, timeout=WRITER_TIMEOUT)
        out = getattr(response, "payload", None) or {}
    return out if isinstance(out, dict) else {}


# ── competitors ──────────────────────────────────────────────────────────── #

def _norm(name: str | None) -> str:
    from app.services.discovery.identity import normalised_name

    words = normalised_name(name).split()
    drop = {"inc", "corp", "corporation", "co", "company", "holdings", "holding", "group",
            "plc", "ltd", "limited", "llc", "the", "technologies", "technology"}
    kept = [w for w in words if w not in drop]
    return " ".join(kept or words)


def _resolve(name: str, ticker: str | None, listings: Sequence[Any]) -> Any:
    """The SEC directory listing for a name (and ticker when given), or None."""
    from app.services.discovery.directories import _names_agree

    target = _norm(name)
    if not target:
        return None
    if ticker:
        wanted = ticker.upper().strip()
        for listing in listings:
            if listing.ticker == wanted and _names_agree(_norm(listing.name), target,
                                                         ticker_matched=True):
                return listing
    exact = [x for x in listings if _norm(x.name) == target]
    if exact:
        return exact[0]
    prefix = [x for x in listings if _norm(x.name).startswith(target + " ")]
    return prefix[0] if len(prefix) == 1 else None


async def resolve_subject_cik(subject: dict[str, Any], *, cfg: Any, fetcher: Any = None) -> None:
    """Fill ``subject["cik"]`` from the SEC directory by ticker (name must agree)."""
    from app.services.discovery import directories
    from app.services.exchange_registry import is_sec_eligible

    if subject.get("cik") or not subject.get("ticker"):
        return
    if subject.get("exchange") and not is_sec_eligible(subject.get("exchange")):
        return
    listings = await directories.load(directories.SEC, cfg=cfg, fetcher=fetcher)
    hit = _resolve(str(subject.get("name") or ""), str(subject["ticker"]), listings)
    if hit is None:
        hit = next((x for x in listings if x.ticker == str(subject["ticker"]).upper()), None)
    if hit is not None and hit.cik:
        subject["cik"] = str(hit.cik)


async def competitor_set(
    *, subject: Mapping[str, Any], profile: Mapping[str, Any] | None, cfg: Any,
    client: Any, fetcher: Any = None, steps: list[dict[str, Any]],
) -> dict[str, Any]:
    from app.services.discovery import directories

    out: dict[str, Any] = {"rows": [], "excluded": [], "passage_source_url": None,
                           "passage": None}
    cik = subject.get("cik")
    item1 = await item1_text(str(cik), cfg=cfg, fetcher=fetcher) if cik else None
    passage = competition_passage(item1[0] if item1 else None)
    if item1:
        out["passage_source_url"] = item1[1]
    out["passage"] = passage[:1500] if passage else None
    listings = await directories.load(directories.SEC, cfg=cfg, fetcher=fetcher)
    subject_norm = _norm(subject.get("name"))
    seen: set[str] = set()

    def add(listing: Any, origin: str, evidence: str) -> None:
        key = str(listing.cik or listing.ticker)
        if key in seen or _norm(listing.name) == subject_norm or (
                subject.get("ticker") and listing.ticker == str(subject["ticker"]).upper()):
            return
        seen.add(key)
        out["rows"].append({"name": display_name(listing.name), "sec_name": listing.name,
                            "ticker": listing.ticker,
                            "cik": str(listing.cik).zfill(10) if listing.cik else None,
                            "exchange": listing.mic, "origin": origin, "evidence": evidence,
                            "sic_code": None, "in_valuation": False})

    # 1. The issuer's own words.
    if passage and client is not None:
        started = time.monotonic()
        try:
            payload = await _ask(client, (
                "You extract company names from a passage of a company's annual report. "
                "Return ONLY JSON: {\"names\": [str, ...]}. List only companies the passage "
                "names as competitors, exactly as written in the passage. No other names."),
                f"Company: {subject.get('name')}\nPassage:\n{passage}")
            names = [str(n).strip() for n in payload.get("names") or [] if str(n).strip()]
            status = "ok"
        except Exception as exc:  # noqa: BLE001
            names, status = [], f"failed: {type(exc).__name__}"
        steps.append({"step": "competitors_from_10k", "status": status,
                      "seconds": round(time.monotonic() - started, 1), "names": len(names)})
        low = passage.lower()
        for name in names[:20]:
            if name.lower() not in low:
                out["excluded"].append({"name": name, "reason": "not written in the passage"})
                continue
            listing = _resolve(name, None, listings)
            if listing is None:
                out["excluded"].append({"name": name,
                                        "reason": "not in the SEC's list of US-listed companies"})
                continue
            add(listing, "issuer_named", f"named by the company in its 10-K: \"{name}\"")

    # 2. Model recall, verified by listing, industry group and size.
    if (len(out["rows"]) < MIN_ISSUER_NAMED and client is not None
            and getattr(cfg, "v3_competitor_recall_enabled", False)):
        sic = (profile or {}).get("sic_code")
        about = (item1[0][:1200] if item1 else "") or ""
        own_float = await directories.sec_public_float(str(cik), cfg=cfg, fetcher=fetcher)
        size_hint = (f"Its public float is about USD {own_float[0] / 1e6:,.0f} million: name "
                     "companies of a similar size (small and mid caps), not the sector's "
                     "largest groups.\n" if own_float else "")
        asked: list[str] = []
        for round_no in (1, 2):
            if round_no == 2 and len(out["rows"]) >= MIN_IN_BAND_PEERS:
                break
            started = time.monotonic()
            avoid = ("Do not repeat: " + ", ".join(asked) + ".\n") if asked else ""
            try:
                payload = await _ask(client, (
                    "You name listed companies that compete directly with a given company in "
                    "its own products and markets. Return ONLY JSON: {\"competitors\": "
                    "[{\"name\": str, \"ticker\": str}]}. At most 12, US-listed first. "
                    "Never list a company to say it was left out."),
                    f"Company: {subject.get('name')} ({subject.get('ticker')})\n"
                    f"SEC industry: {(profile or {}).get('sic_title')}\n{size_hint}{avoid}"
                    f"Its own description: {about}")
                recalled = [c for c in payload.get("competitors") or [] if isinstance(c, dict)]
                status = "ok"
            except Exception as exc:  # noqa: BLE001
                recalled, status = [], f"failed: {type(exc).__name__}"
            steps.append({"step": f"competitors_recalled_{round_no}", "status": status,
                          "seconds": round(time.monotonic() - started, 1),
                          "names": len(recalled)})
            for c in recalled[:12]:
                if len(out["rows"]) >= MAX_COMPETITORS:
                    break
                name = str(c.get("name") or "").strip()
                ticker = str(c.get("ticker") or "").strip()
                if not name or name in asked:
                    continue
                asked.append(name)
                listing = _resolve(name, ticker or None, listings)
                if listing is None:
                    out["excluded"].append({"name": name, "reason": (
                        "model-suggested, not found under that name in the SEC's list of "
                        "US-listed companies")})
                    continue
                peer_data = await submissions(str(listing.cik), cfg=cfg, fetcher=fetcher)
                peer_sic = str((peer_data or {}).get("sic") or "").zfill(4)
                if not sic or not peer_data or peer_sic[:3] != str(sic)[:3]:
                    out["excluded"].append({
                        "name": display_name(listing.name),
                        "reason": (f"model-suggested; SEC industry code {peer_sic} "
                                   f"({(peer_data or {}).get('sicDescription') or 'unknown'}) "
                                   f"is not in the company's group {sic}")})
                    continue
                if own_float:
                    peer_float = await directories.sec_public_float(
                        str(listing.cik), cfg=cfg, fetcher=fetcher)
                    if peer_float and peer_float[0] > own_float[0] * RECALL_FLOAT_RATIO:
                        out["excluded"].append({
                            "name": display_name(listing.name),
                            "reason": (f"model-suggested; public float USD "
                                       f"{peer_float[0] / 1e9:,.1f}bn ({peer_float[1]}) is over "
                                       f"{RECALL_FLOAT_RATIO:g}× the company's: a group, not a "
                                       "peer of this size")})
                        continue
                add(listing, "model_recall_verified",
                    f"model-suggested; the SEC files it under {peer_sic} "
                    f"{(peer_data or {}).get('sicDescription') or ''}".strip())
    out["rows"] = out["rows"][:MAX_COMPETITORS]
    for row in out["rows"]:
        data = await submissions(str(row["cik"]), cfg=cfg, fetcher=fetcher) if row["cik"] else None
        row["sic_code"] = str((data or {}).get("sic") or "").zfill(4) or None
        row["sic_title"] = (data or {}).get("sicDescription")
    return out


# ── relative valuation ───────────────────────────────────────────────────── #

async def relative_valuation(
    *, subject: Mapping[str, Any], competitors: dict[str, Any], cfg: Any,
    today: date | None = None, steps: list[dict[str, Any]],
) -> dict[str, Any] | None:
    from app.services.valuation import peer_market, relative

    started = time.monotonic()
    cik, ticker = subject.get("cik"), subject.get("ticker")
    if not cik or not ticker:
        return None
    inputs = await peer_market.company_inputs(str(cik), str(ticker), cfg=cfg, today=today)
    if inputs["facts"] is None:
        steps.append({"step": "relative_valuation", "status": "subject facts unreadable"})
        return None
    subject_row = relative.company_row(
        inputs["facts"], name=str(subject.get("name")), ticker=str(ticker), cik=str(cik),
        role="subject", market_cap=inputs["market_cap"], balance=inputs["balance"],
        debt_tagged=inputs["debt_tagged"], sources=inputs["sources"])
    if inputs["reason"]:
        subject_row["reason"] = inputs["reason"]
    peers: list[dict[str, Any]] = []
    for row in competitors.get("rows") or []:
        if not row.get("cik") or not row.get("ticker"):
            continue
        p = await peer_market.company_inputs(str(row["cik"]), str(row["ticker"]), cfg=cfg,
                                             today=today)
        if p["facts"] is None:
            row["valuation_note"] = p["reason"] or "SEC figures unreadable"
            continue
        peer_row = relative.company_row(
            p["facts"], name=str(row["name"]), ticker=str(row["ticker"]), cik=str(row["cik"]),
            role="peer", market_cap=p["market_cap"], balance=p["balance"],
            debt_tagged=p["debt_tagged"], sources=p["sources"])
        if p["reason"]:
            peer_row["reason"] = p["reason"]
        row["in_valuation"] = peer_row.get("market_cap") is not None
        peers.append(peer_row)
    block = relative.relative_valuation_block(subject_row, peers)
    steps.append({"step": "relative_valuation", "status": "ok" if block else
                  f"no subject market cap ({inputs['reason']})",
                  "seconds": round(time.monotonic() - started, 1), "peers": len(peers)})
    if block is None:
        return {"subject": subject_row, "peers": peers, "medians": {}, "medians_n": {},
                "vs_median_pct": {}, "valuation_date": None, "currency": "USD",
                "min_peers": relative.MIN_PEERS, "state": "no_subject_market_cap",
                "note": f"No market capitalisation for the company: {inputs['reason']}."}
    for peer in block["peers"]:
        for row in competitors.get("rows") or []:
            if row.get("cik") == peer.get("cik"):
                row["in_valuation"] = bool(peer.get("in_median"))
    block["state"] = "computed"
    return block


# ── selection of catalysts and risks ─────────────────────────────────────── #

_FORWARD_RE = re.compile(
    r"\b(?:expect\w*|guid\w*|outlook|plan\w*|will|target\w*|anticipat\w*|launch\w*|pending|"
    r"approv\w*|clearance|cleared|expir\w*|upcoming|scheduled|intend\w*|aims?|forecast\w*|"
    r"pipeline|remain(?:s|ed)?\s+available|authori[sz]\w*|program)\b", re.IGNORECASE)
_REPORTED_RE = re.compile(
    r"\b(?:reported|results\s+release|for\s+the\s+(?:quarter|year|period)\s+ended|"
    r"same\s+release)\b", re.IGNORECASE)
_COMPENSATION_RE = re.compile(r"\b(?:PSUs?|RSUs?|vesting|inducement|stock\s+options?)\b",
                              re.IGNORECASE)
_BOILERPLATE_RE = re.compile(
    r"\b(?:groups?\s+its\s+risks|risk\s+factors?\s+(?:under|include)|headings|"
    r"quantif\w*\s+no\s+exposure|may\s+not\s+be\s+(?:able|successful)|could\s+adversely)\b",
    re.IGNORECASE)
_NUM_RE = re.compile(r"\d+(?:[.,]\d+)*")
_EXTERNAL_RE = re.compile(r"\[estimate by|\ban external source\b|\bDeloitte\b|\bMcKinsey\b|"
                          r"\baccording to\b|\bcites\b", re.IGNORECASE)


_FORM_WORDS_RE = re.compile(r"\b(?:10-[KQ](?:/A)?|8-K|20-F|40-F|FY\s?\d{2,4}|Q[1-4]|H[12])\b")


def _numbers(text: str) -> set[str]:
    """The figures of a statement: filing forms, fiscal-year names and years are not."""
    out = set()
    for raw in _NUM_RE.findall(_FORM_WORDS_RE.sub(" ", text or "")):
        n = raw.replace(",", "")
        if re.fullmatch(r"(?:19|20)\d\d", n):
            continue
        out.add(n.rstrip("0").rstrip(".") if "." in n else n)
    return out


def _findings(report: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for section in report.get("sections") or []:
        for f in section.get("findings") or []:
            if isinstance(f, dict) and f.get("label"):
                out[str(f["label"])] = {**f, "_section": section.get("key")}
    return out


def select_items(report: Mapping[str, Any]) -> dict[str, Any]:
    """Catalysts and risks for the paragraphs: forward-looking catalysts, specific risks."""
    findings = _findings(report)
    sections = {s.get("key"): s for s in report.get("sections") or []}
    change = sections.get("what_would_change_the_thesis") or {}
    dropped: list[dict[str, str]] = []

    candidates = [str(x) for x in change.get("catalyst_labels") or []]
    for f in (sections.get("growth_and_catalysts") or {}).get("findings") or []:
        if f.get("label") and f["label"] not in candidates and f.get("direction") in (
                "supportive", "positive"):
            candidates.append(str(f["label"]))
    catalysts: list[str] = []
    seen_numbers: list[tuple[str, set[str]]] = []
    for label in candidates:
        f = findings.get(label)
        if f is None:
            continue
        text = str(f.get("statement") or "")
        forward = bool(_FORWARD_RE.search(text)) or bool(f.get("statement_kind"))
        if _COMPENSATION_RE.search(text) and not re.search(r"\bguid", text, re.I):
            dropped.append({"label": label, "reason": "a compensation schedule, not a catalyst"})
            continue
        if _REPORTED_RE.search(text) and not forward:
            dropped.append({"label": label, "reason": "a reported result, not a catalyst"})
            continue
        nums = _numbers(text)
        dup = next((other for other, n in seen_numbers
                    if len(nums) >= 2 and len(nums & n) >= max(2, int(len(nums) * 0.6))), None)
        if dup:
            dropped.append({"label": label, "reason": f"repeats {dup}"})
            continue
        seen_numbers.append((label, nums))
        catalysts.append(label)

    bear = [str(b.get("label")) for b in ((report.get("self_critique") or {}).get("bear_case")
                                           or []) if isinstance(b, dict) and b.get("label")]
    for f in (sections.get("risks_and_counter_thesis") or {}).get("findings") or []:
        if f.get("label") and str(f["label"]) not in bear:
            bear.append(str(f["label"]))
    # Order: the issuer's own risks (with a figure first), then third-party statements
    # (with a figure first), then generic risk-factor headings, kept only when fewer than
    # two other risks are held.
    tiers: dict[str, list[str]] = {"own_fig": [], "own": [], "ext_fig": [], "ext": [],
                                   "boiler": []}
    for label in dict.fromkeys(bear):
        f = findings.get(label)
        if f is None:
            continue
        text = str(f.get("statement") or "")
        has_fig = bool(_numbers(text))
        if _BOILERPLATE_RE.search(text) and not has_fig:
            tiers["boiler"].append(label)
        elif _EXTERNAL_RE.search(text):
            tiers["ext_fig" if has_fig else "ext"].append(label)
        else:
            tiers["own_fig" if has_fig else "own"].append(label)
    ordered = tiers["own_fig"] + tiers["own"] + tiers["ext_fig"] + tiers["ext"]
    for label in tiers["boiler"]:
        if len(ordered) >= 2:
            dropped.append({"label": label, "reason": "a generic risk-factor statement"})
        else:
            ordered.append(label)
    risks = ordered
    return {"catalysts": catalysts[:MAX_SELECTED], "risks": risks[:MAX_SELECTED],
            "dropped": dropped}


# ── platform facts and the figure check ───────────────────────────────────── #

def price_risk_statement(risk: Mapping[str, Any] | None) -> str | None:
    """One platform-fact sentence over the price-risk windows (ADR-134), or ``None``."""
    if not risk or risk.get("state") != "ok" or not risk.get("windows"):
        return None

    def p2(v: Any) -> str:
        return "n/a" if v is None else f"{abs(float(v)):.2f}%"

    parts = []
    for w in risk["windows"]:
        mdd = w.get("max_drawdown") or {}
        if mdd.get("peak_date"):
            regained = (f"regained on {mdd['recovery_date']}" if mdd.get("recovery_date")
                        else f"not regained by {w.get('end_date')}")
            dd = (f"maximum drawdown {p2(mdd.get('pct'))} (peak {mdd['peak_date']}, trough "
                  f"{mdd.get('trough_date')}, {regained})")
        else:
            dd = "no drawdown"
        worst = w.get("worst_day") or {}
        parts.append(
            f"{w.get('label')} ({w.get('start_date')} to {w.get('end_date')}, "
            f"{w.get('observations')} daily returns): {dd}; current drawdown from the high "
            f"{p2(w.get('current_drawdown_pct'))}; annualised volatility "
            f"{p2(w.get('volatility_pct'))}; historical 1-day Value at Risk at 95% "
            f"{p2(w.get('var_95_1d_pct'))} and at 99% {p2(w.get('var_99_1d_pct'))}; expected "
            f"shortfall at 95% {p2(w.get('es_95_1d_pct'))}; 10-day Value at Risk at 95% "
            f"{p2(w.get('var_95_10d_pct'))}; worst day {p2(worst.get('pct'))} fall on "
            f"{worst.get('date')}")
    return ("Share-price risk measured from past end-of-day closes (not a forecast) — "
            + "; ".join(parts) + ".")


def platform_facts(
    *, profile: Mapping[str, Any] | None, competitors: Mapping[str, Any] | None,
    valuation: Mapping[str, Any] | None, price_risk: Mapping[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Facts the platform itself read or computed, labelled from ``F901``."""
    facts: list[dict[str, Any]] = []

    def add(text: str, source: str | None, kind: str) -> None:
        facts.append({"label": f"F{FIRST_FACT_LABEL + len(facts)}", "statement": text,
                      "source_url": source, "kind": kind})

    if profile:
        where = ", ".join(x for x in (profile.get("city"), profile.get("state_or_country")
                                      if profile.get("country") == "United States" else None,
                                      profile.get("country")) if x)
        parts = [f"{profile.get('name')} files with the US SEC"]
        if where:
            parts.append(f"its business address is in {where}")
        if profile.get("incorporation"):
            parts.append(f"it is incorporated in {profile['incorporation']}")
        if profile.get("sic_title"):
            parts.append(f"the SEC classifies it as {profile['sic_title']} "
                         f"(SIC {profile.get('sic_code')})")
        if profile.get("exchange"):
            parts.append(f"its shares trade on {profile['exchange']}")
        add("; ".join(parts) + ".", profile.get("source_url"), "profile")
    subject = (valuation or {}).get("subject") or {}
    if subject.get("revenue_ttm") is not None:
        add(f"{subject.get('name')}: revenue over the twelve months to "
            f"{subject.get('period_end')} {money(subject.get('revenue_ttm'))}; "
            f"revenue growth {pct(subject.get('revenue_growth_pct'))} "
            f"({subject.get('revenue_growth_basis')}); EBITDA margin "
            f"{pct(subject.get('ebitda_margin_pct')).lstrip('+')}; EBIT margin "
            f"{pct(subject.get('ebit_margin_pct')).lstrip('+')}; market cap "
            f"{money(subject.get('market_cap'))} on {subject.get('price_date')}; EV "
            f"{money(subject.get('ev'))}.", (subject.get("sources") or [None])[0], "subject")
    rows = (competitors or {}).get("rows") or []
    if rows:
        def origin(r: Mapping[str, Any]) -> str:
            return ("named by the company in its 10-K" if r["origin"] == "issuer_named"
                    else "model-suggested, SEC industry code verified")

        add("Competitors identified: " + "; ".join(
            f"{r['name']} ({r['ticker']}, {origin(r)})" for r in rows) + ".",
            (competitors or {}).get("passage_source_url"), "competitors")
    passage = (competitors or {}).get("passage")
    if passage:
        add(f"The company's 10-K on competition: \"{passage[:900]}\"",
            (competitors or {}).get("passage_source_url"), "competition_passage")
    if valuation and valuation.get("state") == "computed":
        def line(r: Mapping[str, Any]) -> str:
            return (f"{r.get('name')} ({r.get('ticker')}): EV/Sales {mult(r.get('ev_sales'))}, "
                    f"EV/EBITDA {mult(r.get('ev_ebitda'))}, EV/EBIT {mult(r.get('ev_ebit'))}, "
                    f"EV/FCF {mult(r.get('ev_fcf'))}, P/E {mult(r.get('pe'))}, revenue growth "
                    f"{pct(r.get('revenue_growth_pct'))}, EBITDA margin "
                    f"{pct(r.get('ebitda_margin_pct')).lstrip('+')}, market cap "
                    f"{money(r.get('market_cap'))}")
        add("Relative valuation on " + str(valuation.get("valuation_date")) + ": " + line(subject)
            + ".", None, "valuation_subject")
        for r in valuation.get("peers") or []:
            outside = ("" if r.get("in_median") else
                       " (not in the median: " + ", ".join(r.get("flags") or []) + ")")
            add("Peer " + line(r) + outside + ".", (r.get("sources") or [None])[0],
                "valuation_peer")
        med, n, vs = (valuation.get("medians") or {}, valuation.get("medians_n") or {},
                      valuation.get("vs_median_pct") or {})
        def shown(k: str) -> str:
            return mult(med.get(k)) if "pct" not in k else pct(med.get(k))

        add("Peer medians: " + ", ".join(
            f"{k.replace('_', '/').upper().replace('PCT', '%')} {shown(k)} (n={n.get(k, 0)})"
            for k in ("ev_sales", "ev_ebitda", "ev_ebit", "ev_fcf", "pe", "revenue_growth_pct",
                      "ebitda_margin_pct")) + "; company against the median: " + ", ".join(
            f"{k.replace('_', '/').upper()} {pct(vs.get(k))}" for k in vs) + ".",
            None, "valuation_medians")
    risk_text = price_risk_statement(price_risk)
    if risk_text:
        add(risk_text, (price_risk or {}).get("source_url"), "price_risk")
    return facts


#: ADR-134: a sentence resting on the share-price risk fact restates the measures; it
#: does not grade them ("significant", "high volatility") or turn them into a forecast
#: ("potential for large losses"). The figures are the reader's to weigh.
_RISK_JUDGEMENT_RE = re.compile(
    r"\b(?:significant(?:ly)?|substantial(?:ly)?|considerabl[ey]|severe(?:ly)?|extreme(?:ly)?|"
    r"elevated|heightened|large|huge|massive|steep(?:ly)?|sharp(?:ly)?|"
    r"dramatic(?:ally)?|notabl[ey]|material(?:ly)?|risky|volatile)\b"
    r"|\b(?:high(?:ly)?|low)\s+(?:share[- ]price\s+)?(?:volatil\w*|risk\w*)\b"
    r"|\b(?:potential|likely|may|might|could|will|expected)\s+(?:\w+\s+){0,3}?"
    r"(?:loss(?:es)?|fall\w*|drop\w*|declin\w*)\b",
    re.IGNORECASE)


def price_risk_judgement(sentence: str, by_label: Mapping[str, Mapping[str, Any]]) -> bool:
    """True when ``sentence`` cites the share-price risk fact and grades or projects it."""
    from app.services.pipeline import professional_research as pr

    cites_risk = any((by_label.get(lab) or {}).get("kind") == "price_risk"
                     for lab in pr._labels_in(sentence))  # noqa: SLF001
    return cites_risk and bool(_RISK_JUDGEMENT_RE.search(pr._strip_labels(sentence)))  # noqa: SLF001


def _parse_number(token: str) -> float | None:
    try:
        return float(token.replace(",", ""))
    except ValueError:
        return None


def figure_check(body: str, cited_text: str) -> bool:
    """Every number in ``body`` appears in ``cited_text``, allowing the rounding a writer
    does (356.4 → 356, 1.65x → 1.7x). Years count as numbers."""
    from app.services.pipeline.professional_research import _LABEL_WITH_SPACE_RE, _PERIOD_WORDS_RE

    cited = [n for n in (_parse_number(t) for t in _NUM_RE.findall(cited_text or ""))
             if n is not None]
    plain = _PERIOD_WORDS_RE.sub(" ", _LABEL_WITH_SPACE_RE.sub(" ", body or ""))
    for token in _NUM_RE.findall(plain):
        value = _parse_number(token)
        if value is None:
            return False
        decimals = len(token.split(".")[1]) if "." in token else 0
        tolerance = 0.5 * 10 ** (-decimals)
        if not any(abs(c - value) <= tolerance + 1e-9 for c in cited):
            return False
    return True


# ── paragraphs ─────────────────────────────────────────────────────────────── #

_SYSTEM = (
    "You write one paragraph of an internal equity-research brief for a professional "
    "investor. Plain, connected prose: each sentence builds on the one before. Use ONLY the "
    "numbered items given, each identified by a label like [F3]. RULES:\n"
    "1. Every sentence ends with the label(s) of the item(s) it rests on, e.g. '… [F4].'\n"
    "2. A figure (number, percentage, multiple, date) may be stated only exactly as it is "
    "written in an item you cite in that sentence. Never compute a new figure.\n"
    "3. Never characterise the shares: no rating, recommendation, target, fair value, "
    "'cheap', 'expensive', 'undervalued', 'attractive', 'upside' or similar.\n"
    "4. A claim the company makes about itself is attributed ('the company says …').\n"
    "5. Guidance, targets and forecasts are expectations: say whose.\n"
    "6. Never state that the company does not disclose something.\n"
    "7. No size words ('slight', 'strong', 'significant') unless the item uses them.\n"
    "Return ONLY JSON: {\"sentences\": [str, ...]}")

WRITERS: dict[str, str] = {
    "company": (
        "Write 'Company at a glance' in 4-6 sentences for a generalist investor: what the "
        "company sells, in everyday words before any technical term (explain a term in a few "
        "words or leave it out); who pays for it; how it earns money; where it is based and "
        "listed; its size; and its main competitors by name."),
    "competition": (
        "Write 'Competitive position' in 4-6 sentences: who the competitors are, what the "
        "market competes on, where the company stands against the peers on growth, margin and "
        "size using figures from the items, and what advantage the company claims "
        "(attributed to the company), kept apart from what the figures show."),
    "valuation": (
        "Write 'Relative valuation' in 3-5 sentences reading the peer table: the company's "
        "multiples against the peer medians, the premium or discount, and how it lines up with "
        "growth and margins. Describe only; no judgement of value."),
    "catalysts": (
        "Write 'Catalysts' in 3-6 sentences: what may happen, when, and what it would "
        "change, tying the events together. Most material first."),
    "risks": (
        "Write 'Risks and case against' in 3-6 sentences: the most material risk first, with "
        "its size where an item gives one, then how the others connect. Use a third party's "
        "statement about the economy or an industry only if you say, from a cited company "
        "item, how it reaches this company. When a share-price risk item is given, close "
        "with one or two sentences restating how far and how fast the shares have fallen in "
        "the past (maximum drawdown, Value at Risk) with their dates, as past price "
        "behaviour: never grade them ('significant', 'high', 'large') and never project "
        "them ('potential for losses')."),
}


def _pool(kind: str, report: Mapping[str, Any], findings: Mapping[str, dict[str, Any]],
          facts: Sequence[Mapping[str, Any]], selection: Mapping[str, Any]) -> list[Any]:
    by_kind = {f["kind"]: f for f in facts}

    def section(*keys: str, limit: int = 14) -> list[dict[str, Any]]:
        items = [f for f in findings.values() if f.get("_section") in keys]
        items.sort(key=lambda f: -float(f.get("confidence") or 0))
        return items[:limit]

    if kind == "company":
        return [*[f for f in facts if f["kind"] in ("profile", "subject", "competitors")],
                *section("business_model", "operations", "industry_and_market")]
    if kind == "competition":
        return [*[f for f in facts if f["kind"] in (
            "competitors", "competition_passage", "valuation_subject", "valuation_medians")],
                *[f for f in facts if f["kind"] == "valuation_peer"][:8],
                *section("competitive_position", limit=10)]
    if kind == "valuation":
        return [f for f in facts if f["kind"].startswith("valuation_")] + (
            [by_kind["subject"]] if "subject" in by_kind else [])
    labels = selection.get("catalysts" if kind == "catalysts" else "risks") or []
    picked = [findings[x] for x in labels if x in findings]
    if kind == "risks" and "price_risk" in by_kind:
        return [*picked, by_kind["price_risk"]]
    return picked


async def write_paragraph(
    kind: str, pool: Sequence[Mapping[str, Any]], *, client: Any, subject: Mapping[str, Any],
    steps: list[dict[str, Any]],
) -> dict[str, Any] | None:
    from app.services.pipeline import professional_research as pr

    if client is None or len(pool) < 1:
        return None
    by_label = {str(f["label"]): f for f in pool}
    listed = "\n".join(f"[{f['label']}] {str(f.get('statement') or '')[:700]}" for f in pool)
    started = time.monotonic()
    try:
        payload = await _ask(client, _SYSTEM, (
            f"Company: {subject.get('name')} ({subject.get('ticker')}).\n{WRITERS[kind]}\n\n"
            f"ITEMS:\n{listed}"))
        status = "ok"
    except Exception as exc:  # noqa: BLE001
        payload, status = {}, f"failed: {type(exc).__name__}"
    raw = [str(s) for s in payload.get("sentences") or [] if str(s).strip()]
    kept: list[dict[str, Any]] = []
    refused: list[dict[str, Any]] = []
    for text in raw:
        for sentence in split_sentences(text):
            ok, reason = pr.validate_sentence(sentence, by_label, dict(subject),
                                              figure_check=figure_check)
            if ok and price_risk_judgement(sentence, by_label):
                ok, reason = False, "price_risk_judged_or_projected"
            if ok:
                kept.append({"text": sentence, "labels": pr._labels_in(sentence)})  # noqa: SLF001
            else:
                refused.append({"reason": reason, "sentence": sentence[:300]})
    if refused and status == "ok":
        try:
            again = await _ask(client, _SYSTEM, (
                "These sentences were refused for the reasons given. Rewrite each so it passes "
                "the rules, with labels from the same items, or drop it. Same JSON.\n"
                + "\n".join(f"- ({r['reason']}) {r['sentence']}" for r in refused)
                + f"\n\nITEMS:\n{listed}"))
            for text in again.get("sentences") or []:
                for sentence in split_sentences(str(text)):
                    ok, _reason = pr.validate_sentence(sentence, by_label, dict(subject),
                                                       figure_check=figure_check)
                    if ok and not price_risk_judgement(sentence, by_label):
                        kept.append({"text": sentence,
                                     "labels": pr._labels_in(sentence)})  # noqa: SLF001
        except Exception:  # noqa: BLE001
            pass
    steps.append({"step": f"write_{kind}", "status": status,
                  "seconds": round(time.monotonic() - started, 1),
                  "kept": len(kept), "refused": len(refused)})
    kept = _without_repeats(kept)
    kept = kept[:MAX_PARAGRAPH_SENTENCES]
    if len(kept) < MIN_SENTENCES:
        return None
    return {"text": _single_stops(" ".join(pr._strip_labels(s["text"])  # noqa: SLF001
                                           for s in kept)),
            "sentences": kept, "author": AUTHOR_MODEL,
            "refused": [{"reason": r["reason"]} for r in refused]}


def deterministic_company(profile: Mapping[str, Any] | None, valuation: Mapping[str, Any] | None,
                          competitors: Mapping[str, Any] | None,
                          facts: Sequence[Mapping[str, Any]]) -> dict[str, Any] | None:
    if not profile:
        return None
    label = {f["kind"]: f["label"] for f in facts}
    where = ", ".join(x for x in (profile.get("city"), profile.get("country")) if x)
    sentences: list[dict[str, Any]] = []
    first = f"{profile.get('name')} is a company"
    if where:
        first += f" based in {where}"
    if profile.get("sic_title"):
        first += (f", classified by the SEC as {profile['sic_title']} "
                  f"(SIC {profile.get('sic_code')})")
    sentences.append({"text": first + f" [{label.get('profile')}].",
                      "labels": [label.get("profile")]})
    s = (valuation or {}).get("subject") or {}
    if s.get("revenue_ttm") is not None and "subject" in label:
        sentences.append({"text": (f"Revenue over the twelve months to {s.get('period_end')} was "
                                   f"{money(s.get('revenue_ttm'))}, and its market value "
                                   f"{money(s.get('market_cap'))} [{label['subject']}]."),
                          "labels": [label["subject"]]})
    rows = (competitors or {}).get("rows") or []
    if rows and "competitors" in label:
        sentences.append({"text": "Competitors identified in this research: " + ", ".join(
            r["name"] for r in rows[:5]) + f" [{label['competitors']}].",
                          "labels": [label["competitors"]]})
    from app.services.pipeline import professional_research as pr

    return {"text": " ".join(pr._strip_labels(str(x["text"])) for x in sentences),  # noqa: SLF001
            "sentences": sentences, "author": AUTHOR_DETERMINISTIC, "refused": []}


def deterministic_valuation(valuation: Mapping[str, Any] | None,
                            facts: Sequence[Mapping[str, Any]]) -> dict[str, Any] | None:
    if not valuation or valuation.get("state") != "computed":
        return None
    label = {f["kind"]: f["label"] for f in facts}
    s, med, vs = (valuation.get("subject") or {}, valuation.get("medians") or {},
                  valuation.get("vs_median_pct") or {})
    parts = []
    for key, name in (("ev_sales", "EV/Sales"), ("ev_ebitda", "EV/EBITDA"), ("ev_fcf", "EV/FCF")):
        if s.get(key) is not None and med.get(key) is not None:
            parts.append(f"{name} {mult(s.get(key))} against a peer median of {mult(med[key])} "
                         f"({pct(vs.get(key))})")
    if not parts:
        return None
    labels = [label[k] for k in ("valuation_subject", "valuation_medians") if k in label]
    text = (f"On {valuation.get('valuation_date')}, {s.get('name')} traded at "
            + "; ".join(parts) + f" [{', '.join(labels)}].")
    from app.services.pipeline import professional_research as pr

    return {"text": pr._strip_labels(text), "sentences": [{"text": text, "labels": labels}],  # noqa: SLF001
            "author": AUTHOR_DETERMINISTIC, "refused": []}


# ── the block ──────────────────────────────────────────────────────────────── #

async def price_risk_of(subject: Mapping[str, Any], *, steps: list[dict[str, Any]],
                        loader: Any = None, today: date | None = None) -> dict[str, Any] | None:
    """The historical price-risk block for the subject (ADR-134), or ``None``. Never raises."""
    if not subject.get("ticker"):
        return None
    started = time.monotonic()
    try:
        if loader is None:
            from app.services.report_market_data_service import price_risk_for as loader
        risk = await loader(subject.get("ticker"), subject.get("exchange"), today=today)
        out = risk.model_dump() if hasattr(risk, "model_dump") else dict(risk)
    except Exception as exc:  # noqa: BLE001 - an additive measure never costs the brief
        steps.append({"step": "price_risk", "status": f"failed: {type(exc).__name__}"})
        return None
    steps.append({"step": "price_risk", "status": "ok" if out.get("state") == "ok"
                  else f"ok: unavailable ({out.get('reason')})",
                  "seconds": round(time.monotonic() - started, 1),
                  "windows": len(out.get("windows") or [])})
    return out


async def build_investor_brief(
    report: dict[str, Any], *, subject: Mapping[str, Any], cfg: Any, client: Any,
    fetcher: Any = None, today: date | None = None, price_risk_loader: Any = None,
) -> dict[str, Any] | None:
    """The ``investor_brief`` block for one professional report. Never raises; ``None``
    when every V3.23 flag is off."""
    flags = {
        "competitors": bool(getattr(cfg, "v3_competitor_set_enabled", False)),
        "relative_valuation": bool(getattr(cfg, "v3_relative_valuation_enabled", False)),
        "narrative": bool(getattr(cfg, "v3_brief_narrative_enabled", False)),
    }
    if not any(flags.values()):
        return None
    steps: list[dict[str, Any]] = []
    subject = dict(subject)
    block: dict[str, Any] = {"version": BLOCK_VERSION,
                             "built_at": datetime.now(timezone.utc).isoformat(),
                             "flags": flags, "state": "ready", "error": None, "profile": None,
                             "narratives": {k: None for k in WRITERS}, "competitors": None,
                             "relative_valuation": None, "price_risk": None, "facts": [],
                             "selection": None,
                             "steps": steps}
    try:
        await resolve_subject_cik(subject, cfg=cfg, fetcher=fetcher)
        cik = subject.get("cik")
        if cik:
            data = await submissions(str(cik), cfg=cfg, fetcher=fetcher)
            block["profile"] = profile_from_submissions(
                data, str(cik), name=subject.get("name"), ticker=subject.get("ticker"))
        competitors: dict[str, Any] = {"rows": [], "excluded": []}
        if flags["competitors"] and cik:
            competitors = await competitor_set(subject=subject, profile=block["profile"],
                                               cfg=cfg, client=client, fetcher=fetcher,
                                               steps=steps)
            block["competitors"] = competitors
        if flags["relative_valuation"]:
            block["relative_valuation"] = await relative_valuation(
                subject=subject, competitors=competitors, cfg=cfg, today=today, steps=steps)
        block["price_risk"] = await price_risk_of(subject, steps=steps,
                                                  loader=price_risk_loader, today=today)
        selection = select_items(report)
        block["selection"] = selection
        facts = platform_facts(profile=block["profile"], competitors=block["competitors"],
                               valuation=block["relative_valuation"],
                               price_risk=block["price_risk"])
        block["facts"] = [{"label": f["label"], "text": f["statement"],
                           "source_url": f["source_url"], "kind": f["kind"]} for f in facts]
        if flags["narrative"]:
            findings = _findings(report)
            for kind in WRITERS:
                pool = _pool(kind, report, findings, facts, selection)
                try:
                    block["narratives"][kind] = await write_paragraph(
                        kind, pool, client=client, subject=subject, steps=steps)
                except Exception as exc:  # noqa: BLE001 - one paragraph never costs the rest
                    steps.append({"step": f"write_{kind}", "status": type(exc).__name__})
            if block["narratives"]["company"] is None:
                block["narratives"]["company"] = deterministic_company(
                    block["profile"], block["relative_valuation"], block["competitors"], facts)
            if block["narratives"]["valuation"] is None:
                block["narratives"]["valuation"] = deterministic_valuation(
                    block["relative_valuation"], facts)
    except Exception as exc:  # noqa: BLE001 - an additive block never costs the report
        logger.warning("investor brief failed: %s", type(exc).__name__)
        block["state"], block["error"] = "failed", type(exc).__name__
    return block


def screen_block(block: dict[str, Any]) -> dict[str, Any]:
    """The project's safety scan over the block's prose: a paragraph or fact with a hit is
    removed (and recorded), never shown. The report itself is never withheld for it."""
    from app.services import safety_terms

    screened: list[str] = []
    for kind, narrative in list((block.get("narratives") or {}).items()):
        if narrative and list(safety_terms.scan_value(narrative, path=f"brief.{kind}")):
            block["narratives"][kind] = None
            screened.append(f"narratives.{kind}")
    kept = []
    for fact in block.get("facts") or []:
        if list(safety_terms.scan_value(fact.get("text"), path="brief.fact")):
            screened.append(f"facts.{fact.get('label')}")
        else:
            kept.append(fact)
    block["facts"] = kept
    competitors = block.get("competitors") or {}
    if competitors.get("passage") and list(
            safety_terms.scan_value(competitors["passage"], path="brief.passage")):
        competitors["passage"] = None
        screened.append("competitors.passage")
    block["screened_out"] = screened
    return block


BUILDING_STALE_SECONDS = 15 * 60


def professional_of(source_summary: Mapping[str, Any] | None) -> dict[str, Any] | None:
    pr = ((source_summary or {}).get("v3_research") or {}).get("professional_research")
    return pr if isinstance(pr, dict) else None


def is_building(block: Mapping[str, Any] | None, now: datetime | None = None) -> bool:
    """True while an earlier rebuild is running (and not older than the stale limit)."""
    if not block or block.get("state") != "building":
        return False
    try:
        started = datetime.fromisoformat(str(block.get("requested_at")))
    except ValueError:
        return False
    now = now or datetime.now(timezone.utc)
    return (now - started).total_seconds() < BUILDING_STALE_SECONDS


async def rebuild_brief_for_report(report_id: Any, *, cfg: Any = None, client: Any = None,
                                   session_factory: Any = None) -> str:
    """Admin "Rebuild brief" (O5): the V3.23 steps over a stored report, logged as an agent
    run with one step per part. Every flag is treated as on for an explicit rebuild,
    except model recall, which keeps its own flag. Returns the final state. Never raises."""
    import copy
    import uuid as _uuid

    from sqlalchemy.orm.attributes import flag_modified

    from app.models.report import Report
    from app.services import agent_run_service as runs

    if cfg is None:
        from app.core.config import settings as cfg
    if session_factory is None:
        from app.db.session import async_session_factory as session_factory
    if client is None:
        try:
            from app.services.agents.routing import SLOT_CHAIR, resolve_routing

            client = resolve_routing(cfg).client_for(SLOT_CHAIR)
        except Exception:  # noqa: BLE001
            client = None

    class _Forced:
        def __init__(self, base: Any) -> None:
            self._base = base

        def __getattr__(self, name: str) -> Any:
            if name in ("v3_competitor_set_enabled", "v3_relative_valuation_enabled",
                        "v3_brief_narrative_enabled"):
                return True
            return getattr(self._base, name)

    forced = _Forced(cfg)
    rid = report_id if isinstance(report_id, _uuid.UUID) else _uuid.UUID(str(report_id))
    async with session_factory() as db:
        run = await runs.create_agent_run(db, "investor_brief_rebuild", BLOCK_VERSION,
                                          trigger_type="admin")
        report = await db.get(Report, rid)
        pr = professional_of(report.source_summary_json if report else None)
        if report is None or pr is None:
            await runs.fail_agent_run(db, run, "no professional research on the report")
            return "failed"
        try:
            block = await build_investor_brief(pr, subject=subject_of(pr), cfg=forced,
                                               client=client)
            block = screen_block(block or {"state": "failed", "error": "no block"})
        except Exception as exc:  # noqa: BLE001
            block = {"state": "failed", "error": type(exc).__name__}
        for step in block.get("steps") or []:
            st = await runs.create_agent_step(db, run, "investor_brief", str(step.get("step")),
                                              {"report_id": str(rid)})
            if str(step.get("status", "ok")).startswith(("ok",)):
                await runs.complete_agent_step(db, st, output_data=dict(step))
            else:
                await runs.fail_agent_step(db, st, str(step.get("status"))[:500])
        await db.refresh(report)
        summary = copy.deepcopy(report.source_summary_json or {})
        target = professional_of(summary)
        if target is not None:
            target["investor_brief"] = block
            report.source_summary_json = summary
            flag_modified(report, "source_summary_json")
            await db.commit()
        if block.get("state") == "failed":
            await runs.fail_agent_run(db, run, str(block.get("error")))
        else:
            await runs.complete_agent_run(db, run)
        return str(block.get("state"))


def subject_of(report: Mapping[str, Any]) -> dict[str, Any]:
    s = report.get("subject") or {}
    return {"name": s.get("name"), "ticker": s.get("ticker"),
            "cik": str(int(s["cik"])) if str(s.get("cik") or "").isdigit() else None,
            "exchange": s.get("exchange"),
            "commercial_stage": s.get("commercial_stage")}


__all__ = [
    "BLOCK_VERSION", "build_investor_brief", "competition_passage", "competitor_set",
    "is_building", "professional_of", "rebuild_brief_for_report", "screen_block",
    "figure_check", "item1_span", "platform_facts", "profile_from_submissions",
    "price_risk_judgement", "price_risk_of", "price_risk_statement", "relative_valuation",
    "select_items",
    "subject_of", "write_paragraph",
]
