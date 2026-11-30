"""V3.22 — simulated portfolios: prices, trades, ownership and isolation (ADR-124)."""

from __future__ import annotations

import asyncio
import base64
import os
import pathlib
import uuid
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, Request
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.pool import StaticPool

from app.api.v1 import me as api
from app.core.config import settings
from app.core.staging_auth import install_staging_basic_auth
from app.db.base import Base
from app.db.session import get_db
from app.integrations.financial_data_provider import ProviderStatus
from app.integrations.providers.eodhd_provider import EodhdNotFoundError
from app.main import app
from app.models.company import Company
from app.models.report import Report
from app.models.simulated_portfolio import SecurityDailyPrice, SimulatedTrade
from app.services.simulated import prices

TODAY = date(2026, 11, 25)  # a Wednesday; the expected close is Tuesday the 24th
ME = {"X-IB-User-Email": "Owner@Example.com", "X-IB-User-Role": "member"}
OTHER = {"X-IB-User-Email": "other@example.com", "X-IB-User-Role": "admin"}
BASE = "/api/v1/me/simulated"
LISTING = ("ALP", "US")


@compiles(JSONB, "sqlite")
def _jsonb_as_json(element, compiler, **kw):  # noqa: ANN001, ANN202
    return "JSON"


@pytest.fixture
async def maker():  # noqa: ANN201
    url = os.environ.get("V3_TEST_POSTGRES_URL_SIMULATED")
    engine = (create_async_engine(url) if url else
              create_async_engine("sqlite+aiosqlite:///:memory:", poolclass=StaticPool,
                                  connect_args={"check_same_thread": False}))
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    yield factory
    if url:
        async with factory() as s:
            for model in (SimulatedTrade, SecurityDailyPrice, Report, Company):
                await s.execute(delete(model))
            await s.commit()
    await engine.dispose()


class Provider:
    """Stands in for EODHD; counts calls and records what it was asked."""

    def __init__(self) -> None:
        self.calls: list[tuple] = []
        self.bars: list[tuple[date, float, float | None]] = []
        self.error: Exception | None = None
        self.status = ProviderStatus.ok

    def get_provider_status(self) -> ProviderStatus:
        return self.status

    async def get_price_history(self, ticker, exchange=None, start_date=None,  # noqa: ANN001
                                end_date=None):  # noqa: ANN001, ANN201
        self.calls.append((ticker, exchange, start_date, end_date))
        if self.error:
            raise self.error
        return SimpleNamespace(
            currency=None, source_url="https://eodhd.com/api/eod/ALP.US?api_token=SECRET",
            price_points=[SimpleNamespace(date=d.isoformat(), close=c, adjusted_close=a)
                          for d, c, a in self.bars])


@pytest.fixture
def provider(monkeypatch):  # noqa: ANN001, ANN201
    p = Provider()
    p.bars = [(TODAY - timedelta(days=n), 10.0, 10.0) for n in (40, 9, 8, 2)] + [
        (date(2026, 11, 24), 10.0, 10.0)]
    monkeypatch.setattr(prices, "EodhdPriceOnlyProvider", lambda: p)
    monkeypatch.setattr(api, "_today", lambda: TODAY)
    prices.reset_state()
    api._quotes.clear()
    api._writes.clear()
    yield p
    prices.reset_state()


@pytest.fixture
async def client(maker, provider):  # noqa: ANN001, ANN201
    async def _db():  # noqa: ANN202
        async with maker() as s:
            yield s

    app.dependency_overrides[get_db] = _db
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c
    app.dependency_overrides.clear()


@pytest.fixture
async def company(maker):  # noqa: ANN001, ANN201
    cid = uuid.uuid4()
    async with maker() as s:
        s.add(Company(id=cid, ticker="ALP", exchange="NASDAQ", name="Alpha Grid"))
        await s.commit()
    return cid


async def _quote(client, cid, headers=ME):  # noqa: ANN001, ANN202
    r = await client.post(f"{BASE}/quote", json={"company_id": str(cid)}, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


async def _buy(client, cid, headers=ME, expected="2026-11-24"):  # noqa: ANN001, ANN202
    return await client.post(f"{BASE}/trades", headers=headers, json={
        "company_id": str(cid), "expected_price_date": expected, "origin": "report"})


async def _bought(client, cid, headers=ME) -> str:  # noqa: ANN001
    await _quote(client, cid, headers)
    r = await _buy(client, cid, headers)
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def _store(maker, bars, listing=LISTING) -> None:  # noqa: ANN001
    async with maker() as s:
        await prices.store_bars(s, listing, bars, currency="USD", source_url="https://x",
                                retrieved_at=datetime.now(timezone.utc))


# ── identity and ownership ───────────────────────────────────────────────── #


ROUTES = [("GET", "/api/v1/me/profile"), ("GET", "/api/v1/me/companies?q=a"),
          ("GET", f"{BASE}/portfolio"), ("GET", f"{BASE}/performance"),
          ("GET", f"{BASE}/held"), ("GET", f"{BASE}/trades/{uuid.uuid4()}"),
          ("POST", f"{BASE}/quote"), ("POST", f"{BASE}/trades"),
          ("POST", f"{BASE}/trades/{uuid.uuid4()}/sell"),
          ("DELETE", f"{BASE}/trades/{uuid.uuid4()}"),
          ("DELETE", f"{BASE}/trades/{uuid.uuid4()}/sale")]


@pytest.mark.parametrize(("method", "path"), ROUTES)
async def test_every_route_needs_a_user(client, method, path) -> None:  # noqa: ANN001
    body = {"company_id": str(uuid.uuid4()), "expected_price_date": "2026-11-24"}
    kw = {"json": body} if method == "POST" else {}
    for headers in ({}, {"X-IB-Admin-Email": "a@b.c"}, {"X-IB-User-Email": "a@b.c"},
                    {"X-IB-User-Email": "a@b.c", "X-IB-User-Role": "root"}):
        assert (await client.request(method, path, headers=headers, **kw)).status_code == 403


def test_the_route_list_above_is_complete() -> None:
    mounted = {(m.upper(), p) for p, ops in app.openapi()["paths"].items()
               if p.startswith("/api/v1/me") for m in ops}
    assert len(mounted) == len(ROUTES)


async def test_identity_is_read_only_behind_basic_auth() -> None:
    probe = FastAPI()
    install_staging_basic_auth(probe, "u:p")

    @probe.get("/who")
    async def who(request: Request) -> dict:
        return {"email": request.state.user_email, "role": request.state.user_role,
                "admin": request.state.admin_email}

    async with AsyncClient(transport=ASGITransport(app=probe), base_url="http://t") as c:
        assert (await c.get("/who", headers=ME)).status_code == 401
        auth = {"Authorization": "Basic " + base64.b64encode(b"u:p").decode()}
        assert (await c.get("/who", headers={**ME, **auth})).json() == {
            "email": "Owner@Example.com", "role": "member", "admin": None}
        bad = {**auth, "X-IB-User-Email": "a@b.c", "X-IB-User-Role": "owner"}
        assert (await c.get("/who", headers=bad)).json()["email"] is None


async def test_in_staging_the_header_alone_is_not_a_user(client, monkeypatch) -> None:  # noqa: ANN001
    monkeypatch.setattr(settings, "app_env", "staging")
    assert (await client.get(f"{BASE}/portfolio", headers=ME)).status_code == 403


async def test_each_person_sees_only_their_own(client, company, maker) -> None:  # noqa: ANN001
    mine = await _bought(client, company)
    theirs = await _bought(client, company, OTHER)
    for headers, own, foreign in ((ME, mine, theirs), (OTHER, theirs, mine)):
        got = (await client.get(f"{BASE}/portfolio", headers=headers)).json()["trades"]
        assert [t["id"] for t in got] == [own]
        assert (await client.get(f"{BASE}/trades/{foreign}", headers=headers)).status_code == 404
        assert (await client.delete(f"{BASE}/trades/{foreign}",
                                    headers=headers)).status_code == 404
        assert (await client.post(f"{BASE}/trades/{foreign}/sell", headers=headers, json={
            "expected_price_date": "2026-11-24"})).status_code == 404
        assert (await client.get(f"{BASE}/performance?trade_ids={foreign}",
                                 headers=headers)).status_code == 404
    async with maker() as s:
        owners = (await s.execute(select(SimulatedTrade.owner_key))).scalars().all()
    assert all(len(o) == 64 and "@" not in o for o in owners) and len(set(owners)) == 2


async def test_the_flag_off_hides_the_simulation(client, monkeypatch) -> None:  # noqa: ANN001
    monkeypatch.setattr(settings, "v3_simulated_portfolio_enabled", False)
    assert (await client.get(f"{BASE}/portfolio", headers=ME)).status_code == 404
    assert (await client.get("/api/v1/me/profile", headers=ME)).json() == {"role": "member"}


# ── buying, selling, undoing ─────────────────────────────────────────────── #


async def test_buy_at_the_last_close_with_its_source(client, company, maker) -> None:  # noqa: ANN001
    q = await _quote(client, company)
    assert (q["state"], q["close"], q["price_date"], q["currency"]) == (
        "ok", 10.0, "2026-11-24", "USD")
    assert q["open_trade_id"] is None
    r = await _buy(client, company)
    assert r.status_code == 201
    t = r.json()
    assert (t["entry_date"], t["entry_close"], t["ret"], t["open"]) == (
        "2026-11-24", 10.0, 0.0, True)
    async with maker() as s:
        row = (await s.execute(select(SimulatedTrade))).scalar_one()
    assert row.ticker == "ALP" and row.exchange == "US" and row.company_id == company
    assert "SECRET" not in row.entry_source_url and row.entry_retrieved_at
    assert (await client.get(f"{BASE}/held", headers=ME)).json()[0]["trade_id"] == t["id"]


async def test_a_second_purchase_of_an_open_listing_is_refused(client, company, maker) -> None:  # noqa: ANN001
    await _bought(client, company)
    r = await _buy(client, company)
    assert (r.status_code, r.json()["detail"]) == (409, "already_open")
    async with maker() as s:
        assert (await s.execute(select(func.count()).select_from(SimulatedTrade))).scalar() == 1


async def test_the_database_refuses_a_second_open_trade(client, company, maker) -> None:  # noqa: ANN001
    """The partial unique index, which is what a double click meets."""
    from sqlalchemy.exc import IntegrityError

    await _bought(client, company)
    async with maker() as s:
        row = (await s.execute(select(SimulatedTrade))).scalar_one()
        values = {c.key: getattr(row, c.key) for c in SimulatedTrade.__table__.columns}
        s.add(SimulatedTrade(**{**values, "id": uuid.uuid4()}))
        with pytest.raises(IntegrityError):
            await s.commit()


@pytest.mark.skipif(not os.environ.get("V3_TEST_POSTGRES_URL_SIMULATED"),
                    reason="concurrency needs PostgreSQL")
async def test_concurrent_purchases_make_one_trade(client, company, maker) -> None:  # noqa: ANN001
    await _quote(client, company)
    codes = [r.status_code for r in await asyncio.gather(*[_buy(client, company)
                                                           for _ in range(8)])]
    assert sorted(codes) == [201] + [409] * 7


async def test_sell_freezes_the_percentage(client, company, maker) -> None:  # noqa: ANN001
    tid = await _bought(client, company)
    await _store(maker, [(date(2026, 11, 23), 10, 10), (date(2026, 11, 24), 10, 10),
                         (date(2026, 11, 25), 13, 13)])
    stale = await client.post(f"{BASE}/trades/{tid}/sell", headers=ME,
                              json={"expected_price_date": "2026-11-24"})
    assert (stale.status_code, stale.json()["detail"]) == (409, "price_changed")
    r = await client.post(f"{BASE}/trades/{tid}/sell", headers=ME,
                          json={"expected_price_date": "2026-11-25"})
    assert r.status_code == 200 and r.json()["ret"] == pytest.approx(0.3)
    again = await client.post(f"{BASE}/trades/{tid}/sell", headers=ME,
                              json={"expected_price_date": "2026-11-25"})
    assert again.json()["detail"] == "already_sold"
    await _store(maker, [(date(2026, 11, 23), 10, 10), (date(2026, 11, 24), 10, 10),
                         (date(2026, 11, 25), 13, 13), (date(2026, 11, 26), 5, 5)])
    p = (await client.get(f"{BASE}/performance", headers=ME)).json()
    assert p["ret"] == pytest.approx(0.3) and p["sold_count"] == 1 and p["shares"] == []


async def test_undo_works_until_a_newer_close_and_not_after(client, company, maker) -> None:  # noqa: ANN001
    tid = await _bought(client, company)
    assert (await client.delete(f"{BASE}/trades/{tid}", headers=ME)).status_code == 204
    tid = await _bought(client, company)
    sold = await client.post(f"{BASE}/trades/{tid}/sell", headers=ME,
                             json={"expected_price_date": "2026-11-24"})
    assert sold.json()["can_undo_sale"] is True
    assert (await client.delete(f"{BASE}/trades/{tid}/sale", headers=ME)).status_code == 204
    view = (await client.get(f"{BASE}/portfolio", headers=ME)).json()["trades"][0]
    assert view["open"] and view["can_undo_purchase"]
    await _store(maker, [(date(2026, 11, 24), 10, 10), (date(2026, 11, 25), 4, 4)])
    r = await client.delete(f"{BASE}/trades/{tid}", headers=ME)
    assert (r.status_code, r.json()["detail"]) == (409, "too_late")
    view = (await client.get(f"{BASE}/portfolio", headers=ME)).json()["trades"][0]
    assert view["can_undo_purchase"] is False and view["ret"] == pytest.approx(-0.6)


async def test_undoing_a_sale_is_refused_once_bought_again(client, company) -> None:  # noqa: ANN001
    tid = await _bought(client, company)
    await client.post(f"{BASE}/trades/{tid}/sell", headers=ME,
                      json={"expected_price_date": "2026-11-24"})
    assert (await _buy(client, company)).status_code == 201
    r = await client.delete(f"{BASE}/trades/{tid}/sale", headers=ME)
    assert (r.status_code, r.json()["detail"]) == (409, "already_open")
    views = (await client.get(f"{BASE}/portfolio", headers=ME)).json()["trades"]
    assert [v["can_undo_sale"] for v in views if not v["open"]] == [False]


@pytest.mark.parametrize(("setup", "state"), [
    ("no_key", "price_unavailable"), ("unknown", "price_unavailable"),
    ("failure", "price_unavailable"), ("empty", "price_unavailable"),
    ("old", "price_stale")])
async def test_no_usable_price_means_no_trade(client, company, provider, maker, setup, state) -> None:  # noqa: ANN001, E501
    if setup == "no_key":
        provider.status = ProviderStatus.not_configured
    elif setup == "unknown":
        provider.error = EodhdNotFoundError("no")
    elif setup == "failure":
        provider.error = RuntimeError("boom")
    elif setup == "empty":
        provider.bars = []
    else:
        provider.bars = [(TODAY - timedelta(days=8), 10.0, 10.0)]
    assert (await _quote(client, company))["state"] == state
    r = await _buy(client, company)
    assert (r.status_code, r.json()["detail"]) == (409, state)
    async with maker() as s:
        assert (await s.execute(select(func.count()).select_from(SimulatedTrade))).scalar() == 0


async def test_only_companies_on_record_can_be_quoted(client, company, provider) -> None:  # noqa: ANN001
    r = await client.post(f"{BASE}/quote", headers=ME,
                          json={"ticker": "ZZZZ", "exchange": "US"})
    assert (r.status_code, r.json()["detail"]) == (404, "company_not_found")
    assert provider.calls == []
    by_venue = await client.post(f"{BASE}/quote", headers=ME,
                                 json={"ticker": "alp", "exchange": "NYSE"})
    assert by_venue.json()["company_id"] == str(company)  # NYSE and NASDAQ are one venue key
    assert (await client.post(f"{BASE}/quote", headers=ME,
                              json={"ticker": "ALP"})).status_code == 422


async def test_search_is_bounded_and_escapes_wildcards(client, company) -> None:  # noqa: ANN001
    hit = (await client.get("/api/v1/me/companies?q=grid", headers=ME)).json()
    assert hit[0]["ticker"] == "ALP"
    assert (await client.get("/api/v1/me/companies?q=%25", headers=ME)).json() == []


async def test_quotes_are_throttled(client, company) -> None:  # noqa: ANN001
    for _ in range(api.QUOTES_PER_MINUTE):
        await _quote(client, company)
    r = await client.post(f"{BASE}/quote", json={"company_id": str(company)}, headers=ME)
    assert r.status_code == 429


async def test_holding_shows_the_line_the_trades_and_a_readable_report(client, company, maker) -> None:  # noqa: ANN001, E501
    async with maker() as s:
        for slug, st in (("draft-one", "draft"), ("ok-one", "approved_internal")):
            s.add(Report(title=slug, slug=slug, report_type="company_deep_dive",
                         company_id=company, review_status=st,
                         created_at=datetime(2026, 11, 20 if st == "draft" else 10,
                                             tzinfo=timezone.utc)))
        await s.commit()
    tid = await _bought(client, company)
    h = (await client.get(f"{BASE}/trades/{tid}", headers=ME)).json()
    assert h["name"] == "Alpha Grid" and len(h["points"]) == 5 and len(h["trades"]) == 1
    assert h["source"] and h["last_date"] == "2026-11-24" and "SECRET" not in h["source_url"]
    assert h["report"]["title"] == "ok-one"  # a member: approved only, though older
    theirs = await _bought(client, company, OTHER)
    admin = (await client.get(f"{BASE}/trades/{theirs}", headers=OTHER)).json()
    assert admin["report"]["title"] == "draft-one"


# ── prices ───────────────────────────────────────────────────────────────── #


async def test_page_views_never_call_the_provider(client, company, provider) -> None:  # noqa: ANN001
    tid = await _bought(client, company)
    assert len(provider.calls) == 1
    for path in ("portfolio", "performance", "held", f"trades/{tid}"):
        assert (await client.get(f"{BASE}/{path}", headers=ME)).status_code == 200
    await _quote(client, company)  # already holds the expected close
    assert len(provider.calls) == 1


async def test_a_failed_fetch_is_not_retried_at_once(client, company, provider) -> None:  # noqa: ANN001
    provider.error = RuntimeError("down")
    await _quote(client, company)
    await _quote(client, company)
    assert len(provider.calls) == 1


async def test_older_bars_are_rescaled_at_the_overlap(maker) -> None:  # noqa: ANN001
    d = [date(2026, 11, n) for n in (2, 3, 4, 5)]
    await _store(maker, [(d[0], 100, 100), (d[1], 102, 102), (d[2], 104, 104)])
    # A 2:1 split: the provider restates, and no longer carries the first day.
    await _store(maker, [(d[1], 102, 51), (d[2], 104, 52), (d[3], 53, 53)])
    async with maker() as s:
        series = (await prices.series_for(s, [LISTING]))[LISTING]
    assert list(series.adjusted) == pytest.approx([50, 51, 52, 53])


async def test_without_an_overlap_the_old_basis_is_dropped(maker) -> None:  # noqa: ANN001
    await _store(maker, [(date(2025, 1, 2), 100, 100)])
    await _store(maker, [(date(2026, 11, 3), 10, 10)])
    async with maker() as s:
        series = (await prices.series_for(s, [LISTING]))[LISTING]
    assert list(series.days) == [date(2026, 11, 3)]


async def test_a_bar_without_an_adjusted_close_is_left_out_and_bases_never_mix() -> None:
    h = SimpleNamespace(price_points=[
        SimpleNamespace(date="2026-11-02", close=10, adjusted_close=5),
        SimpleNamespace(date="2026-11-03", close=11, adjusted_close=None),
        SimpleNamespace(date="2026-11-04", close=float("nan"), adjusted_close=1),
        SimpleNamespace(date="2026-11-05", close=0, adjusted_close=1),
        SimpleNamespace(date="2027-01-01", close=9, adjusted_close=9),
        SimpleNamespace(date="bad", close=9, adjusted_close=9)])
    assert prices._bars(h, TODAY) == [(date(2026, 11, 2), 10.0, 5.0)]
    raw = SimpleNamespace(price_points=[
        SimpleNamespace(date="2026-11-02", close=10, adjusted_close=None),
        SimpleNamespace(date="2026-11-03", close=11, adjusted_close=0)])
    assert [b[2] for b in prices._bars(raw, TODAY)] == [10.0, 11.0]


async def test_a_fragment_never_replaces_the_history(maker, provider) -> None:  # noqa: ANN001
    await _store(maker, [(date(2026, 11, 2), 10, 10), (date(2026, 11, 10), 11, 11)])
    provider.bars = [(date(2026, 11, 24), 12.0, 12.0)]
    async with maker() as s:
        assert await prices.fetch_and_store(s, LISTING, today=TODAY) == "fragment"
        assert len((await prices.series_for(s, [LISTING]))[LISTING].days) == 2


async def test_users_calls_are_capped_per_day_and_per_person(client, maker, provider, monkeypatch) -> None:  # noqa: ANN001, E501
    monkeypatch.setattr(settings, "v3_simulated_quote_daily_calls", 3)
    ids = [uuid.uuid4() for _ in range(5)]
    async with maker() as s:
        for n, cid in enumerate(ids):
            s.add(Company(id=cid, ticker=f"C{n}", exchange="US", name=f"C{n}"))
        await s.commit()
    states = [(await _quote(client, cid))["state"] for cid in ids]
    assert len(provider.calls) == 3 and states[3:] == ["price_unavailable"] * 2


async def test_a_skipped_quote_cannot_fill_at_an_old_close(client, company, maker, provider) -> None:  # noqa: ANN001, E501
    await _store(maker, [(date(2026, 11, 19), 5, 5)])  # known, six days old, "usable"
    r = await _buy(client, company, expected="2026-11-19")
    assert (r.status_code, r.json()["detail"]) == (409, "price_changed")
    assert len(provider.calls) == 1


async def test_writes_are_limited_also_when_undone(client, company) -> None:  # noqa: ANN001
    codes = []
    for _ in range(api.WRITES_PER_HOUR // 2 + 1):
        await _quote(client, company) if not codes else None
        r = await _buy(client, company)
        codes.append(r.status_code)
        if r.status_code == 201:
            await client.delete(f"{BASE}/trades/{r.json()['id']}", headers=ME)
    assert codes[-1] == 429


async def test_undo_ends_after_a_day_even_without_a_newer_close(client, company, maker) -> None:  # noqa: ANN001, E501
    tid = await _bought(client, company)
    sold = await client.post(f"{BASE}/trades/{tid}/sell", headers=ME,
                             json={"expected_price_date": "2026-11-24"})
    assert sold.json()["can_undo_sale"]
    async with maker() as s:
        row = (await s.execute(select(SimulatedTrade))).scalar_one()
        row.closed_at = datetime.now(timezone.utc) - timedelta(hours=25)
        await s.commit()
    view = (await client.get(f"{BASE}/portfolio", headers=ME)).json()["trades"][0]
    assert view["can_undo_sale"] is False
    r = await client.delete(f"{BASE}/trades/{tid}/sale", headers=ME)
    assert (r.status_code, r.json()["detail"]) == (409, "too_late")


async def test_a_position_is_sellable_by_its_own_id(client, maker, provider) -> None:  # noqa: ANN001
    cid = uuid.uuid4()
    async with maker() as s:
        s.add(Company(id=cid, ticker="VOLV B", exchange="ST", name="Volvo"))
        await s.commit()
    tid = await _bought(client, cid)
    r = await client.post(f"{BASE}/quote", headers=ME, json={"trade_id": tid})
    assert r.json()["open_trade_id"] == tid and r.json()["currency"] == "SEK"
    assert (await client.post(f"{BASE}/quote", headers=OTHER,
                              json={"trade_id": tid})).status_code == 404


async def test_a_failing_listing_does_not_use_the_cap_first_every_day(client, company, maker, provider) -> None:  # noqa: ANN001, E501
    await _bought(client, company)
    async with maker() as s:
        row = (await s.execute(select(SimulatedTrade))).scalar_one()
        values = {c.key: getattr(row, c.key) for c in SimulatedTrade.__table__.columns}
        for t in ("AA", "BB"):
            s.add(SimulatedTrade(**{**values, "id": uuid.uuid4(), "ticker": t}))
        await s.commit()
    provider.error = EodhdNotFoundError("gone")
    async with maker() as s:
        await prices.refresh_due(s, today=TODAY, limit=1)
        assert (await prices.due_listings(s, today=TODAY, limit=1)) == [("BB", "US")]


async def test_a_lagging_answer_never_takes_days_away(maker, provider) -> None:  # noqa: ANN001
    await _store(maker, [(date(2026, 11, 24), 10, 10)])
    provider.bars = [(date(2026, 11, 20), 9.0, 9.0)]
    async with maker() as s:
        assert await prices.fetch_and_store(s, LISTING, today=TODAY) == "older_than_stored"
        price = await prices.last_price(s, LISTING)
    assert price and price.price_date == date(2026, 11, 24)


@pytest.mark.parametrize(("today", "expected"), [
    (date(2026, 11, 25), date(2026, 11, 24)), (date(2026, 11, 23), date(2026, 11, 20)),
    (date(2026, 11, 22), date(2026, 11, 20)), (date(2026, 11, 21), date(2026, 11, 20))])
def test_the_expected_close_is_the_previous_weekday(today, expected) -> None:  # noqa: ANN001
    assert prices.latest_expected_day(today) == expected


async def test_the_daily_task_is_capped_and_covers_open_trades_only(client, company, maker, provider) -> None:  # noqa: ANN001, E501
    tid = await _bought(client, company)
    async with maker() as s:
        row = (await s.execute(select(SimulatedTrade))).scalar_one()
        values = {c.key: getattr(row, c.key) for c in SimulatedTrade.__table__.columns}
        for n in range(5):
            s.add(SimulatedTrade(**{**values, "id": uuid.uuid4(), "ticker": f"T{n}"}))
        s.add(SimulatedTrade(**{
            **values, "id": uuid.uuid4(), "ticker": "SOLD", "exit_date": TODAY,
            "exit_close": 1, "closed_at": datetime.now(timezone.utc)}))
        await s.commit()
    provider.calls.clear()
    async with maker() as s:
        assert await prices.refresh_due(s, today=TODAY, limit=3) == {"ok": 3}
    assert [c[0] for c in provider.calls] == ["T0", "T1", "T2"]
    async with maker() as s:
        await prices.refresh_due(s, today=TODAY, limit=50)
    assert {c[0] for c in provider.calls} == {f"T{n}" for n in range(5)}  # ALP is fresh
    assert tid


async def test_the_window_reaches_back_to_the_first_entry(client, company, maker, provider) -> None:  # noqa: ANN001, E501
    await _bought(client, company)
    async with maker() as s:
        row = (await s.execute(select(SimulatedTrade))).scalar_one()
        row.entry_date = date(2024, 1, 10)
        await s.commit()
    provider.calls.clear()
    async with maker() as s:
        await prices.fetch_and_store(s, LISTING, today=TODAY)
    assert provider.calls[0][2] == (date(2024, 1, 10) - timedelta(days=90)).isoformat()


def test_the_task_is_registered_daily_under_its_flag() -> None:
    t = prices.SIMULATED_PRICE_TASK
    assert t.flag_attr == "v3_simulated_price_refresh_enabled"
    assert t.interval == timedelta(days=1)


# ── isolation and shape ──────────────────────────────────────────────────── #


def test_no_public_table_references_the_private_one() -> None:
    for table in Base.metadata.tables.values():
        for fk in table.foreign_keys:
            assert fk.column.table.name not in {"simulated_trades"}, table.name
    assert not SecurityDailyPrice.__table__.foreign_keys
    assert "owner_key" not in SecurityDailyPrice.__table__.columns


def test_nothing_under_research_reads_simulated_trades() -> None:
    root = pathlib.Path("app")
    allowed = {"app/api/v1/me.py", "app/main.py", "app/models/__init__.py",
               "app/models/simulated_portfolio.py", "app/schemas/simulated.py"}
    users = {str(p) for p in root.rglob("*.py")
             if any(w in p.read_text("utf-8") for w in
                    ("SimulatedTrade", "simulated_trades", "services.simulated",
                     "simulated_portfolio import"))}
    assert {u for u in users if not u.startswith("app/services/simulated/")} <= allowed


def test_there_is_no_quantity_or_order_and_no_advice_word() -> None:
    cols = set(SimulatedTrade.__table__.columns.keys())
    assert not cols & {"quantity", "shares", "amount", "order_id", "broker", "target"}
    for p in app.openapi()["paths"]:
        if p.startswith("/api/v1/me"):
            assert not any(w in p for w in ("order", "broker", "execute"))


def test_migrations_065_and_066() -> None:
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    script = ScriptDirectory.from_config(Config("alembic.ini"))
    assert script.get_heads() == ["066"]
    assert script.get_revision("065").down_revision == "064"
    assert script.get_revision("066").down_revision == "065"


async def test_reports_can_be_filtered_by_review_status(client, company, maker) -> None:  # noqa: ANN001
    async with maker() as s:
        for slug, st in (("d", "draft"), ("a", "approved_internal")):
            s.add(Report(title=slug, slug=slug, report_type="company_deep_dive",
                         company_id=company, review_status=st))
        await s.commit()
    r = (await client.get("/api/v1/reports?review_status=approved_internal")).json()
    assert r["total"] == 1 and r["items"][0]["title"] == "a"
    assert (await client.get("/api/v1/reports")).json()["total"] == 2
    assert (await client.get("/api/v1/reports?review_status=x")).status_code == 422
