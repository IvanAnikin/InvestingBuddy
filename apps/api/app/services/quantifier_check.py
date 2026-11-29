"""ADR-123 — a word of dominance must agree with the shares beside it.

Report 22ae2d91 said "Government payers dominate: Medicare 24% and Veterans Administration
9% of total FY2025 revenue". The shares are the filing's; "dominate" is the writer's, and
33% is not most of anything. The sentence then led the executive synthesis. Deterministic:
only a statement that itself states shares OF something is judged, and only a total below
one half contradicts it.
"""

from __future__ import annotations

import re

DOMINANCE_RE = re.compile(
    r"\b(?:dominat\w{0,5}|predominan\w{0,5}|majority|(?:most|the\s+bulk|bulk)\s+of)\b",
    re.IGNORECASE)
_PAREN_RE = re.compile(r"\([^()]{0,200}\)")
_PCT_RE = re.compile(r"(?<![\w.])(\d{1,3}(?:\.\d{1,2})?)\s?%")
_SHARE_OF_RE = re.compile(
    r"%\s+of\s+(?:[\w-]+\s+){0,4}?(?:revenues?|sales|receipts|profits?|income|assets|"
    r"customers|orders|volumes?|receivables?|production|shares)\b", re.IGNORECASE)
_LEAD_CLAUSE_RE = re.compile(r"^[^:%\d]{0,80}:\s+(?=\S)")


def stated_share(statement: str) -> float | None:
    """The sum of the shares a statement states, parentheses aside; ``None`` when none."""
    text = _PAREN_RE.sub(" ", statement or "")
    if not _SHARE_OF_RE.search(text):
        return None
    shares = [float(m) for m in _PCT_RE.findall(text)]
    return sum(shares) if shares else None


def corrected(statement: str) -> str:
    """``statement``, without a claim of dominance its own shares contradict.

    A leading "X dominate:" clause is dropped; elsewhere the contradiction is stated."""
    if not DOMINANCE_RE.search(statement or ""):
        return statement
    total = stated_share(statement)
    if total is None or total >= 50.0:
        return statement
    lead = _LEAD_CLAUSE_RE.match(statement)
    if lead and DOMINANCE_RE.search(lead.group(0)):
        rest = statement[lead.end():]
        if not DOMINANCE_RE.search(rest):
            return rest[:1].upper() + rest[1:]
    return f"{statement.rstrip('. ')} (the shares stated sum to {total:g}%, less than half)."


def unsupported_dominance(sentence: str, cited_text: str) -> bool:
    """Whether a synthesis sentence claims dominance its cited findings do not."""
    if not DOMINANCE_RE.search(sentence or ""):
        return False
    if "less than half" in cited_text:
        return True
    if DOMINANCE_RE.search(cited_text):
        return False
    return not any(float(p) >= 50.0 for p in _PCT_RE.findall(cited_text))


__all__ = ["DOMINANCE_RE", "corrected", "stated_share", "unsupported_dominance"]
