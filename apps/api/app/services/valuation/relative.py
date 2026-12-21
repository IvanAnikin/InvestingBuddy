"""V3.23 (ADR-133) — relative valuation: the subject's multiples beside its competitors'.

Pure arithmetic over each company's own SEC ``companyfacts`` and one dated close; no
estimate and no model:

* **Flows** over the last twelve months (``trailing.trailing_twelve_months``) or, when the
  newest filing is the annual report, the fiscal year itself. Revenue, operating income
  (EBIT), D&A, operating cash flow, capex and net income.
* **EBITDA** = EBIT + D&A, both over the same twelve months; without a D&A figure there is
  no EBITDA (never EBIT alone under that name).
* **FCF** = operating cash flow − capex.
* **EV** = market cap + net debt. Net debt follows ADR-118/120 (``quarterly_balance_from_facts``
  or the normaliser's annual record). A filer that tags no debt concept at all is valued
  with ``net_debt_basis = "no_debt_tagged"`` (EV = market cap − cash) and the table says so.
* **Multiples** EV/Sales, EV/EBITDA, EV/EBIT, EV/FCF and P/E. A non-positive denominator is
  ``not_meaningful``, never a negative or zero multiple.
* **Medians** only over at least ``MIN_PEERS`` peers that are size-comparable, not a
  conglomerate and not an outlier for that multiple.

A multiple says how the market prices a company relative to one disclosed figure. It is
not a judgement of value; nothing here says cheap or dear.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date
from statistics import median
from typing import Any

from app.services.valuation import trailing

BLOCK_VERSION = "2026-12-21.1"
MIN_PEERS = 3
#: A peer outside this band of the subject's market cap is listed but not in a median.
SIZE_BAND = (0.1, 10.0)
#: A peer with more than this multiple of the subject's revenue is a group, not a peer.
CONGLOMERATE_REVENUE_RATIO = 20.0
#: A multiple above this is shown, marked, and kept out of the median.
OUTLIER_MULTIPLE = 100.0
#: A peer close older than this many days before the subject's is marked stale.
STALE_PRICE_DAYS = 7

MULTIPLES: tuple[str, ...] = ("ev_sales", "ev_ebitda", "ev_ebit", "ev_fcf", "pe")
CONTEXT: tuple[str, ...] = ("revenue_growth_pct", "ebitda_margin_pct", "ebit_margin_pct")

DA_CONCEPTS: tuple[str, ...] = (
    "DepreciationDepletionAndAmortization",
    "DepreciationAndAmortization",
    "DepreciationAmortizationAndAccretionNet",
    "DepreciationAmortizationAndOther",
)
_FLOW_CONCEPTS: dict[str, tuple[str, ...]] = {
    key: concepts for key, _label, _unit, concepts in trailing.FLOWS
}
_FLOW_CONCEPTS["depreciation_amortization"] = DA_CONCEPTS


def twelve_months(facts: Mapping[str, Any], key: str) -> dict[str, Any] | None:
    """``{"value", "period_end", "basis", "concept"}`` over the newest twelve months.

    The trailing twelve months when a 10-Q follows the newest 10-K; otherwise the newest
    fiscal year from the 10-K. ``None`` when neither is tagged.
    """
    concepts = _FLOW_CONCEPTS[key]
    ttm = trailing.trailing_twelve_months(facts, key, concepts)
    rows = trailing._newest_rows(facts, key, concepts)  # noqa: SLF001 - same module family
    years = [r for r in rows if trailing._YEAR[0] <= r["days"] <= trailing._YEAR[1]  # noqa: SLF001
             and r["form"].startswith("10-K")]
    year = max(years, key=lambda r: r["end"]) if years else None
    if ttm is not None and (year is None or ttm["period_end"] > year["end"].isoformat()):
        return {"value": float(ttm["value"]), "period_end": ttm["period_end"], "basis": "ttm",
                "concept": ttm["concept"]}
    if year is None:
        return None
    newer_q = [r for r in rows if r["form"].startswith("10-Q") and r["end"] > year["end"]]
    if newer_q and ttm is None:
        # A 10-Q is newer, but its parts do not line up: the year is a year old, and it is
        # labelled so rather than passed off as current.
        return {"value": year["value"], "period_end": year["end"].isoformat(),
                "basis": "fiscal_year_older_than_newest_10q", "concept": year["concept"]}
    return {"value": year["value"], "period_end": year["end"].isoformat(),
            "basis": "fiscal_year", "concept": year["concept"]}


def revenue_growth(facts: Mapping[str, Any]) -> tuple[float | None, str | None]:
    """Revenue growth in % and its basis: the newest year to date against the same period a
    year earlier when a 10-Q follows the 10-K, else the newest fiscal year against the one
    before. ``(None, None)`` when no pair lines up."""
    rows = trailing._newest_rows(facts, "revenue")  # noqa: SLF001
    if not rows:
        return None, None
    newest = max(rows, key=lambda r: (r["end"], r["days"]))
    if newest["form"].startswith("10-Q"):
        at_end = [r for r in rows if r["end"] == newest["end"] and r["form"].startswith("10-Q")]
        row = max(at_end, key=lambda r: r["days"])
        basis = f"{max(1, round(row['days'] / 30.44))} months to {row['end'].isoformat()}"
    else:
        years = [r for r in rows if trailing._YEAR[0] <= r["days"] <= trailing._YEAR[1]]  # noqa: SLF001
        if not years:
            return None, None
        row = max(years, key=lambda r: r["end"])
        basis = f"fiscal year to {row['end'].isoformat()}"
    prior = trailing._year_earlier(rows, row)  # noqa: SLF001
    if prior is None or prior["value"] <= 0:
        return None, None
    return round((row["value"] / prior["value"] - 1.0) * 100.0, 1), basis


def _ratio(numerator: float | None, denominator: float | None) -> tuple[float | None, bool]:
    """``(multiple, not_meaningful)``."""
    if numerator is None or denominator is None:
        return None, False
    if denominator <= 0 or numerator <= 0:
        return None, True
    return round(numerator / denominator, 2), False


def _pct(part: float | None, whole: float | None) -> float | None:
    if part is None or whole is None or whole <= 0:
        return None
    return round(part / whole * 100.0, 1)


def company_row(
    facts: Mapping[str, Any],
    *,
    name: str,
    ticker: str | None,
    cik: str | None,
    role: str,
    market_cap: Mapping[str, Any] | None,
    balance: Mapping[str, Any] | None,
    debt_tagged: bool,
    sources: Sequence[str] = (),
) -> dict[str, Any]:
    """One table row. ``market_cap`` = {amount, price, price_date, shares, shares_as_of,
    price_source_url}; ``balance`` = {total_debt, cash, period_end} (absolute USD)."""
    flows = {key: twelve_months(facts, key) for key in (
        "revenue", "operating_profit", "depreciation_amortization", "net_income",
        "operating_cash_flow", "capital_expenditure")}

    def value(key: str) -> float | None:
        f = flows.get(key)
        return None if f is None else float(f["value"])

    revenue, ebit, da = value("revenue"), value("operating_profit"), value(
        "depreciation_amortization")
    # EBITDA only when EBIT and D&A cover the same twelve months.
    ebitda = None
    if ebit is not None and da is not None and (
            flows["operating_profit"] or {}).get("period_end") == (
            flows["depreciation_amortization"] or {}).get("period_end"):
        ebitda = ebit + da
    ocf, capex = value("operating_cash_flow"), value("capital_expenditure")
    fcf = None
    if ocf is not None and capex is not None and (flows["operating_cash_flow"] or {}).get(
            "period_end") == (flows["capital_expenditure"] or {}).get("period_end"):
        fcf = ocf - capex
    net_income = value("net_income")

    cap = float(market_cap["amount"]) if market_cap and market_cap.get("amount") else None
    net_debt, basis = None, None
    if balance is not None and balance.get("cash") is not None:
        cash = float(balance["cash"])
        if balance.get("total_debt") is not None:
            net_debt, basis = float(balance["total_debt"]) - cash, "tagged"
        elif not debt_tagged:
            net_debt, basis = -cash, "no_debt_tagged"
    ev = None if cap is None or net_debt is None else cap + net_debt

    row: dict[str, Any] = {
        "name": name, "ticker": ticker, "cik": cik, "role": role,
        "price": (market_cap or {}).get("price"), "price_date": (market_cap or {}).get(
            "price_date"),
        "shares": (market_cap or {}).get("shares"),
        "shares_as_of": (market_cap or {}).get("shares_as_of"),
        "market_cap": cap, "net_debt": net_debt, "net_debt_basis": basis, "ev": ev,
        "revenue_ttm": revenue, "ebitda_ttm": ebitda, "ebit_ttm": ebit, "fcf_ttm": fcf,
        "net_income_ttm": net_income,
        "period_end": (flows["revenue"] or {}).get("period_end"),
        "period_basis": (flows["revenue"] or {}).get("basis"),
        "balance_period_end": (balance or {}).get("period_end"),
        "not_meaningful": [], "flags": [], "sources": [s for s in sources if s],
    }
    growth, growth_basis = revenue_growth(facts)
    row["revenue_growth_pct"], row["revenue_growth_basis"] = growth, growth_basis
    row["ebitda_margin_pct"] = _pct(ebitda, revenue) if ebitda is not None else None
    row["ebit_margin_pct"] = None if ebit is None or not revenue or revenue <= 0 else round(
        ebit / revenue * 100.0, 1)
    row["fcf_margin_pct"] = None if fcf is None or not revenue or revenue <= 0 else round(
        fcf / revenue * 100.0, 1)
    for key, num, den in (("ev_sales", ev, revenue), ("ev_ebitda", ev, ebitda),
                          ("ev_ebit", ev, ebit), ("ev_fcf", ev, fcf), ("pe", cap, net_income)):
        multiple, nm = _ratio(num, den)
        row[key] = multiple
        if nm:
            row["not_meaningful"].append(key)
        if multiple is not None and multiple > OUTLIER_MULTIPLE:
            row["flags"].append(f"outlier:{key}")
    if basis == "no_debt_tagged":
        row["flags"].append("no_debt_tagged")
    return row


def _day(value: Any) -> date | None:
    try:
        return date.fromisoformat(str(value)[:10]) if value else None
    except ValueError:
        return None


def relative_valuation_block(
    subject: Mapping[str, Any], peers: Sequence[Mapping[str, Any]], *, min_peers: int = MIN_PEERS,
) -> dict[str, Any] | None:
    """The table: subject, peers, medians and the subject against them. ``None`` when the
    subject has no market cap (nothing to compare)."""
    if subject.get("market_cap") is None:
        return None
    subject = dict(subject)
    rows: list[dict[str, Any]] = []
    s_cap, s_rev = subject.get("market_cap"), subject.get("revenue_ttm")
    s_day = _day(subject.get("price_date"))
    for peer in peers:
        row = dict(peer)
        row["flags"] = list(row.get("flags") or [])
        cap, rev = row.get("market_cap"), row.get("revenue_ttm")
        if cap and s_cap and not (SIZE_BAND[0] <= cap / s_cap <= SIZE_BAND[1]):
            row["flags"].append("size_outlier")
        if rev and s_rev and s_rev > 0 and rev / s_rev > CONGLOMERATE_REVENUE_RATIO:
            row["flags"].append("conglomerate")
        p_day = _day(row.get("price_date"))
        if s_day and p_day and (s_day - p_day).days > STALE_PRICE_DAYS:
            row["flags"].append("stale_price")
        row["in_median"] = not ({"size_outlier", "conglomerate"} & set(row["flags"]))
        rows.append(row)

    medians: dict[str, float | None] = {}
    counts: dict[str, int] = {}
    for key in (*MULTIPLES, *CONTEXT):
        values = [float(r[key]) for r in rows if r.get("in_median") and r.get(key) is not None
                  and f"outlier:{key}" not in r["flags"]]
        counts[key] = len(values)
        medians[key] = round(median(values), 2) if len(values) >= min_peers else None
    vs: dict[str, float | None] = {}
    for key in MULTIPLES:
        own, med = subject.get(key), medians.get(key)
        vs[key] = None if own is None or not med else round((float(own) / med - 1.0) * 100.0, 1)
    return {
        "version": BLOCK_VERSION,
        "valuation_date": subject.get("price_date"),
        "currency": "USD",
        "subject": subject,
        "peers": rows,
        "medians": medians,
        "medians_n": counts,
        "vs_median_pct": vs,
        "min_peers": min_peers,
        "note": ("Multiples over the last twelve months (or the newest fiscal year) from each "
                 "company's SEC filings; market cap = cover-page shares × the latest close. "
                 "A median needs at least {n} comparable peers; peers far larger or smaller, "
                 "groups and outliers are shown but not in it. Arithmetic, not a judgement of "
                 "value.").format(n=min_peers),
    }


def table_numbers(block: Mapping[str, Any] | None) -> list[float]:
    """Every figure a reader sees in the table, for the narrative figure check."""
    if not block:
        return []
    out: list[float] = []
    for row in [block.get("subject") or {}, *(block.get("peers") or [])]:
        for key in (*MULTIPLES, *CONTEXT, "market_cap", "ev", "revenue_ttm", "ebitda_ttm",
                    "ebit_ttm", "fcf_ttm", "net_income_ttm", "price", "fcf_margin_pct"):
            if isinstance(row.get(key), (int, float)):
                out.append(float(row[key]))
    for mapping in (block.get("medians") or {}, block.get("vs_median_pct") or {}):
        out.extend(float(v) for v in mapping.values() if isinstance(v, (int, float)))
    return out


__all__ = [
    "BLOCK_VERSION", "DA_CONCEPTS", "MIN_PEERS", "MULTIPLES", "company_row",
    "relative_valuation_block", "revenue_growth", "table_numbers", "twelve_months",
]
