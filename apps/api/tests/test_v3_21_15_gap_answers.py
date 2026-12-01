"""V3.21.15 (ADR-126): report ``f5392ab9`` (Tactile) — the gap check returned one row for 57
gaps, and the synthesis sized moves in words and called a dismissed suit ongoing."""

from __future__ import annotations

from typing import Any

import pytest

from app.services.pipeline import gap_answers as ga
from app.services.pipeline import professional_research as pr

CREDIT = ("The 2025 Credit Agreement provides a $40.0 million revolving credit facility with a "
          "scheduled maturity date of July 31, 2028.")
COVENANT = ("10-Q Q3 2026: buybacks under the Credit Agreement require leverage no greater than "
            "1.75 to 1.00 and liquidity of at least $30.0m.")
DISMISSED = ("On 21 Aug 2026 the court dismissed with prejudice all False Claims Act claims "
             "against the Company, concluding both Actions.")
NOTE = "The balance sheet carries a 'Commitments and Contingencies' line, but gives no amount."
FILLER = [f"Q3 2026 gross margin item {i} was {i}% on lower costs." for i in range(40)]


def _rows(*statements: str) -> list[dict[str, Any]]:
    return [{"id": f"id{i}", "statement": s} for i, s in enumerate(statements, start=1)]


@pytest.mark.parametrize(("gap", "first"), [
    ("No maturity date, commitment size or pricing for the 2025 Credit Agreement appears.", CREDIT),
    ("No undrawn revolver, credit facility size or covenant terms are disclosed.", CREDIT),
    ("No specific legal proceedings or regulatory actions are described.", DISMISSED),
])
def test_the_answering_finding_leads_the_shortlist(gap: str, first: str) -> None:
    found = ga.shortlist({"description": gap}, _rows(*FILLER, NOTE, COVENANT, DISMISSED, CREDIT))
    assert found[0]["statement"] == first and len(found) <= ga.SHORTLIST
    assert NOTE not in [f["statement"] for f in found]


def test_a_gap_nothing_could_answer_has_no_shortlist() -> None:
    assert ga.shortlist({"description": "No shareholder register in evidence."},
                        _rows(*FILLER, CREDIT)) == []


class _Client:
    def __init__(self, reply: Any) -> None:
        self.reply, self.prompts = reply, []

    async def complete_json(self, _system: str, user: str, **_kw: Any) -> Any:
        self.prompts.append(user)
        return self.reply(user)


async def _run(gap_count: int, reply: Any) -> tuple[dict[str, Any], _Client]:
    import uuid

    from app.services.ledger import store as ledger
    from tests.test_report_reconciliation import session as session_fixture

    agen = session_fixture.__wrapped__()
    session = await agen.__anext__()
    try:
        run = await ledger.open_run(session, mode="standard")
        for statement in (CREDIT, DISMISSED):
            await ledger.record_finding(session, run, statement=statement,
                                        evidence_ids=[str(uuid.uuid4())], question_key="q")
        for i in range(gap_count):
            await ledger.record_gap(
                session, run, question_key="q", gap_type=ledger.GAP_EVIDENCE_UNAVAILABLE,
                description=f"No maturity date for credit agreement variant{i} is disclosed.")
        client = _Client(reply)
        return await ga.answer_gaps(session, run, client=client, subject_name="T"), client
    finally:
        await agen.aclose()


def _labels(prompt: str, kind: str) -> list[str]:
    import re

    return re.findall(rf"\[({kind}\d+)\]", prompt)


async def test_every_gap_is_asked_in_batches_and_only_its_own_shortlist_is_cited() -> None:
    def reply(prompt: str) -> Any:
        finding = _labels(prompt, "F")[0]
        gaps = _labels(prompt, "G")
        return {"answers": [
            {"gap": gaps[0], "verdict": "answered", "findings": [finding]},
            *({"gap": g, "verdict": "none", "findings": []} for g in gaps[1:-1]),
            {"gap": gaps[-1], "verdict": "answered", "findings": ["F99"]}]}

    record, client = await _run(23, reply)
    assert len(client.prompts) == 3 and record["asked"] == record["verdicts"] == 23
    assert DISMISSED not in client.prompts[0]
    assert record["answered"] == 3  # one per batch; the unlisted F99 closes nothing


async def test_a_failed_batch_costs_its_own_gaps() -> None:
    calls: list[int] = []

    def reply(prompt: str) -> Any:
        calls.append(1)
        if len(calls) == 1:
            raise TimeoutError
        return {"answers": [{"gap": _labels(prompt, "G")[0], "verdict": "answered",
                             "findings": _labels(prompt, "F")[:1]}]}

    record, _client = await _run(12, reply)
    assert (record["batches_failed"], record["answered"]) == (1, 1)

    def dead(_prompt: str) -> Any:
        raise TimeoutError

    with pytest.raises(RuntimeError):
        await _run(2, dead)


# ── the synthesis ───────────────────────────────────────────────────────── #

BY_LABEL = {
    "F1": {"statement": "Operating income fell to $9.6M from $11.0M."},
    "F2": {"statement": DISMISSED},
    "F3": {"statement": "The release attributes a slight increase in margin to mix."},
}


@pytest.mark.parametrize(("text", "why"), [
    ("Costs rose, resulting in a slight decline in operating income [F1].", "size_in_words"),
    ("Guidance anticipates moderate revenue growth over the year [F1].", "size_in_words"),
    ("Operating income declined significantly against last year [F1].", "size_in_words"),
    ("Risks include ongoing legal matters under the False Claims Act [F2].",
     "ended_matter_called_ongoing"),
])
def test_unfounded_wording_is_refused(text: str, why: str) -> None:
    assert pr.validate_sentence(text, BY_LABEL) == (False, why)


@pytest.mark.parametrize("text", [
    "Operating income fell while operating expenses rose [F1].",
    "The company maintains a strong cash position and pays no interest [F1].",
    "The court dismissed the False Claims Act complaints with prejudice [F2].",
    "The release speaks of a slight increase in gross margin [F3].",
])
def test_founded_wording_is_kept(text: str) -> None:
    assert pr.validate_sentence(text, BY_LABEL) == (True, None)
