import json
from datetime import datetime, timedelta

import numpy as np

from app.services.market_data import MarketDataService
from app.services.scoring_engine import extract_equity_metrics, score_equity, score_etf


def _make_price_series(start_price: float, end_price: float, years: int = 5):
    days = years * 252
    start_dt = datetime(2021, 11, 20)
    closes = np.linspace(start_price, end_price, days)
    points = [
        {"date": (start_dt + timedelta(days=int(i * 365.25 / 252))).strftime("%Y-%m-%d"), "close": float(c)}
        for i, c in enumerate(closes)
    ]
    return {
        "points": points,
        "annualized_volatility_pct": 14.5,
        "max_drawdown_pct": -18.0,
    }


def test_score_equity_undervalued_leader_with_3y_history():
    quote = {
        "ticker": "LEAD",
        "sector": "Technology",
        "industry": "Software - Infrastructure",
        "price": 100.0,
        "market_cap": 100e9,
        "enterprise_value": 95e9,
        "pe": 16.0,
        "forward_pe": 14.0,
        "peg": 0.9,
    }
    fundamentals = {
        "available": True,
        "historical_years_count": 3,
        "historical_multiples": [
            {"period_end": "2023-12-31", "pe": 25.0, "p_fcf": 28.0, "ev_ebitda": 20.0},
            {"period_end": "2024-12-31", "pe": 24.0, "p_fcf": 26.0, "ev_ebitda": 19.0},
            {"period_end": "2025-12-31", "pe": 22.0, "p_fcf": 24.0, "ev_ebitda": 18.0},
        ],
        "annual": [
            {
                "period_end": "2023-12-31",
                "fiscal_year": 2023,
                "revenue": 10e9,
                "eps": 3.5,
                "free_cash_flow": 3.2e9,
                "ebitda": 4.2e9,
            },
            {
                "period_end": "2024-12-31",
                "fiscal_year": 2024,
                "revenue": 12e9,
                "eps": 4.5,
                "free_cash_flow": 4.2e9,
                "ebitda": 5.3e9,
            },
            {
                "period_end": "2025-12-31",
                "fiscal_year": 2025,
                "revenue": 15.5e9,
                "eps": 6.25,
                "free_cash_flow": 6.25e9,
                "ebitda": 7.0e9,
                "gross_margin": 0.76,
                "op_margin": 0.38,
                "net_margin": 0.30,
                "roe": 0.32,
                "roic": 0.28,
                "fcf_conversion": 1.05,
                "net_debt_ebitda": -0.7,
                "debt_to_equity": 0.2,
                "current_ratio": 2.4,
            },
        ],
    }

    res = score_equity(quote, fundamentals, sector_averages={"pe": 26.0, "forward_pe": 22.0, "p_fcf": 28.0})
    assert res["global"]["score"] >= 75.0
    assert res["valuation"]["score"] >= 70.0
    assert res["quality"]["score"] >= 80.0
    assert res["health"]["score"] >= 90.0
    assert "moyenne 3A" in res["valuation_verdict"]
    assert res["summary_badge"] == "Leader sous-évalué"
    assert res["growth_trend"] == "Accélération"
    json.dumps(res, allow_nan=False)


def test_score_equity_expensive_quality_and_risky_growth():
    # Quality >= 70 & Valuation < 45 -> Qualité chère
    expensive_q = {
        "ticker": "LUX",
        "sector": "Consumer Cyclical",
        "industry": "Luxury Goods",
        "price": 100.0,
        "market_cap": 100e9,
        "pe": 45.0,
        "forward_pe": 38.0,
        "peg": 3.8,
    }
    expensive_f = {
        "available": True,
        "historical_years_count": 3,
        "historical_multiples": [
            {"period_end": "2023-12-31", "pe": 24.0, "p_fcf": 25.0},
            {"period_end": "2024-12-31", "pe": 25.0, "p_fcf": 26.0},
            {"period_end": "2025-12-31", "pe": 26.0, "p_fcf": 27.0},
        ],
        "annual": [
            {"period_end": "2023-12-31", "fiscal_year": 2023, "revenue": 10e9, "eps": 2.0, "free_cash_flow": 2.0e9},
            {"period_end": "2024-12-31", "fiscal_year": 2024, "revenue": 11e9, "eps": 2.1, "free_cash_flow": 2.1e9},
            {
                "period_end": "2025-12-31",
                "fiscal_year": 2025,
                "revenue": 12e9,
                "eps": 2.22,
                "free_cash_flow": 2.2e9,
                "gross_margin": 0.72,
                "op_margin": 0.30,
                "net_margin": 0.22,
                "roe": 0.26,
                "roic": 0.22,
                "fcf_conversion": 0.95,
                "net_debt_ebitda": 0.5,
                "debt_to_equity": 0.3,
                "current_ratio": 1.8,
            },
        ],
    }
    res_exp = score_equity(expensive_q, expensive_f, sector_averages={"pe": 22.0, "forward_pe": 20.0})
    assert res_exp["quality"]["score"] >= 70.0
    assert res_exp["valuation"]["score"] < 45.0
    assert res_exp["summary_badge"] == "Qualité chère"

    # Growth >= 70 & Health < 50 -> Croissance à risque
    risky_q = {
        "ticker": "LEVG",
        "sector": "Technology",
        "industry": "Software - Application",
        "price": 50.0,
        "market_cap": 10e9,
        "pe": 22.0,
        "peg": 1.2,
    }
    risky_f = {
        "available": True,
        "historical_years_count": 3,
        "historical_multiples": [
            {"period_end": "2023-12-31", "pe": 22.0},
            {"period_end": "2024-12-31", "pe": 22.0},
            {"period_end": "2025-12-31", "pe": 22.0},
        ],
        "annual": [
            {"period_end": "2023-12-31", "fiscal_year": 2023, "revenue": 1e9, "eps": 1.0, "free_cash_flow": 0.4e9},
            {"period_end": "2024-12-31", "fiscal_year": 2024, "revenue": 1.4e9, "eps": 1.5, "free_cash_flow": 0.6e9},
            {
                "period_end": "2025-12-31",
                "fiscal_year": 2025,
                "revenue": 2.0e9,
                "eps": 2.27,
                "free_cash_flow": 0.9e9,
                "gross_margin": 0.50,
                "op_margin": 0.12,
                "net_margin": 0.08,
                "roe": 0.10,
                "net_debt_ebitda": 4.8,
                "debt_to_equity": 3.2,
                "current_ratio": 0.7,
            },
        ],
    }
    res_risk = score_equity(risky_q, risky_f)
    assert res_risk["growth"]["score"] >= 70.0
    assert res_risk["health"]["score"] < 50.0
    assert res_risk["summary_badge"] == "Croissance à risque"


def test_score_equity_financial_sector_and_missing_metrics():
    bank_q = {
        "ticker": "BNP.PA",
        "sector": "Financial Services",
        "industry": "Banks - Regional",
        "price": 65.0,
        "market_cap": 75e9,
        "pe": 7.5,
        "net_margin": 0.24,
        "roe": 0.11,
        "debt_to_equity_info": 180.0,  # 1.8x in Yahoo percent units
    }
    bank_f = {"available": True, "annual": [], "historical_multiples": [], "historical_years_count": 0}
    res = score_equity(bank_q, bank_f)
    assert res["health"]["score"] is not None
    assert "secteur financier" in res["health"]["explanation"]
    assert res["quality"]["score"] is not None
    assert res["global"]["score"] is not None
    json.dumps(res, allow_nan=False)


def test_score_etf():
    etf_q = {
        "ticker": "CW8.PA",
        "asset_type": "ETF",
        "expense_ratio": 0.0038,
        "total_assets": 4.5e9,
    }
    hist = _make_price_series(350.0, 580.0, years=5)
    res = score_etf(etf_q, hist)
    assert res["mode"] == "ETF"
    assert res["global"]["score"] >= 60.0
    assert res["valuation"]["label"] == "Frais (TER)"
    assert res["etf_metrics"]["ter_pct"] == 0.38
    assert res["etf_metrics"]["cagr_5y_pct"] is not None
    assert res["cycle_peak_warning"] is False
    json.dumps(res, allow_nan=False)


def test_sector_relative_scoring_industrial_vs_tech():
    """An industrial company with 12% net margin (vs 8% sector median) must earn an excellent quality score."""
    base_metrics = {
        "gross_margin": 0.42,
        "op_margin": 0.17,
        "net_margin": 0.12,
        "roe": 0.21,
        "roic": 0.16,
        "fcf_conversion": 0.95,
        "net_debt_ebitda": 0.8,
        "debt_to_equity": 0.4,
        "current_ratio": 1.8,
    }
    funds = {
        "available": True,
        "annual": [
            {"period_end": "2023-12-31", "fiscal_year": 2023, "revenue": 10.0e9, "eps": 4.0, "free_cash_flow": 1.0e9, "net_margin": 0.11},
            {"period_end": "2024-12-31", "fiscal_year": 2024, "revenue": 11.0e9, "eps": 4.5, "free_cash_flow": 1.1e9, "net_margin": 0.115},
            {"period_end": "2025-12-31", "fiscal_year": 2025, "revenue": 12.1e9, "eps": 5.0, "free_cash_flow": 1.2e9, **base_metrics},
        ],
    }

    ind_quote = {"ticker": "INDX", "sector": "Industrials", "price": 100.0, "market_cap": 20e9, "pe": 20.0, "forward_pe": 17.0}
    tech_quote = {"ticker": "TECHX", "sector": "Technology", "price": 100.0, "market_cap": 20e9, "pe": 20.0, "forward_pe": 17.0}

    ind_res = score_equity(ind_quote, funds)
    tech_res = score_equity(tech_quote, funds)

    # Industrial 12% net margin vs 8% median -> excellent quality score (>= 80)
    assert ind_res["quality"]["score"] >= 80.0
    # Same absolute margins in Tech (where median net margin is 18%) must score much lower
    assert ind_res["quality"]["score"] > tech_res["quality"]["score"] + 20.0
    # Same 10% revenue growth in Industrials (vs 6% median) beats Tech (vs 12% median)
    assert ind_res["growth"]["score"] > tech_res["growth"]["score"] + 10.0


def test_forward_metrics_and_peg_priority():
    """Forward P/E, Forward EPS Growth, and PEG <= 1.2 should drive Valuation and Growth over TTM P/E."""
    common_annual = [
        {"period_end": "2024-12-31", "fiscal_year": 2024, "revenue": 10e9, "eps": 3.0, "free_cash_flow": 1.5e9, "net_margin": 0.15},
        {"period_end": "2025-12-31", "fiscal_year": 2025, "revenue": 11e9, "eps": 3.3, "free_cash_flow": 1.65e9, "net_margin": 0.15, "gross_margin": 0.55, "op_margin": 0.20, "roe": 0.20},
    ]

    # Same TTM P/E (30x), but strong forward growth & attractive PEG <= 1.2
    garp_quote = {"ticker": "GARP", "sector": "Technology", "price": 99.0, "pe": 30.0, "forward_pe": 18.0}
    garp_funds = {
        "available": True,
        "annual": common_annual,
        "estimates": {"eps": {"0y": {"growth": 0.22}, "+1y": {"growth": 0.26}}},
    }

    # Same TTM P/E (30x), but weak forward growth & high PEG
    slow_quote = {"ticker": "SLOW", "sector": "Technology", "price": 99.0, "pe": 30.0, "forward_pe": 32.0}
    slow_funds = {
        "available": True,
        "annual": common_annual,
        "estimates": {"eps": {"0y": {"growth": 0.03}, "+1y": {"growth": 0.04}}},
    }

    garp_res = score_equity(garp_quote, garp_funds)
    slow_res = score_equity(slow_quote, slow_funds)

    assert garp_res["metrics"]["forward_eps_growth"] == 0.26
    assert garp_res["metrics"]["peg"] <= 1.2
    assert garp_res["valuation"]["score"] >= 75.0
    assert garp_res["valuation"]["score"] > slow_res["valuation"]["score"] + 35.0
    assert garp_res["growth"]["score"] > slow_res["growth"]["score"] + 15.0


def test_cycle_peak_warning_badge_non_destructive():
    """Detect >2x 5Y median AND >= +10 pts above 5Y median without false positives."""
    # Case 1: Genuine extreme spike (median = 0.10, current = 0.24 -> > 2x AND +14 pts >= +10 pts)
    spike_quote = {"ticker": "CYC1", "sector": "Technology", "price": 100.0, "pe": 12.0, "forward_pe": 11.0, "net_margin": 0.24}
    spike_funds = {
        "available": True,
        "ttm": {"net_margin": 0.24},
        "annual": [
            {"period_end": "2021-12-31", "fiscal_year": 2021, "net_margin": 0.09, "net_income": 0.9e9, "revenue": 10e9},
            {"period_end": "2022-12-31", "fiscal_year": 2022, "net_margin": 0.10, "net_income": 1.0e9, "revenue": 10e9},
            {"period_end": "2023-12-31", "fiscal_year": 2023, "net_margin": 0.08, "net_income": 0.8e9, "revenue": 10e9},
            {"period_end": "2024-12-31", "fiscal_year": 2024, "net_margin": 0.11, "net_income": 1.1e9, "revenue": 10e9},
            {"period_end": "2025-12-31", "fiscal_year": 2025, "net_margin": 0.12, "net_income": 1.2e9, "revenue": 10e9, "roe": 0.22},
        ],
    }
    spike_res = score_equity(spike_quote, spike_funds)
    assert spike_res["cycle_peak_warning"] is True
    assert spike_res["cycle_peak_reason"] is not None
    assert "2x" in spike_res["cycle_peak_reason"]
    assert spike_res["global"]["score"] is not None

    # Case 2: Normal margin expansion (10% -> 16%) -> NOT > 2x and only +6 pts -> NO warning
    improve_quote = {"ticker": "IMPR", "sector": "Industrials", "price": 100.0, "pe": 18.0, "forward_pe": 16.0, "net_margin": 0.16}
    improve_funds = {
        "available": True,
        "ttm": {"net_margin": 0.16},
        "annual": [
            {"period_end": "2021-12-31", "fiscal_year": 2021, "net_margin": 0.09},
            {"period_end": "2022-12-31", "fiscal_year": 2022, "net_margin": 0.10},
            {"period_end": "2023-12-31", "fiscal_year": 2023, "net_margin": 0.10},
            {"period_end": "2024-12-31", "fiscal_year": 2024, "net_margin": 0.12},
            {"period_end": "2025-12-31", "fiscal_year": 2025, "net_margin": 0.16},
        ],
    }
    assert score_equity(improve_quote, improve_funds)["cycle_peak_warning"] is False

    # Case 3: > 2x median (4% -> 10%) but only +6 pts (< +10 pts) -> NO warning
    low_base_quote = {"ticker": "LOWB", "sector": "Consumer Cyclical", "price": 100.0, "pe": 16.0, "net_margin": 0.10}
    low_base_funds = {
        "available": True,
        "ttm": {"net_margin": 0.10},
        "annual": [
            {"period_end": "2021-12-31", "fiscal_year": 2021, "net_margin": 0.03},
            {"period_end": "2022-12-31", "fiscal_year": 2022, "net_margin": 0.04},
            {"period_end": "2023-12-31", "fiscal_year": 2023, "net_margin": 0.04},
            {"period_end": "2024-12-31", "fiscal_year": 2024, "net_margin": 0.05},
            {"period_end": "2025-12-31", "fiscal_year": 2025, "net_margin": 0.10},
        ],
    }
    assert score_equity(low_base_quote, low_base_funds)["cycle_peak_warning"] is False

    # Case 4: One-off bad/loss year (Covid-style) -> 5Y median stays 0.14 -> NO false positive
    covid_quote = {"ticker": "COVID", "sector": "Industrials", "price": 100.0, "pe": 18.0, "forward_pe": 16.0, "net_margin": 0.16}
    covid_funds = {
        "available": True,
        "ttm": {"net_margin": 0.16},
        "annual": [
            {"period_end": "2020-12-31", "fiscal_year": 2020, "net_margin": -0.12, "net_income": -1.2e9, "revenue": 10e9},
            {"period_end": "2021-12-31", "fiscal_year": 2021, "net_margin": 0.13, "net_income": 1.3e9, "revenue": 10e9},
            {"period_end": "2022-12-31", "fiscal_year": 2022, "net_margin": 0.14, "net_income": 1.4e9, "revenue": 10e9},
            {"period_end": "2023-12-31", "fiscal_year": 2023, "net_margin": 0.15, "net_income": 1.5e9, "revenue": 10e9},
            {"period_end": "2024-12-31", "fiscal_year": 2024, "net_margin": 0.16, "net_income": 1.6e9, "revenue": 10e9, "roe": 0.18},
        ],
    }
    covid_res = score_equity(covid_quote, covid_funds)
    assert covid_res["cycle_peak_warning"] is False
    assert covid_res["cycle_peak_reason"] is None


def test_european_stock_fallbacks_ev_ebitda_dividend_forward_pe_and_growth():
    """Verify fallback calculations for EV/EBITDA, dividend yield, forward P/E, and forward EPS growth."""
    # 1. EV/EBITDA fallback: (marketCap + totalDebt - totalCash) / ebitda
    ev, ev_ebitda = MarketDataService._compute_ev_to_ebitda_fallback(
        raw_ev_to_ebitda=None,
        enterprise_value=None,
        market_cap=120e9,
        total_debt=15e9,
        total_cash=5e9,
        ebitda=10e9,
    )
    assert ev == 130e9
    assert ev_ebitda == 13.0

    # 2. Dividend yield fallback: dividendRate / price priority -> trailingAnnualDividendYield fallback
    dy_trailing = MarketDataService._compute_dividend_yield_fallback(
        raw_yield=None,
        trailing_yield=0.0215,
        dividend_rate=None,
        price=200.0,
    )
    assert dy_trailing == 0.0215
    dy_computed = MarketDataService._compute_dividend_yield_fallback(
        raw_yield=1.75,
        trailing_yield=0.0215,
        dividend_rate=3.5,
        price=200.0,
    )
    assert dy_computed == 0.0175

    # 3. Forward P/E via forward_eps & EV/EBITDA via fundamentals when quote lacks them
    eu_quote = {
        "ticker": "SU.PA",
        "sector": "Industrials",
        "price": 220.0,
        "market_cap": 125e9,
        "pe": 25.0,
        "forward_pe": None,
        "forward_eps": 11.0,
        "ev_to_ebitda": None,
        "enterprise_value": None,
    }
    eu_funds = {
        "available": True,
        "annual": [
            {
                "period_end": "2024-12-31",
                "fiscal_year": 2024,
                "revenue": 36e9,
                "eps": 8.0,
                "ebitda": 7.5e9,
                "total_debt": 14e9,
                "cash": 4e9,
                "net_margin": 0.11,
            },
            {
                "period_end": "2025-12-31",
                "fiscal_year": 2025,
                "revenue": 39e9,
                "eps": 8.8,
                "ebitda": 9.0e9,
                "total_debt": 15e9,
                "cash": 5e9,
                "gross_margin": 0.42,
                "op_margin": 0.18,
                "net_margin": 0.12,
                "roe": 0.19,
            },
        ],
    }
    m = extract_equity_metrics(eu_quote, eu_funds)
    assert m["forward_pe"] == 20.0  # 220 / 11
    assert m["ev_ebitda"] == 15.0  # (125 + 15 - 5) / 9
    # No earnings_estimate -> forward_eps_growth must remain None (never hybrid forwardEps vs GAAP trailingEps)
    assert m["forward_eps_growth"] is None

    # 4. BSX-like case: Non-GAAP +1y vs 0y estimate (-1.3%) must NOT be polluted by PE/forwardPE or trailingEps
    bsx_quote = {
        "ticker": "BSX",
        "sector": "Healthcare",
        "price": 100.0,
        "pe": 45.0,
        "forward_pe": 32.0,
        "forward_eps": 3.12,
    }
    bsx_funds = {
        "available": True,
        "annual": [{"period_end": "2025-12-31", "fiscal_year": 2025, "eps": 2.22}],
        "estimates": {"eps": {"0y": {"avg": 3.04, "growth": 0.18}, "+1y": {"avg": 3.00, "growth": -0.013}}},
    }
    m_bsx = extract_equity_metrics(bsx_quote, bsx_funds)
    assert m_bsx["forward_eps_growth"] == -0.0132

    # +1y avg vs 0y avg fallback when growth column is missing
    avg_only_funds = {
        "available": True,
        "annual": [{"period_end": "2025-12-31", "fiscal_year": 2025, "eps": 2.0}],
        "estimates": {"eps": {"0y": {"avg": 3.00}, "+1y": {"avg": 3.30}}},
    }
    assert extract_equity_metrics(bsx_quote, avg_only_funds)["forward_eps_growth"] == 0.1

    # Explicit Schneider-like case: PE 30.0x + forward EPS growth +25.1% -> Forward P/E ~23.98x
    su_quote = {"ticker": "SU.PA", "sector": "Industrials", "price": 240.0, "pe": 30.0, "forward_pe": None}
    su_funds = {"available": True, "annual": [], "estimates": {"eps": {"+1y": {"growth": 0.251}}}}
    m_su = extract_equity_metrics(su_quote, su_funds)
    assert m_su["forward_pe"] == 23.98

    # 5. Proportional weight redistribution: missing forward_pe, peg, roic, fcf_conversion must not penalize
    sparse_eu_quote = {
        "ticker": "SPARSE.PA",
        "sector": "Industrials",
        "price": 100.0,
        "market_cap": 10e9,
        "pe": 14.0,  # cheap vs Industrials median (20.0)
        "forward_pe": None,
        "peg": None,
        "net_margin": 0.12,  # strong vs Industrials median (8%)
        "roe": 0.21,  # strong vs Industrials median (15%)
        "revenue_growth_info": 0.11,  # strong vs Industrials median (6%)
    }
    sparse_res = score_equity(sparse_eu_quote, {"available": True, "annual": []})
    assert sparse_res["valuation"]["score"] >= 75.0
    assert sparse_res["quality"]["score"] >= 80.0
    assert sparse_res["growth"]["score"] >= 70.0
    assert sparse_res["global"]["score"] >= 75.0
