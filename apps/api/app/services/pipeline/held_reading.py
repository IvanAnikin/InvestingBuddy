"""ADR-123 — read the passages of the held filings a report cannot do without.

THE DEFECT
==========
Report 22ae2d91 (Tactile) held its 10-K (751 chunks) and newest 10-Q (174 chunks) and
left 18 gaps as "a passage naming … that no finding has read": the dismissed False Claims
Act suit, the credit facility's covenants, the nine-month cash flow, the buybacks and the
fall in quarterly operating profit. ADR-094 LOCATES such a passage and deliberately never
reads it. Nothing else did either.

WHAT THIS STEP DOES
===================
After the investigation and before the Council, a bounded number of READS: for a fixed
list of subjects every company report needs, and for the topics of the gaps still open,
search the held primary documents (lexical, no web), take the passages that carry the
topic — the newest filings first — and hand them to the SAME investigator write-up, with
the same citation guard, subject guards and period rules. A finding it returns is recorded
in the ledger under its question; the gaps it writes are not (the run's own gaps stand and
are reconciled against the new findings afterwards).

Bounded: ``MAX_READS`` model calls, ``MAX_SECONDS`` of wall clock. Never raises.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from app.services.agents import document_reread as dr
from app.services.corpus.query_terms import keyword_query
from app.services.ledger import store as ledger

logger = logging.getLogger(__name__)

MAX_READS = 11
MAX_SECONDS = 300.0
MAX_PASSAGES = 8
#: Of those, how many the newest filings (within this many days of the newest) lead with.
NEWEST_PASSAGES = 5
NEWEST_WINDOW_DAYS = 60
#: The passages a read's own query may add first.
DIRECT_PASSAGES = 4


@dataclass(frozen=True)
class Read:
    question_key: str
    topics: tuple[str, ...]
    ask: str
    #: The filing's own words for it, searched besides the lexicon's. Its best passages are
    #: read whether or not the lexicon recognises them: a results discussion says "sales of
    #: our airway clearance products decreased 25%", not "segment".
    query: str = ""


#: What every company report needs from the issuer's own filings.
CORE_READS: tuple[Read, ...] = (
    Read("profitability", ("operating_margin", "earnings_per_share"),
         "operating income, net income, operating expenses and EPS of the NEWEST quarter "
         "and year to date against the same period a year earlier, and what the filing "
         "says caused the change",
         "income from operations total operating expenses net income three months ended"),
    Read("products_and_revenue_mix", ("segment", "revenue"),
         "revenue by product line or segment for the newest quarter and year to date "
         "against a year earlier, including any line that declined",
         "sales revenue product line increased decreased percent three months compared"),
    Read("cash_generation_and_funding", ("operating_cash_flow", "capex"),
         "cash from operations and capital expenditure of the newest year-to-date period "
         "against a year earlier, and the stated cause of the change"),
    Read("balance_sheet_risk", ("total_debt", "commitments"),
         "credit facilities and debt: amounts drawn and available, maturity, interest and "
         "the covenants that apply",
         "credit agreement revolving credit facility scheduled maturity date financial "
         "covenants maximum leverage ratio borrowings outstanding"),
    Read("material_risks", ("legal",),
         "legal proceedings and investigations: the parties, what is alleged, the current "
         "status or outcome and its date",
         "complaint court dismissed prejudice alleged lawsuit False Claims Act"),
    Read("capital_allocation", ("capital_returns", "acquisitions"),
         "share repurchases (amount, period, authorisation left) and acquisitions (price, "
         "contingent payments)"),
    Read("upcoming_catalysts", ("guidance",),
         "the company's own outlook with its figures and period"),
    # ADR-125: its own read. One read for outlook AND products spent its passages on the
    # outlook: Tactile's 10-Q states the AffloVest Gen 6 clearance (April 2026) and launch
    # (June 2026), and the report said no new product was named.
    Read("upcoming_catalysts", ("regulatory_status",),
         "products cleared, approved, submitted or launched, each with its date and what "
         "it is for, newest first, and any launch or submission announced for the future",
         "received 510(k) clearance approval commercially launched next-generation product "
         "submission expected launch"),
    Read("customers_and_end_markets", ("customer_concentration",),
         "each payer's or customer's share of revenue with its period",
         "payers insurers Medicare customers accounted percent of total revenue"),
)


@dataclass
class HeldReading:
    reads: list[dict[str, Any]] = field(default_factory=list)
    findings: int = 0
    stopped_by: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {"version": 1, "findings": self.findings, "reads": list(self.reads),
                "stopped_by": self.stopped_by,
                "note": ("Passages of the issuer's held filings read after the "
                         "investigation; every finding passed the investigator's own "
                         "citation and subject checks.")}


def plan_reads(question_keys: Sequence[str], gaps: Sequence[Mapping[str, Any]]) -> list[Read]:
    """The reads to run (pure): the core list, then questions with open gaps.

    ``gaps``: ``{question_key, topics}``. A gap's topics join its question's core read; a
    question with no core read gets one of its own, most gaps first.
    """
    known = set(question_keys)
    extra: dict[str, list[str]] = {}
    count: dict[str, int] = {}
    for gap in gaps:
        key = str(gap.get("question_key") or "")
        topics = [t for t in gap.get("topics") or () if t in dr.TOPICS_BY_KEY]
        if key not in known or not topics:
            continue
        count[key] = count.get(key, 0) + 1
        bucket = extra.setdefault(key, [])
        bucket.extend(t for t in topics if t not in bucket)
    out: list[Read] = []
    for read in CORE_READS:
        if read.question_key not in known:
            continue
        merged = tuple(dict.fromkeys([*read.topics, *extra.pop(read.question_key, [])]))
        out.append(replace(read, topics=merged[:4]))
    for key in sorted(extra, key=lambda k: (-count[k], k)):
        labels = " and ".join(dr.label_of(t) for t in extra[key][:3])
        out.append(Read(key, tuple(extra[key][:3]), f"{labels}, with figures and periods"))
    return out[:MAX_READS]


def choose_passages(
    hits: Sequence[Mapping[str, Any]], topics: Sequence[str],
    direct: Sequence[Mapping[str, Any]] = (),
) -> list[dict[str, Any]]:
    """The passages handed to one read (pure): the best of its own query, then those that
    carry a topic, the newest filings first."""
    seen: set[str] = set()
    carrying: list[dict[str, Any]] = []
    newest_direct = max((str(h.get("published_at") or "")[:10] for h in direct), default="")
    for hit in direct:
        ident = str(hit.get("evidence_id") or "")
        if ident and ident not in seen and not dr.is_boilerplate(str(hit.get("text") or "")) and (
                _within(str(hit.get("published_at") or ""), newest_direct)):
            seen.add(ident)
            carrying.append(dict(hit))
        if len(carrying) >= DIRECT_PASSAGES:
            break
    for hit in dr.rank_hits([dict(h) for h in hits], topics, topics):
        ident = str(hit.get("evidence_id") or "")
        text = str(hit.get("text") or "")
        if not ident or ident in seen or dr.is_boilerplate(text):
            continue
        if not dr.metrics_carried(text, topics):
            continue
        seen.add(ident)
        carrying.append(dict(hit))
    days = sorted({str(h.get("published_at") or "")[:10] for h in carrying}, reverse=True)
    newest = next((d for d in days if d), "")
    recent = [h for h in carrying if _within(str(h.get("published_at") or ""), newest)]
    lead = recent[:NEWEST_PASSAGES]
    ids = {h["evidence_id"] for h in lead}
    rest = [h for h in carrying if h["evidence_id"] not in ids]
    return [*lead, *rest][:MAX_PASSAGES]


def _within(published: str, newest: str) -> bool:
    from datetime import date

    try:
        return (date.fromisoformat(newest[:10])
                - date.fromisoformat(published[:10])).days <= NEWEST_WINDOW_DAYS
    except ValueError:
        return False


async def read_held_passages(
    session: Any, run: Any, *, plan: Any, inventory: Sequence[Mapping[str, Any]] | None,
    search: Any, write_up: Any, wall_seconds: float = MAX_SECONDS,
) -> HeldReading:
    """Run the reads and record their findings. ``search(query) -> hits | None``;
    ``write_up(role_id, question, passages, established) -> [FindingDraft]``."""
    from sqlalchemy import select

    from app.models.ledger import ResearchFinding, ResearchGap
    from app.services.director.loop import _domain_of
    from app.services.director.ownership import OwnershipIndex
    from app.services.pipeline import gap_resolution as gr

    result = HeldReading()
    if not any(int(d.get("indexed_chunks") or 0) for d in inventory or ()):
        result.stopped_by = "no_indexed_primary_document"
        return result
    questions = {q.key: q for q in plan.questions}
    rows = (await session.execute(
        select(ResearchGap).where(ResearchGap.research_run_id == run.id))).scalars().all()
    gaps = [
        {"question_key": g.question_key, "topics": gr.gap_topics(g.description)}
        for g in rows
        if g.status != ledger.GAP_CLOSED
        and gr.plan_gap(gr.gap_input_of(g)).route == gr.ROUTE_REREAD
    ]
    ownership = OwnershipIndex()
    held = (await session.execute(
        select(ResearchFinding).where(
            ResearchFinding.research_run_id == run.id,
            ResearchFinding.verification_status != "withdrawn"))).scalars().all()
    for f in held:
        ownership.add(str(f.id), domain=f.domain, question_key=f.question_key,
                      statement=f.statement, evidence_ids=f.evidence_ids_json or (),
                      direction=f.direction)
    deadline = time.monotonic() + max(0.0, min(wall_seconds, MAX_SECONDS))
    cache: dict[str, list[dict[str, Any]] | None] = {}
    round_index = int(getattr(run, "rounds_completed", 0) or 0)
    for read in plan_reads(list(questions), gaps):
        if time.monotonic() > deadline:
            result.stopped_by = "time_budget"
            break
        record: dict[str, Any] = {"question_key": read.question_key,
                                  "topics": list(read.topics)}
        result.reads.append(record)
        hits: list[dict[str, Any]] = []
        for query in gr.reread_queries(read.topics, limit=4):
            if query not in cache:
                cache[query] = await search(query)
            hits.extend(cache[query] or [])
        direct: list[dict[str, Any]] = []
        own = keyword_query(read.query) or read.query
        if own:
            if own not in cache:
                cache[own] = await search(own)
            direct = list(cache[own] or [])
        passages = choose_passages(hits, read.topics, direct)
        record["passages"] = len(passages)
        if not passages:
            record["outcome"] = "no_passage"
            continue
        original = questions[read.question_key]
        question = replace(
            original,
            text=(f"{original.text} Read ONLY the passages given, from the company's own "
                  f"filings, and state what they establish about: {read.ask}. Give every "
                  "figure with its period and, where the passage states it, the figure a "
                  "year earlier. Write no gap."),
        )
        role_id = original.owner_role or "risk_analyst"
        try:
            drafts = await write_up(role_id, question, passages)
        except Exception as exc:  # noqa: BLE001 - one read costs itself only
            record["outcome"] = f"failed:{type(exc).__name__}"
            continue
        written = 0
        task = None
        for draft in drafts:
            withheld = bool(getattr(draft, "withheld", False))
            if not withheld and ownership.restated_by(
                    draft.statement, draft.evidence_ids, draft.direction) is not None:
                continue
            if task is None:
                task = await ledger.add_task(
                    session, run, role=role_id, question_keys=[read.question_key],
                    round_index=round_index)
            domain = _domain_of(original, role_id)
            try:
                async with session.begin_nested():
                    row = await record_draft(
                        session, run, draft, task=task, role_id=role_id, domain=domain)
            except Exception:  # noqa: BLE001 - unsupported or refused: not a finding
                continue
            if withheld:
                continue
            written += 1
            ownership.add(str(row.id), domain=domain, question_key=draft.question_key,
                          statement=draft.statement, evidence_ids=draft.evidence_ids,
                          direction=draft.direction)
        if task is not None:
            await ledger.finish_task(session, task, status=ledger.TASK_COMPLETE)
        record["findings"] = written
        record["outcome"] = "read"
        result.findings += written
    return result


async def record_draft(
    session: Any, run: Any, draft: Any, *, task: Any, role_id: str, domain: str | None,
) -> Any:
    """One investigator draft into the ledger, with the fields the loop records."""
    from app.services.research_fields import claim_key_for

    return await ledger.record_finding(
        session, run,
        statement=draft.statement, evidence_ids=draft.evidence_ids,
        calculation_ids=draft.calculation_ids, task=task, question_key=draft.question_key,
        mechanism=draft.mechanism, direction=draft.direction, confidence=draft.confidence,
        period_key=draft.period_key, period_type=getattr(draft, "period_basis", None),
        scope_key=draft.scope_key, scope_type=getattr(draft, "scope_type", None),
        originating_role=role_id, domain=domain,
        topic_key=(f"{domain}.{draft.question_key}" if domain and draft.question_key else None),
        source_kinds=draft.source_kinds, claim_key=claim_key_for(draft.statement),
        source_published_at=getattr(draft, "source_published_at", None),
        support=tuple(getattr(draft, "support", ()) or ()),
        statement_kind=getattr(draft, "statement_kind", None),
        statement_kind_basis=getattr(draft, "statement_kind_basis", None),
        verification_status=("withdrawn" if getattr(draft, "withheld", False)
                             else "unverified"),
    )


__all__ = ["CORE_READS", "HeldReading", "Read", "choose_passages", "plan_reads",
           "read_held_passages", "record_draft"]
