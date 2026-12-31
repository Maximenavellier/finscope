from types import SimpleNamespace

import pandas as pd

from app.db.models import Asset
from app.services.market_data import infer_region_and_pea, market_data_service


def test_infer_region_and_pea_excludes_us_otc_adr():
    assert infer_region_and_pea("LVMHF", "France", "PNK", "EQUITY") == ("US", False)
    assert infer_region_and_pea("LVMUY", "France", "OTC", "EQUITY") == ("US", False)
    assert infer_region_and_pea("ASMLF", "Netherlands", "PNK", "EQUITY") == ("US", False)
    assert infer_region_and_pea("MC.PA", "France", "PAR", "EQUITY") == ("EU", True)
    assert infer_region_and_pea("ASML.AS", "Netherlands", "AMS", "EQUITY") == ("EU", True)


def test_screener_excludes_secondary_exchange_noise_and_otc_pea(client, db_session):
    db_session.add_all(
        [
            Asset(
                ticker="PEA.HA",
                name="Pegasystems Hanover",
                asset_type="EQUITY",
                region="EU",
                pea_eligible=True,
                score_global=99.0,
            ),
            Asset(
                ticker="PEACE-R.BK",
                name="Peace Bangkok",
                asset_type="EQUITY",
                region="OTHER",
                pea_eligible=False,
                score_global=98.0,
            ),
            Asset(
                ticker="LVMHF",
                name="LVMH OTC",
                asset_type="EQUITY",
                region="EU",
                pea_eligible=True,
                score_global=95.0,
            ),
        ]
    )
    db_session.commit()

    res = client.get("/api/screener?page_size=20")
    assert res.status_code == 200
    tickers = {item["ticker"] for item in res.json()["items"]}
    assert "PEA.HA" not in tickers
    assert "PEACE-R.BK" not in tickers

    pea_res = client.get("/api/screener?pea_only=true&page_size=50")
    assert pea_res.status_code == 200
    pea_tickers = {item["ticker"] for item in pea_res.json()["items"]}
    assert "LVMHF" not in pea_tickers
    assert "PEA.HA" not in pea_tickers


def test_unknown_ticker_overview_returns_404_and_does_not_persist(client, db_session, monkeypatch):
    class EmptyTicker:
        info = {}
        fast_info = {}

        def history(self, *args, **kwargs):
            return pd.DataFrame()

    monkeypatch.setattr("app.services.market_data.yf.Ticker", lambda sym: EmptyTicker())
    monkeypatch.setattr(market_data_service, "_finnhub_get", lambda *args, **kwargs: None)

    res = client.get("/api/stocks/INVALIDTICKER999/overview")
    assert res.status_code == 404
    assert db_session.get(Asset, "INVALIDTICKER999") is None


def test_opportunity_radar_includes_unified_earnings_and_ex_dividend_events(client, db_session, monkeypatch):
    from datetime import date, timedelta

    from app.db.models import PortfolioPosition

    earn_date = (date.today() + timedelta(days=12)).isoformat()
    div_date = (date.today() + timedelta(days=5)).isoformat()

    db_session.add(
        PortfolioPosition(
            ticker="NVDA",
            envelope="CTO",
            quantity=10.0,
            pru=100.0,
            currency="EUR",
        )
    )
    db_session.commit()

    monkeypatch.setattr(
        "app.services.portfolio_service.market_data_service.get_eurusd_rate",
        lambda db, refresh=False: {"rate": 1.0},
    )
    monkeypatch.setattr(
        "app.services.portfolio_service._enrich_tickers_parallel",
        lambda db, tickers, refresh=False: {
            "NVDA": {
                "quote": {
                    "ticker": "NVDA",
                    "name": "NVIDIA Corp.",
                    "asset_type": "EQUITY",
                    "currency": "EUR",
                    "price": 120.0,
                    "next_earnings_date": earn_date,
                    "days_until_earnings": 12,
                    "ex_dividend_date": div_date,
                    "dividend_yield": 0.02,
                },
                "scores": {"global": {"score": 85.0}},
                "fair_value": {"fair_value": 150.0, "margin_of_safety_pct": 20.0},
                "red_flags": [],
            }
        },
    )

    res = client.get("/api/portfolio/radar")
    assert res.status_code == 200
    data = res.json()
    events = data["upcoming_events"]
    assert len(events) == 2
    assert events[0]["event_type"] == "ex_dividend"
    assert events[0]["event_date"] == div_date
    assert events[0]["days_until"] == 5
    assert events[0]["estimated_annual_net_eur"] is not None
    assert events[1]["event_type"] == "earnings"
    assert events[1]["event_date"] == earn_date


def test_past_ex_dividend_date_projects_forward_to_upcoming_date():
    from datetime import date, timedelta

    from app.services.portfolio_service import _project_upcoming_ex_div_date

    today = date(2026, 11, 29)
    past_us = (today - timedelta(days=45)).isoformat()
    projected_us = _project_upcoming_ex_div_date(past_us, "US", today_dt=today)
    assert projected_us is not None
    assert date.fromisoformat(projected_us) == today - timedelta(days=45) + timedelta(days=91)

    past_eu = (today - timedelta(days=100)).isoformat()
    projected_eu = _project_upcoming_ex_div_date(past_eu, "EU", today_dt=today)
    assert projected_eu is not None
    assert date.fromisoformat(projected_eu) == today - timedelta(days=100) + timedelta(days=365)

    too_old = (today - timedelta(days=500)).isoformat()
    assert _project_upcoming_ex_div_date(too_old, "US", today_dt=today) is None


def test_extract_forward_growth_prefers_avg_ratio_with_abs_denom_and_falls_back():
    from app.services.scoring_engine import _extract_forward_growth

    estimates = {
        "eps": {
            "0y": {"avg": 10.0, "growth": 0.15},
            "+1y": {"avg": 12.0, "growth": 0.19},
        },
        "revenue": {
            "0y": {"avg": None, "growth": 0.05},
            "+1y": {"avg": None, "growth": -0.025},
        },
    }
    assert _extract_forward_growth(estimates, "eps") == 0.2
    assert _extract_forward_growth(estimates, "revenue") == -0.025

    neg_base = {
        "eps": {
            "0y": {"avg": -2.0},
            "+1y": {"avg": -1.0},
        }
    }
    assert _extract_forward_growth(neg_base, "eps") == 0.5


def test_growth_stabilisation_guard_prevents_false_acceleration():
    from app.services.scoring_engine import score_equity

    quote = {"sector": "Consumer Cyclical", "price": 75.0, "pe": 25.0, "forward_pe": 22.0}
    # 3Y revenue CAGR ~ -3.2%, 1Y revenue growth ~ +0.2% (delta > +3%, but 1Y < +5%)
    fundamentals = {
        "annual": [
            {"fiscal_year": 2022, "revenue": 110.0, "eps": 3.5, "free_cash_flow": 4.0},
            {"fiscal_year": 2023, "revenue": 105.0, "eps": 3.0, "free_cash_flow": 3.5},
            {"fiscal_year": 2024, "revenue": 99.8, "eps": 2.5, "free_cash_flow": 3.0},
            {"fiscal_year": 2025, "revenue": 100.0, "eps": 2.51, "free_cash_flow": 3.0},
        ],
        "estimates": {},
        "historical_multiples": [],
    }
    res = score_equity(quote, fundamentals)
    assert res["growth_trend"] == "Stabilisation"


def test_solidity_potential_duo_and_decline_circuit_breaker():
    from app.services.scoring_engine import score_equity

    base_quote = {
        "sector": "Technology",
        "price": 100.0,
        "pe": 20.0,
        "forward_pe": 18.0,
        "gross_margin": 0.70,
        "op_margin": 0.30,
        "net_margin": 0.25,
        "roe": 0.28,
        "current_ratio_info": 2.2,
    }
    base_annual = [
        {"fiscal_year": 2022, "revenue": 100.0, "eps": 3.0, "free_cash_flow": 30.0, "net_debt_ebitda": -0.5, "debt_to_equity": 0.2, "roic": 0.22, "fcf_conversion": 1.0},
        {"fiscal_year": 2023, "revenue": 115.0, "eps": 3.6, "free_cash_flow": 35.0, "net_debt_ebitda": -0.5, "debt_to_equity": 0.2, "roic": 0.22, "fcf_conversion": 1.0},
        {"fiscal_year": 2024, "revenue": 132.0, "eps": 4.3, "free_cash_flow": 41.0, "net_debt_ebitda": -0.5, "debt_to_equity": 0.2, "roic": 0.22, "fcf_conversion": 1.0},
        {"fiscal_year": 2025, "revenue": 152.0, "eps": 5.0, "free_cash_flow": 48.0, "net_debt_ebitda": -0.5, "debt_to_equity": 0.2, "roic": 0.22, "fcf_conversion": 1.0},
    ]

    pos = score_equity(
        base_quote,
        {
            "annual": base_annual,
            "estimates": {
                "eps": {"0y": {"avg": 5.0}, "+1y": {"avg": 5.6}},
                "revenue": {"0y": {"avg": 152.0}, "+1y": {"avg": 170.0}},
            },
            "historical_multiples": [],
        },
    )
    assert pos["decline_penalty_applied"] is False
    expected_solidity = round(pos["quality"]["score"] * 0.60 + pos["health"]["score"] * 0.40, 1)
    expected_potential = round(pos["valuation"]["score"] * 0.50 + pos["growth"]["score"] * 0.50, 1)
    assert pos["solidity"]["score"] == expected_solidity
    assert pos["potential"]["score"] == expected_potential
    assert pos["potential"]["score"] > 45.0

    neg = score_equity(
        base_quote,
        {
            "annual": base_annual,
            "estimates": {
                "eps": {"0y": {"avg": 5.0}, "+1y": {"avg": 4.8}},
                "revenue": {"0y": {"avg": 152.0}, "+1y": {"avg": 150.0}},
            },
            "historical_multiples": [],
        },
    )
    assert neg["decline_penalty_applied"] is True
    assert neg["potential"]["score"] <= 45.0
    assert neg["summary_badge"] == "Retournement à surveiller"
    assert neg["summary_tone"] == "amber"
    assert "Malus prévisions en baisse" in neg["global"]["explanation"]
    assert "Malus prévisions en baisse" in (neg["decline_penalty_reason"] or "")
    unpenalized_global = round(
        neg["valuation"]["score"] * 0.25
        + neg["growth"]["score"] * 0.25
        + neg["quality"]["score"] * 0.30
        + neg["health"]["score"] * 0.20,
        1,
    )
    assert neg["global"]["score"] == round(max(0.0, unpenalized_global - 10.0), 1)


def test_search_prioritizes_primary_us_and_eu_exchanges_over_bdr(client, db_session, monkeypatch):
    monkeypatch.setattr(market_data_service, "_finnhub_get", lambda *args, **kwargs: None)

    class FakeSearch:
        def __init__(self, q, max_results=20):
            self.quotes = [
                {"symbol": "NIKE34.SA", "quoteType": "EQUITY", "shortname": "NIKE BDR", "exchange": "SAO"},
                {"symbol": "NKE.MX", "quoteType": "EQUITY", "shortname": "NIKE Mexico", "exchange": "MEX"},
                {"symbol": "NKE.BA", "quoteType": "EQUITY", "shortname": "NIKE CEDEAR", "exchange": "BUE"},
                {"symbol": "NKE.SN", "quoteType": "EQUITY", "shortname": "NIKE Santiago", "exchange": "SGO"},
                {"symbol": "NKE.DE", "quoteType": "EQUITY", "shortname": "NIKE Xetra", "exchange": "GER"},
                {"symbol": "NKE", "quoteType": "EQUITY", "shortname": "NIKE, Inc.", "exchange": "NYQ"},
            ]

    monkeypatch.setattr("app.services.market_data.yf.Search", FakeSearch)

    res = client.get("/api/search?q=NKE&limit=10")
    assert res.status_code == 200
    tickers = [it["ticker"] for it in res.json()["results"]]
    assert tickers[0] == "NKE"
    assert "NKE.DE" in tickers
    assert tickers.index("NKE") < tickers.index("NKE.DE")
    for bdr in ("NIKE34.SA", "NKE.MX", "NKE.BA", "NKE.SN"):
        assert bdr not in tickers

    # Explicit dot query still allows finding a secondary listing, while keeping primary exchanges above others
    res_dot = client.get("/api/search?q=NKE.&limit=10")
    assert res_dot.status_code == 200
    dot_tickers = [it["ticker"] for it in res_dot.json()["results"]]
    assert dot_tickers.index("NKE") < dot_tickers.index("NKE.DE") < dot_tickers.index("NKE.MX")

    # Searching LVMH filters out US OTC Pink Sheets (LVMHF/LVMUY) in favor of primary Euronext Paris MC.PA
    class FakeLvmhSearch:
        def __init__(self, q, max_results=20):
            self.quotes = [
                {"symbol": "LVMHF", "quoteType": "EQUITY", "shortname": "LVMH OTC", "exchange": "PNK"},
                {"symbol": "LVMUY", "quoteType": "EQUITY", "shortname": "LVMH ADR", "exchange": "PNK"},
                {"symbol": "MC.PA", "quoteType": "EQUITY", "shortname": "LVMH Moet Hennessy", "exchange": "PAR"},
            ]

    monkeypatch.setattr("app.services.market_data.yf.Search", FakeLvmhSearch)
    res_lvmh = client.get("/api/search?q=LVMH&limit=10")
    assert res_lvmh.status_code == 200
    lvmh_tickers = [it["ticker"] for it in res_lvmh.json()["results"]]
    assert lvmh_tickers[0] == "MC.PA"
    assert "LVMHF" not in lvmh_tickers
    assert "LVMUY" not in lvmh_tickers


def test_dividend_yield_fixes_yfinance_100x_bug_and_gbp_pence():
    from app.services.market_data import MarketDataService

    # VRT-like: yfinance sends dividendYield=0.16 (meaning 0.16%), dividendRate=0.29, price=188.39
    dy_vrt = MarketDataService._compute_dividend_yield_fallback(
        raw_yield=0.16,
        trailing_yield=0.00112,
        dividend_rate=0.29,
        price=188.39,
        currency="USD",
    )
    assert dy_vrt is not None
    assert 0.0014 <= dy_vrt <= 0.0017  # ~0.154%, NOT 16%!

    # Fallback when dividendRate is missing and raw_yield=0.16 (percentage points)
    dy_fallback = MarketDataService._compute_dividend_yield_fallback(
        raw_yield=0.16,
        trailing_yield=None,
        dividend_rate=None,
        price=188.39,
        currency="USD",
    )
    assert dy_fallback == 0.0016

    # UK GBp pence stock (ULVR.L: price=4976.5 GBp = 49.765 GBP, dividendRate=1.56 GBP -> ~3.13%)
    dy_uk = MarketDataService._compute_dividend_yield_fallback(
        raw_yield=3.1,
        trailing_yield=0.031,
        dividend_rate=1.56,
        price=4976.5,
        currency="GBp",
    )
    assert dy_uk is not None
    assert 0.030 <= dy_uk <= 0.033


def test_financial_currency_conversion_scales_statements_and_preserves_ratios():
    from app.services.market_data import MarketDataService

    # TSM-like: TWD statements converted to USD (rate ~ 0.0315)
    recs = [
        {
            "period_end": "2025-12-31",
            "fiscal_year": 2025,
            "revenue": 3_800e9,
            "ebitda": 2_700e9,
            "free_cash_flow": 1_000e9,
            "total_debt": 1_060e9,
            "cash": 2_760e9,
            "net_debt": -1_700e9,
            "eps": 327.0,
            "fcf_per_share": 192.0,
            "net_margin": 0.44,
            "net_debt_ebitda": -0.63,
            "shares_outstanding": 5.186e9,
        }
    ]
    converted = MarketDataService._convert_statement_records_currency(recs, agg_rate=0.0315, per_share_rate=0.0315)
    c = converted[0]
    assert abs(c["free_cash_flow"] - 31.5e9) < 1e7
    assert abs(c["ebitda"] - 85.05e9) < 1e7
    assert abs(c["eps"] - 10.3005) < 0.01
    assert c["net_margin"] == 0.44
    assert c["net_debt_ebitda"] == -0.63
    assert c["shares_outstanding"] == 5.186e9


def test_portfolio_performance_invariant_to_benchmark_holidays(client, db_session, monkeypatch):
    from datetime import datetime, timezone

    from app.db.models import PortfolioPosition

    db_session.add(
        PortfolioPosition(
            ticker="PUST.PA",
            envelope="PEA",
            quantity=10.0,
            pru=100.0,
            currency="EUR",
            purchase_date="2026-05-01",
        )
    )
    db_session.commit()

    monkeypatch.setattr(
        "app.services.portfolio_service.utc_now",
        lambda: datetime(2026, 5, 9, 12, 0, tzinfo=timezone.utc),
    )
    monkeypatch.setattr(
        "app.services.portfolio_service.market_data_service.get_eurusd_rate",
        lambda db, refresh=False: {"rate": 1.0},
    )

    # Portfolio ETF trades May 1, 2, 4, 5, 6, 7
    port_pts = [
        {"date": "2026-05-01", "close": 100.0},
        {"date": "2026-05-02", "close": 102.0},
        {"date": "2026-05-04", "close": 105.0},
        {"date": "2026-05-05", "close": 104.0},
        {"date": "2026-05-06", "close": 108.0},
        {"date": "2026-05-07", "close": 112.0},
    ]
    # Benchmark A misses May 4 & May 7 (e.g. US holidays); Benchmark B misses May 1 & May 5 (e.g. EU holidays)
    bench_a_pts = [
        {"date": "2026-05-01", "close": 5000.0},
        {"date": "2026-05-02", "close": 5050.0},
        {"date": "2026-05-05", "close": 5100.0},
        {"date": "2026-05-06", "close": 5150.0},
    ]
    bench_b_pts = [
        {"date": "2026-05-02", "close": 500.0},
        {"date": "2026-05-04", "close": 510.0},
        {"date": "2026-05-06", "close": 520.0},
        {"date": "2026-05-07", "close": 530.0},
    ]

    def _fake_hist(db, sym, period="1Y", currency=None, refresh=False):
        if sym == "PUST.PA":
            return {"points": port_pts, "native_currency": "EUR"}
        if sym == "^GSPC":
            return {"points": bench_a_pts, "native_currency": "USD"}
        if sym == "CW8.PA":
            return {"points": bench_b_pts, "native_currency": "EUR"}
        return None

    monkeypatch.setattr(
        "app.services.portfolio_service.market_data_service.get_price_history",
        _fake_hist,
    )

    r1 = client.get("/api/portfolio/performance?period=1M&benchmark=%5EGSPC&mode=real&refresh=true")
    r2 = client.get("/api/portfolio/performance?period=1M&benchmark=CW8.PA&mode=real&refresh=true")
    assert r1.status_code == 200 and r2.status_code == 200
    d1, d2 = r1.json(), r2.json()
    assert d1["portfolio_perf_pct"] == d2["portfolio_perf_pct"] == 12.0
    assert [p["date"] for p in d1["points"]] == [p["date"] for p in d2["points"]]


def test_multicurrency_portfolio_reinforce_sell_mcap_and_empty_donuts(client, db_session, monkeypatch):
    import pytest

    # Empty portfolio returns all 5 donut keys consistently
    empty = client.get("/api/portfolio").json()
    assert set(empty["donuts"].keys()) == {
        "by_position",
        "by_envelope",
        "by_sector",
        "by_sector_lookthrough",
        "by_geography",
    }

    # Mock DKK stock (Novo Nordisk): 1 DKK = 0.134 EUR (1 EUR = 7.462686 DKK)
    dkk_to_eur = 0.134
    eur_to_dkk = 1.0 / dkk_to_eur

    def fake_fx_rate(db, from_cur, to_cur="EUR", refresh=False):
        if from_cur == "DKK" and to_cur == "EUR":
            return {"pair": "DKKEUR", "rate": dkk_to_eur, "fallback": False}
        if from_cur == "EUR" and to_cur == "DKK":
            return {"pair": "EURDKK", "rate": eur_to_dkk, "fallback": False}
        return {"pair": f"{from_cur}{to_cur}", "rate": 1.0, "fallback": False}

    monkeypatch.setattr(market_data_service, "get_fx_rate", fake_fx_rate)
    monkeypatch.setattr(
        market_data_service,
        "get_eurusd_rate",
        lambda db, refresh=False: {"rate": 1.10},
    )

    dts = pd.date_range("2026-05-01", periods=5, freq="B")
    hist_df = pd.DataFrame(
        {
            "Open": [500.0] * 5,
            "High": [500.0] * 5,
            "Low": [500.0] * 5,
            "Close": [500.0] * 5,
            "Volume": [100_000] * 5,
            "Stock Splits": [0.0] * 5,
        },
        index=dts,
    )
    novo_tk = SimpleNamespace(
        info={
            "longName": "Novo Nordisk A/S",
            "quoteType": "EQUITY",
            "currency": "DKK",
            "country": "Denmark",
            "sector": "Healthcare",
            "currentPrice": 500.0,
            "previousClose": 495.0,
            "marketCap": 2_000_000_000_000.0,  # 2,000B DKK => 268B EUR
        },
        fast_info=SimpleNamespace(
            last_price=500.0,
            previous_close=495.0,
            market_cap=2_000_000_000_000.0,
            currency="DKK",
        ),
        history=lambda **kw: hist_df,
        financials=pd.DataFrame(),
        balance_sheet=pd.DataFrame(),
        cashflow=pd.DataFrame(),
        quarterly_financials=pd.DataFrame(),
        quarterly_balance_sheet=pd.DataFrame(),
        quarterly_cashflow=pd.DataFrame(),
        dividends=pd.Series(dtype=float),
        earnings_history=None,
        recommendations_summary=None,
    )
    monkeypatch.setattr("app.services.market_data.yf.Ticker", lambda sym: novo_tk)

    # Buy 10 shares @ 400 DKK (cost = 4000 DKK = 536 EUR)
    created = client.post(
        "/api/portfolio/positions",
        json={
            "ticker": "NOVO-B.CO",
            "envelope": "PEA",
            "quantity": 10.0,
            "pru": 400.0,
            "currency": "DKK",
            "purchase_date": "2026-05-01",
        },
    )
    assert created.status_code == 201
    pos_id = created.json()["id"]
    assert created.json()["cost_basis_eur"] == pytest.approx(10.0 * 400.0 * dkk_to_eur, abs=0.05)

    # Dashboard avg_market_cap_eur must convert DKK market cap to EUR (268B EUR, not 2000B!)
    dash = client.get("/api/portfolio").json()
    assert dash["stats"]["avg_market_cap_eur"] == pytest.approx(2_000_000_000_000.0 * dkk_to_eur, rel=1e-3)

    # Reinforce in EUR (+134 EUR = +1000 DKK @ 500 DKK/share = +2 shares => 12 shares, PRU = 5000/12 = 416.6667 DKK)
    reinf = client.post(
        f"/api/portfolio/positions/{pos_id}/reinforce",
        json={
            "quantity": 2.0,
            "price": 500.0 * dkk_to_eur,  # 67.0 EUR/share
            "currency": "EUR",
            "purchase_date": "2026-05-04",
        },
    )
    assert reinf.status_code == 200
    assert reinf.json()["quantity"] == pytest.approx(12.0)
    assert reinf.json()["pru"] == pytest.approx(5000.0 / 12.0, abs=0.01)
    assert reinf.json()["cost_basis_eur"] == pytest.approx(5000.0 * dkk_to_eur, abs=0.05)

    # Sell 6 shares (50%) at 500 DKK => proceeds = 3000 * 0.134 = 402 EUR, cost sold = 2500 * 0.134 = 335 EUR, PnL = +67 EUR
    sold = client.post(
        f"/api/portfolio/positions/{pos_id}/sell",
        json={
            "mode": "partial",
            "sell_quantity": 6.0,
            "sell_price": 500.0,
            "sell_currency": "DKK",
            "sale_date": "2026-05-05",
        },
    )
    assert sold.status_code == 200
    sale_obj = sold.json()["sale"]
    assert sale_obj["proceeds_eur"] == pytest.approx(3000.0 * dkk_to_eur, abs=0.05)
    assert sale_obj["cost_basis_eur"] == pytest.approx(2500.0 * dkk_to_eur, abs=0.05)
    assert sale_obj["realized_pnl_eur"] == pytest.approx(500.0 * dkk_to_eur, abs=0.05)


def test_cache_service_purge_expired_removes_only_rows_beyond_grace(db_session):
    from datetime import timedelta
    from app.db.models import MarketCache
    from app.services.cache_service import CacheService
    from app.utils.math_utils import utc_now

    svc = CacheService()
    now = utc_now()
    db_session.add_all(
        [
            MarketCache(
                cache_key="prices:FRESH:MAX",
                category="prices",
                payload={"ok": 1},
                updated_at=now,
                expires_at=now + timedelta(hours=12),
            ),
            MarketCache(
                cache_key="prices:STALE_RECENT:MAX",
                category="prices",
                payload={"ok": 2},
                updated_at=now - timedelta(days=4),
                expires_at=now - timedelta(days=3),
            ),
            MarketCache(
                cache_key="prices:ANCIENT:MAX",
                category="prices",
                payload={"ok": 3},
                updated_at=now - timedelta(days=30),
                expires_at=now - timedelta(days=20),
            ),
        ]
    )
    db_session.commit()

    deleted = svc.purge_expired(db_session, grace_seconds=14 * 86400)
    assert deleted == 1
    assert db_session.get(MarketCache, "prices:FRESH:MAX") is not None
    assert db_session.get(MarketCache, "prices:STALE_RECENT:MAX") is not None
    assert db_session.get(MarketCache, "prices:ANCIENT:MAX") is None







