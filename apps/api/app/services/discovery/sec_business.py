"""The 10-K business section as exposure evidence for US filers — V3.21.1b (ADR-115).

Live finding (staging run 2026-11-22, "US small-cap cybersecurity software companies"):
six US small caps passed the size check from their own SEC cover page, yet every one
stayed ``industry: unknown`` — the only exposure evidence screening reads is the issuer's
own website (from a recall lead's URL) or web search, and with search off and no usable
issuer URL nothing said what the companies do. Every SEC registrant says it itself, in
"Item 1. Business" of its annual report.

WHAT IT DOES
============
For an issuer with an SEC CIK and no verified affirmative exposure from its own site:

1. ``data.sec.gov/submissions/CIK##########.json`` → the newest 10-K (10-K405, 10-KT) or
   20-F in ``filings.recent`` (never an amendment: a 10-K/A is usually Part III only),
   filed within :data:`MAX_FILING_AGE_DAYS`;
2. its primary document from ``www.sec.gov/Archives/edgar/data/<cik>/<acc>/<doc>``, at most
   :data:`MAX_FILING_BYTES` (Item 1 sits near the top);
3. the "Item 1. Business" section (20-F: "Item 4. Information on the Company"), the one
   with the longest span to the next item heading so the table of contents is skipped,
   bounded to :data:`MAX_SECTION_CHARS`; without a heading, the text after the cover;
4. ``exposures_from_text`` on it, tier ``T1_primary_filing``, verified: the platform read
   the registrant's own filing itself.

BOUNDS
======
* Two GETs per issuer at most (submissions + one filing), both through
  ``safe_fetch_document`` pinned to ``data.sec.gov`` / ``www.sec.gov`` with the platform's
  declared User-Agent; no other host, ever.
* One result per CIK per UTC day is cached in-process (a failed read is not cached).
* Screening calls it once per screened issuer, so a run reads at most as many filings as
  it screens.
* ``V3_DISCOVERY_SEC_BUSINESS_EXPOSURE_ENABLED`` (default on) switches it.
"""

from __future__ import annotations

import asyncio
import json
import re
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Any

SEC_DATA_HOST = "data.sec.gov"
SEC_ARCHIVE_HOST = "www.sec.gov"
#: Annual reports whose business section is read. 40-F is left out: its description of
#: the business sits in an exhibit (the AIF), not in the primary document.
BUSINESS_FORMS = ("10-K", "10-K405", "10-KT", "20-F")
MAX_FILING_BYTES = 3_000_000
MAX_SUBMISSIONS_BYTES = 2_000_000
#: The overview and the product description open the section; later pages (regulation,
#: human capital) mention terms like "cybersecurity" for every company. Bounded so only
#: what the company says it DOES is read.
MAX_SECTION_CHARS = 15_000
#: Without an item heading: this much text after the cover page.
FALLBACK_CHARS = 40_000
COVER_CHARS = 3_000
#: A section shorter than this between headings is a table-of-contents line.
MIN_SECTION_CHARS = 1_000
#: An annual report older than this describes another company-year (a lapsed filer).
MAX_FILING_AGE_DAYS = 800
MAX_CACHE_ENTRIES = 512

_ACCESSION = re.compile(r"\d{10}-\d{2}-\d{6}")
_PRIMARY_DOC = re.compile(r"[A-Za-z0-9._-]+\.(?:htm|html)")
_CIK = re.compile(r"[0-9]{1,10}")
_SEP = r"\s*[.:\-–—]?\s*"
_SECTIONS: dict[str, tuple[re.Pattern[str], re.Pattern[str]]] = {
    "10-K": (re.compile(rf"\bitem\s*1{_SEP}b\s?usiness\b", re.IGNORECASE),
             re.compile(r"\bitem\s*(?:1a|2)\b", re.IGNORECASE)),
    "20-F": (re.compile(rf"\bitem\s*4{_SEP}information\s+on\s+the\s+company\b",
                        re.IGNORECASE),
             re.compile(r"\bitem\s*(?:4a|5)\b", re.IGNORECASE)),
}


@dataclass(frozen=True)
class BusinessSection:
    """The registrant's own description of its business, as read from its filing."""

    cik: str
    form: str
    filed: str | None
    url: str
    text: str
    basis: str  # "item_heading" | "after_cover"


#: (cik, UTC day) -> the section, or None when the registrant has no usable annual report.
_CACHE: dict[tuple[str, str], BusinessSection | None] = {}


def _today() -> str:
    return datetime.now(timezone.utc).date().isoformat()


def enabled(cfg: Any) -> bool:
    return bool(getattr(cfg, "v3_discovery_sec_business_exposure_enabled", True))


def issuer_cik(issuer: Any) -> str | None:
    """The SEC CIK the verified identity carries (its SEC directory row, else the issuer
    record), canonical without leading zeros; None when it has none."""
    for record in (getattr(issuer, "directory_listing", None),
                   getattr(issuer, "issuer", None)):
        value = (record or {}).get("cik") if isinstance(record, dict) else None
        if value is not None and _CIK.fullmatch(str(value).strip()):
            return str(int(str(value).strip()))
    return None


def latest_annual_document(
    data: Any, cik: str, *, today: date | None = None
) -> tuple[str, str, str | None] | None:
    """``(form, primary document URL, filing date)`` of the newest annual report in a
    submissions record, or None. Untrusted input; never raises."""
    try:
        recent = data["filings"]["recent"]
        forms = recent["form"]
        accessions = recent["accessionNumber"]
        documents = recent["primaryDocument"]
        dates = recent.get("filingDate") or []
    except (KeyError, TypeError):
        return None
    if not all(isinstance(x, list) for x in (forms, accessions, documents, dates)):
        return None
    now = today or datetime.now(timezone.utc).date()
    for i, (form, acc, doc) in enumerate(zip(forms, accessions, documents, strict=False)):
        if str(form) not in BUSINESS_FORMS:
            continue
        if not _ACCESSION.fullmatch(str(acc)) or not _PRIMARY_DOC.fullmatch(str(doc)):
            continue
        filed = str(dates[i])[:10] if i < len(dates) and dates[i] else None
        if filed:
            try:
                if (now - date.fromisoformat(filed)).days > MAX_FILING_AGE_DAYS:
                    return None  # the newest annual report is stale: nothing current
            except ValueError:
                filed = None
        url = (f"https://{SEC_ARCHIVE_HOST}/Archives/edgar/data/{int(cik)}/"
               f"{str(acc).replace('-', '')}/{doc}")
        return str(form), url, filed
    return None


def business_section(text: str, form: str) -> tuple[str, str] | None:
    """``(section text, basis)`` of a filing's plain text, or None when it is empty.

    The heading with the LONGEST span to the next item heading is the section itself; the
    table of contents names the same heading with a page number before the next item.
    """
    if not text:
        return None
    start_re, end_re = _SECTIONS["20-F" if form.startswith("20-F") else "10-K"]
    best: tuple[int, int] | None = None
    for match in start_re.finditer(text):
        end = end_re.search(text, match.end())
        stop = end.start() if end else len(text)
        if best is None or stop - match.end() > best[1] - best[0]:
            best = (match.end(), stop)
    if best is not None and best[1] - best[0] >= MIN_SECTION_CHARS:
        return text[best[0] : best[1]][:MAX_SECTION_CHARS].strip(), "item_heading"
    tail = text[COVER_CHARS : COVER_CHARS + FALLBACK_CHARS].strip()
    return (tail, "after_cover") if tail else None


async def _get(url: str, host: str, *, cfg: Any, fetcher: Any, max_bytes: int,
               json_body: bool = False) -> bytes | None:
    from app.services.sources.document_fetcher import safe_fetch_document

    try:
        result = await (fetcher or safe_fetch_document)(
            url, allowed_domains=(host,), cfg=cfg, resolve_ip=True,
            extra_text_content_types=("application/json",) if json_body else (),
            max_bytes=max_bytes,
        )
    except Exception:  # noqa: BLE001 - an unreadable filing is absent evidence
        return None
    if not getattr(result, "ok", False):
        return None
    content = getattr(result, "content", None)
    return bytes(content) if isinstance(content, (bytes, bytearray)) and content else None


async def sec_business_section(
    cik: str, *, cfg: Any = None, fetcher: Any = None, today: date | None = None
) -> tuple[BusinessSection | None, int]:
    """``(section or None, fetches made)`` for one registrant. Never raises."""
    if not _CIK.fullmatch(str(cik or "")):
        return None, 0
    cik = str(int(cik))
    key = (cik, _today())
    if key in _CACHE:
        return _CACHE[key], 0
    fetches = 1
    raw = await _get(f"https://{SEC_DATA_HOST}/submissions/CIK{int(cik):010d}.json",
                     SEC_DATA_HOST, cfg=cfg, fetcher=fetcher,
                     max_bytes=MAX_SUBMISSIONS_BYTES, json_body=True)
    if raw is None:
        return None, fetches  # not cached: a transient failure is no verdict
    try:
        data = json.loads(raw)
    except ValueError:
        return None, fetches
    _remember_sic(cik, data)
    picked = latest_annual_document(data, cik, today=today)
    if picked is None:
        _remember(key, None)
        return None, fetches
    form, url, filed = picked
    fetches += 1
    content = await _get(url, SEC_ARCHIVE_HOST, cfg=cfg, fetcher=fetcher,
                         max_bytes=MAX_FILING_BYTES)
    if content is None:
        return None, fetches
    from app.services.discovery.official_domains import _filing_texts

    # Off the event loop: an iXBRL 10-K is megabytes of markup.
    _windows, body = await asyncio.to_thread(_filing_texts, bytes(content[:MAX_FILING_BYTES]))
    found = business_section(body, form)
    section = (BusinessSection(cik=cik, form=form, filed=filed, url=url, text=found[0],
                               basis=found[1]) if found else None)
    _remember(key, section)
    return section, fetches


# ── ADR-129: the industry code the SEC assigns ──────────────────────────── #

#: A segment named in these words, and the SIC codes the SEC assigns to that industry.
#: Only industries whose codes are unambiguous; anything else gets no SIC evidence.
SIC_SEGMENTS: tuple[tuple[re.Pattern[str], frozenset[str]], ...] = (
    (re.compile(r"\bmedical\s+(?:device|equipment|technolog|instrument)|\bmedtech\b", re.I),
     frozenset({"3841", "3842", "3843", "3844", "3845", "3851"})),
    (re.compile(r"\bsemiconductor", re.I), frozenset({"3674"})),
    (re.compile(r"\bbiotech", re.I), frozenset({"2836"})),
    (re.compile(r"\bpharmaceutical", re.I), frozenset({"2834"})),
    (re.compile(r"\b(?:bank|banks|banking)\b", re.I),
     frozenset({"6021", "6022", "6029", "6035", "6036"})),
    (re.compile(r"\b(?:oil and gas|oil & gas|oil\s+producer|natural gas producer)", re.I),
     frozenset({"1311"})),
)

#: cik -> (code, description) from the submissions record read for the section.
_SIC: dict[str, tuple[str, str]] = {}


def _remember_sic(cik: str, data: Any) -> None:
    code = str((data or {}).get("sic") or "").strip() if isinstance(data, dict) else ""
    if code.isdigit():
        if len(_SIC) >= MAX_CACHE_ENTRIES:
            _SIC.clear()
        _SIC[cik] = (code.zfill(4), str(data.get("sicDescription") or "")[:120])


def sic_of(cik: str) -> tuple[str, str] | None:
    """The SIC code read with the newest ``sec_business_section`` call for ``cik``."""
    return _SIC.get(str(int(cik))) if _CIK.fullmatch(str(cik or "")) else None


def sic_match(terms: Any, sic: tuple[str, str] | None) -> str | None:
    """The requested term whose industry the SEC's code places the registrant in, else None."""
    if not sic:
        return None
    for term in terms:
        for words, codes in SIC_SEGMENTS:
            if words.search(str(term)) and sic[0] in codes:
                return str(term)
    return None


# ── ADR-128: what the registrant says it IS ───────────────────────────────── #

_SENTENCE_RE = re.compile(r"(?<=[.!?])\s+(?=[A-Z\u201c\"])")
_OWN_WORDS = r"we|our company|the company|the registrant"
#: "… is a leader in …", "we design, manufacture and sell …".
_DEFINES = (r"(?:is|are)\s+(?:a|an|the|one\s+of)\b|"
            r"(?:design|develop|manufactur|market|sell|commerciali[sz]|produc|mak)\w{0,6}\b")
#: Words after the term that make it somebody else: a customer, a trade.
_OTHERS_AFTER = re.compile(
    r"^\W{0,3}(?:companies|manufacturers|makers|firms|businesses|customers|clients|oems|"
    r"industry|industries|sector|sectors|market|markets|sponsors|regulations?|laws?|tax)\b",
    re.IGNORECASE)
#: Words before it that do: "software FOR medical device …", "services to …".
_OTHERS_BEFORE = re.compile(
    r"\b(?:for|to|serving|serve|serves|by|with|among|advances\s+in|against)\s+"
    r"(?:[\w\u2019'-]+[\s,]+){0,4}$", re.IGNORECASE)
_SELF_SPAN = 260


def self_description(
    text: str, terms: dict[str, re.Pattern[str]], *, name: str,
) -> tuple[str, str] | None:
    """``(term, sentence)`` where the registrant says it IS or MAKES the term, else None.

    Stricter than ``exposures_from_text``, which reads any affirmative mention: Henry
    Schein's section says "the proliferation of medical technology" and Elevance's
    "advances in medical technology", and neither makes a medical device. The sentence
    must have the registrant as its subject, define it before the term, and not speak of
    the term as a customer, a market or a rule. Fails closed.
    """
    from app.services.director.thesis import _NEGATION_CUES, _WORD_TOKEN_RE
    from app.services.discovery.identity import _GENERIC_TOKENS, name_tokens

    tokens = [re.escape(t) for t in name_tokens(name) if t not in _GENERIC_TOKENS and len(t) > 2]
    subject = re.compile(
        rf"\b(?:{'|'.join([_OWN_WORDS, *tokens[:1]])})\b[^.]{{0,160}}?\b(?:{_DEFINES})",
        re.IGNORECASE)
    for sentence in _SENTENCE_RE.split(text or ""):
        for term, pattern in terms.items():
            for match in pattern.finditer(sentence):
                before = sentence[max(0, match.start() - _SELF_SPAN): match.start()]
                if subject.search(before) is None:
                    continue
                if _OTHERS_AFTER.search(sentence[match.end():]) or _OTHERS_BEFORE.search(before):
                    continue
                if any(w in _NEGATION_CUES for w in _WORD_TOKEN_RE.findall(before.lower())):
                    continue
                return term, " ".join(sentence.split())
    return None


def _remember(key: tuple[str, str], value: BusinessSection | None) -> None:
    if len(_CACHE) >= MAX_CACHE_ENTRIES:
        _CACHE.clear()
    _CACHE[key] = value


async def sec_business_exposures(
    issuer: Any, terms: dict[str, re.Pattern[str]], *, cfg: Any, fetcher: Any = None,
) -> tuple[list[Any], int]:
    """``(exposures, fetches)`` from the issuer's latest annual-report business section.

    Nothing when the flag is off, there are no terms, or the identity has no CIK. Never
    raises.
    """
    if not terms or not enabled(cfg):
        return [], 0
    cik = issuer_cik(issuer)
    if cik is None:
        return [], 0
    try:
        section, fetches = await sec_business_section(cik, cfg=cfg, fetcher=fetcher)
    except Exception:  # noqa: BLE001 - belt and braces: screening never fails on this
        return [], 0
    if section is None:
        return [], fetches
    from app.services.discovery.screening import _safe, exposures_from_text

    passage = _safe(section.text, len(section.text) + 1) or ""
    return exposures_from_text(passage, terms, source_url=section.url,
                               source_tier="T1_primary_filing", verified=True), fetches


__all__ = [
    "BUSINESS_FORMS",
    "BusinessSection",
    "business_section",
    "enabled",
    "issuer_cik",
    "latest_annual_document",
    "sec_business_exposures",
    "self_description",
    "sic_match",
    "sic_of",
    "sec_business_section",
]
