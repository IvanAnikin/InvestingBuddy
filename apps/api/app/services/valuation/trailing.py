"""ADR-123 — trailing twelve months and the newest quarter, from the filer's own XBRL.

The report read the balance sheet at the newest 10-Q (ADR-120) and profit and cash flow
at the last fiscal year. For Tactile (report 22ae2d91) that mixed a September 2026 net
debt with 2025 flows: EV/EBIT 19.0x against 16.5x trailing, and free cash flow 40.4m
against 29.0m. It also left the newest quarter, where operating profit fell, unread.

Pure arithmetic over ``companyfacts``; no estimate:

* ``trailing_twelve_months`` = fiscal year + newest year-to-date - the same period a year
  earlier, all three from ONE concept, ONE fiscal calendar and 10-K/10-Q filings.
* ``latest_period_block`` = each figure of the newest quarter and year to date beside the
  comparative for the same period one year earlier.

A figure whose parts do not line up is absent, never approximated.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date
from typing import Any

BLOCK_VERSION = "2026-11-29.1"

#: (key, label, unit, concepts in order of preference).
FLOWS: tuple[tuple[str, str, str, tuple[str, ...]], ...] = (
    ("revenue", "Revenue", "USD", (
        "Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax", "SalesRevenueNet",
        "RevenueFromContractWithCustomerIncludingAssessedTax")),
    ("operating_profit", "Operating profit", "USD", ("OperatingIncomeLoss",)),
    ("net_income", "Net income", "USD", ("NetIncomeLoss", "ProfitLoss")),
    ("eps_diluted", "Diluted EPS", "USD/shares", ("EarningsPerShareDiluted",)),
    ("operating_cash_flow", "Operating cash flow", "USD", (
        "NetCashProvidedByUsedInOperatingActivities",
        "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations")),
    ("capital_expenditure", "Capital expenditure", "USD", (
        "PaymentsToAcquirePropertyPlantAndEquipment",)),
)
_CONCEPTS = {key: concepts for key, _label, _unit, concepts in FLOWS}
_UNITS = {key: unit for key, _label, unit, _concepts in FLOWS}

_QUARTER, _YEAR = (80, 100), (350, 380)
_YTD = (80, 285)
_YEAR_APART = (355, 375)
_SAME_LENGTH = 10
MAX_AGE_DAYS = 220


def _rows(facts: Mapping[str, Any], concept: str, unit: str) -> list[dict[str, Any]]:
    """Dated flow facts of one concept; the latest filing wins for a repeated period."""
    us_gaap = ((facts or {}).get("facts") or {}).get("us-gaap") or {}
    best: dict[tuple[date, date], dict[str, Any]] = {}
    for raw in ((us_gaap.get(concept) or {}).get("units") or {}).get(unit) or []:
        form = str(raw.get("form") or "")
        if form.split("/")[0] not in ("10-K", "10-Q"):
            continue
        try:
            start = date.fromisoformat(str(raw["start"])[:10])
            end = date.fromisoformat(str(raw["end"])[:10])
            value = float(raw["val"])
        except (KeyError, TypeError, ValueError):
            continue
        row = {"start": start, "end": end, "value": value, "days": (end - start).days,
               "form": form, "filed": str(raw.get("filed") or ""), "accn": raw.get("accn"),
               "concept": concept}
        held = best.get((start, end))
        if held is None or row["filed"] > held["filed"]:
            best[(start, end)] = row
    return list(best.values())


def _year_earlier(rows: Sequence[Mapping[str, Any]], row: Mapping[str, Any]) -> Any:
    found = [r for r in rows
             if _YEAR_APART[0] <= (row["end"] - r["end"]).days <= _YEAR_APART[1]
             and abs(r["days"] - row["days"]) <= _SAME_LENGTH]
    return max(found, key=lambda r: r["filed"]) if found else None


def _newest_rows(facts: Mapping[str, Any], key: str,
                 concepts: Sequence[str] | None = None) -> list[dict[str, Any]]:
    """The concept whose newest fact is newest; at one end, the largest (a total is larger
    than the part of it the filer also tags). ``concepts`` overrides ``FLOWS`` (V3.23)."""
    unit = _UNITS.get(key, "USD")
    candidates = [r for r in (_rows(facts, c, unit) for c in (concepts or _CONCEPTS[key])) if r]
    if not candidates:
        return []
    def rank(rows: list[dict[str, Any]]) -> tuple[date, float]:
        end = max(r["end"] for r in rows)
        return end, max(r["value"] for r in rows if r["end"] == end) if key == "revenue" else 0.0
    return max(candidates, key=rank)


def trailing_twelve_months(facts: Mapping[str, Any], key: str,
                           concepts: Sequence[str] | None = None) -> dict[str, Any] | None:
    """One flow over the trailing twelve months, with its three parts, or ``None``."""
    rows = _newest_rows(facts, key, concepts)
    years = [r for r in rows if _YEAR[0] <= r["days"] <= _YEAR[1] and r["form"].startswith("10-K")]
    if not years:
        return None
    year = max(years, key=lambda r: r["end"])
    ytd = [r for r in rows if r["form"].startswith("10-Q") and r["end"] > year["end"]
           and 0 <= (r["start"] - year["end"]).days <= 7 and _YTD[0] <= r["days"] <= _YTD[1]]
    if not ytd:
        return None
    current = max(ytd, key=lambda r: r["end"])
    prior = _year_earlier(rows, current)
    if prior is None:
        return None
    return {
        "value": year["value"] + current["value"] - prior["value"],
        "period": f"TTM to {current['end'].isoformat()}",
        "period_end": current["end"].isoformat(),
        "fiscal_year_value": year["value"], "fiscal_year_end": year["end"].isoformat(),
        "year_to_date": current["value"], "prior_year_to_date": prior["value"],
        "concept": current["concept"], "filed": current["filed"],
        "formula": "fiscal year + newest year to date - same period a year earlier",
    }


def _comparison(row: Mapping[str, Any], prior: Mapping[str, Any]) -> dict[str, Any]:
    change = None
    if prior["value"] > 0:
        change = round((row["value"] / prior["value"] - 1.0) * 100.0, 1)
    return {"value": row["value"], "prior": prior["value"], "change_pct": change,
            "period_end": row["end"].isoformat(), "prior_period_end": prior["end"].isoformat(),
            "months": max(1, round(row["days"] / 30.44)), "concept": row["concept"],
            "filed": row["filed"], "accession": row["accn"]}


def latest_period_block(
    facts: Mapping[str, Any], *, source_url: str | None, today: date,
) -> dict[str, Any] | None:
    """The newest 10-Q quarter and year to date, each beside the year before, or ``None``."""
    quarter: list[dict[str, Any]] = []
    ytd: list[dict[str, Any]] = []
    trailing: list[dict[str, Any]] = []
    newest: date | None = None
    per_flow = {key: _newest_rows(facts, key) for key, *_ in FLOWS}
    for rows in per_flow.values():
        for r in rows:
            if r["form"].startswith("10-Q") and (newest is None or r["end"] > newest):
                newest = r["end"]
    if newest is None or (today - newest).days > MAX_AGE_DAYS:
        return None
    years = [r["end"] for rows in per_flow.values() for r in rows
             if r["form"].startswith("10-K") and _YEAR[0] <= r["days"] <= _YEAR[1]]
    if years and max(years) >= newest:
        return None  # the newest annual report is later: its own figures are the newest
    for key, label, unit, _concepts in FLOWS:
        rows = [r for r in per_flow[key] if r["form"].startswith("10-Q")]
        at_end = [r for r in rows if r["end"] == newest]
        for target, low, high in ((quarter, *_QUARTER), (ytd, _QUARTER[1] + 1, _YTD[1])):
            own = [r for r in at_end if low <= r["days"] <= high]
            row = max(own, key=lambda r: r["days"]) if own else None
            prior = _year_earlier(per_flow[key], row) if row else None
            if row and prior:
                target.append({"key": key, "label": label, "unit": unit,
                               **_comparison(row, prior)})
        if unit == "USD":
            ttm = trailing_twelve_months(facts, key)
            if ttm is not None and ttm["period_end"] == newest.isoformat():
                trailing.append({"key": key, "label": label, "unit": unit, **ttm})
    if not quarter and not ytd:
        return None
    return {
        "version": BLOCK_VERSION, "period_end": newest.isoformat(), "currency": "USD",
        "quarter": quarter, "year_to_date": ytd, "trailing": trailing,
        "source_url": source_url,
        "note": ("Figures the issuer tagged in its 10-Q and 10-K filings, each beside the same "
                 "period a year earlier; changes and trailing twelve months are arithmetic "
                 "over them. No estimate."),
    }


def facts_url(facts: Mapping[str, Any]) -> str | None:
    cik = str((facts or {}).get("cik") or "").strip()
    return (f"https://data.sec.gov/api/xbrl/companyfacts/CIK{int(cik):010d}.json"
            if cik.isdigit() else None)


__all__ = ["BLOCK_VERSION", "facts_url", "latest_period_block", "trailing_twelve_months"]
