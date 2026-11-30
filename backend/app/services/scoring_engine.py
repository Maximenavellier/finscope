from bisect import bisect_right
from datetime import datetime, timedelta
from statistics import median
from typing import Any, Optional

import numpy as np
from sqlalchemy.orm import Session

from app.db.models import Asset, ScoreSnapshot
from app.services.cache_service import _is_sqlite_session, _sqlite_write_lock
from app.utils.math_utils import compute_cagr, compute_percent_change, safe_float, sanitize_for_json, utc_now


def _first_not_none(*values: Any) -> Optional[float]:
    for val in values:
        f = safe_float(val)
        if f is not None:
            return f
    return None


def piecewise_score(value: Optional[float], breakpoints: list[tuple[float, float]]) -> Optional[float]:
    """Linearly interpolate a metric value onto [0, 100] using sorted (x, score) breakpoints."""
    v = safe_float(value)
    if v is None or not breakpoints:
        return None
    pts = sorted(breakpoints, key=lambda pair: pair[0])
    if v <= pts[0][0]:
        return float(max(0.0, min(100.0, pts[0][1])))
    if v >= pts[-1][0]:
        return float(max(0.0, min(100.0, pts[-1][1])))

    for (x0, y0), (x1, y1) in zip(pts[:-1], pts[1:]):
        if x0 <= v <= x1:
            if x1 == x0:
                return float(max(0.0, min(100.0, y0)))
            ratio = (v - x0) / (x1 - x0)
            score = y0 + ratio * (y1 - y0)
            return float(max(0.0, min(100.0, score)))
    return None


def weighted_average(pairs: list[tuple[Optional[float], float]]) -> Optional[float]:
    """Compute weighted average over available (non-None) scores, renormalizing weights."""
    valid = [(float(score), float(weight)) for score, weight in pairs if score is not None and weight > 0]
    if not valid:
        return None
    total_weight = sum(w for _, w in valid)
    if total_weight <= 0:
        return None
    result = sum(s * w for s, w in valid) / total_weight
    return round(max(0.0, min(100.0, result)), 1)


def score_tone(score: Optional[float]) -> str:
    if score is None:
        return "amber"
    if score >= 70.0:
        return "emerald"
    if score >= 45.0:
        return "amber"
    return "coral"


def is_financial_sector(sector: Optional[str], industry: Optional[str]) -> bool:
    sec = (sector or "").strip().lower()
    ind = (industry or "").strip().lower()
    if sec in {"financial services", "financials"} and any(
        k in ind for k in ("bank", "insurance", "diversified financials", "capital markets", "mortgage")
    ):
        return True
    return False


# Sector median benchmarks (fallback when DB/API does not have enough peers for a sector)
SECTOR_BENCHMARKS: dict[str, dict[str, float]] = {
    "Technology": {
        "gross_margin": 0.62,
        "op_margin": 0.22,
        "net_margin": 0.18,
        "roe": 0.22,
        "roic": 0.16,
        "fcf_conversion": 0.90,
        "rev_growth": 0.12,
        "eps_growth": 0.14,
        "fcf_growth": 0.13,
        "pe": 28.0,
        "forward_pe": 24.0,
        "p_fcf": 28.0,
        "ev_ebitda": 20.0,
    },
    "Industrials": {
        "gross_margin": 0.32,
        "op_margin": 0.12,
        "net_margin": 0.08,
        "roe": 0.15,
        "roic": 0.11,
        "fcf_conversion": 0.80,
        "rev_growth": 0.06,
        "eps_growth": 0.08,
        "fcf_growth": 0.07,
        "pe": 20.0,
        "forward_pe": 18.0,
        "p_fcf": 22.0,
        "ev_ebitda": 13.0,
    },
    "Healthcare": {
        "gross_margin": 0.58,
        "op_margin": 0.15,
        "net_margin": 0.11,
        "roe": 0.15,
        "roic": 0.11,
        "fcf_conversion": 0.85,
        "rev_growth": 0.08,
        "eps_growth": 0.09,
        "fcf_growth": 0.08,
        "pe": 22.0,
        "forward_pe": 18.0,
        "p_fcf": 22.0,
        "ev_ebitda": 14.0,
    },
    "Financial Services": {
        "gross_margin": 0.55,
        "op_margin": 0.25,
        "net_margin": 0.20,
        "roe": 0.12,
        "roic": 0.10,
        "fcf_conversion": 0.80,
        "rev_growth": 0.06,
        "eps_growth": 0.08,
        "fcf_growth": 0.07,
        "pe": 12.0,
        "forward_pe": 11.0,
        "p_fcf": 13.0,
        "ev_ebitda": 10.0,
    },
    "Energy": {
        "gross_margin": 0.35,
        "op_margin": 0.14,
        "net_margin": 0.09,
        "roe": 0.14,
        "roic": 0.10,
        "fcf_conversion": 0.75,
        "rev_growth": 0.04,
        "eps_growth": 0.06,
        "fcf_growth": 0.05,
        "pe": 12.0,
        "forward_pe": 11.0,
        "p_fcf": 11.0,
        "ev_ebitda": 6.5,
    },
    "Consumer Defensive": {
        "gross_margin": 0.38,
        "op_margin": 0.12,
        "net_margin": 0.08,
        "roe": 0.18,
        "roic": 0.12,
        "fcf_conversion": 0.85,
        "rev_growth": 0.04,
        "eps_growth": 0.06,
        "fcf_growth": 0.05,
        "pe": 21.0,
        "forward_pe": 19.0,
        "p_fcf": 22.0,
        "ev_ebitda": 14.0,
    },
    "Consumer Cyclical": {
        "gross_margin": 0.38,
        "op_margin": 0.11,
        "net_margin": 0.07,
        "roe": 0.16,
        "roic": 0.12,
        "fcf_conversion": 0.80,
        "rev_growth": 0.07,
        "eps_growth": 0.09,
        "fcf_growth": 0.08,
        "pe": 20.0,
        "forward_pe": 17.0,
        "p_fcf": 20.0,
        "ev_ebitda": 12.0,
    },
    "Communication Services": {
        "gross_margin": 0.52,
        "op_margin": 0.18,
        "net_margin": 0.13,
        "roe": 0.15,
        "roic": 0.11,
        "fcf_conversion": 0.85,
        "rev_growth": 0.07,
        "eps_growth": 0.10,
        "fcf_growth": 0.09,
        "pe": 19.0,
        "forward_pe": 17.0,
        "p_fcf": 20.0,
        "ev_ebitda": 11.0,
    },
    "Basic Materials": {
        "gross_margin": 0.28,
        "op_margin": 0.12,
        "net_margin": 0.08,
        "roe": 0.12,
        "roic": 0.09,
        "fcf_conversion": 0.75,
        "rev_growth": 0.05,
        "eps_growth": 0.07,
        "fcf_growth": 0.06,
        "pe": 16.0,
        "forward_pe": 14.0,
        "p_fcf": 17.0,
        "ev_ebitda": 9.5,
    },
    "Utilities": {
        "gross_margin": 0.40,
        "op_margin": 0.18,
        "net_margin": 0.11,
        "roe": 0.10,
        "roic": 0.06,
        "fcf_conversion": 0.60,
        "rev_growth": 0.04,
        "eps_growth": 0.05,
        "fcf_growth": 0.04,
        "pe": 17.0,
        "forward_pe": 16.0,
        "p_fcf": 20.0,
        "ev_ebitda": 11.0,
    },
    "Real Estate": {
        "gross_margin": 0.55,
        "op_margin": 0.28,
        "net_margin": 0.18,
        "roe": 0.08,
        "roic": 0.05,
        "fcf_conversion": 0.75,
        "rev_growth": 0.05,
        "eps_growth": 0.05,
        "fcf_growth": 0.05,
        "pe": 24.0,
        "forward_pe": 22.0,
        "p_fcf": 18.0,
        "ev_ebitda": 16.0,
    },
    "Default": {
        "gross_margin": 0.42,
        "op_margin": 0.15,
        "net_margin": 0.10,
        "roe": 0.15,
        "roic": 0.11,
        "fcf_conversion": 0.80,
        "rev_growth": 0.07,
        "eps_growth": 0.09,
        "fcf_growth": 0.08,
        "pe": 20.0,
        "forward_pe": 18.0,
        "p_fcf": 21.0,
        "ev_ebitda": 13.0,
    },
}

_SECTOR_ALIASES: dict[str, str] = {
    "technology": "Technology",
    "information technology": "Technology",
    "tech": "Technology",
    "industrials": "Industrials",
    "industrial": "Industrials",
    "healthcare": "Healthcare",
    "health care": "Healthcare",
    "financials": "Financial Services",
    "financial services": "Financial Services",
    "energy": "Energy",
    "consumer defensive": "Consumer Defensive",
    "consumer staples": "Consumer Defensive",
    "consumer cyclical": "Consumer Cyclical",
    "consumer discretionary": "Consumer Cyclical",
    "communication services": "Communication Services",
    "telecommunication services": "Communication Services",
    "basic materials": "Basic Materials",
    "materials": "Basic Materials",
    "utilities": "Utilities",
    "real estate": "Real Estate",
}


def canonical_sector_name(sector: Optional[str]) -> str:
    raw = (sector or "").strip()
    if not raw:
        return "Default"
    if raw in SECTOR_BENCHMARKS:
        return raw
    return _SECTOR_ALIASES.get(raw.lower(), "Default")


def get_sector_benchmarks(sector: Optional[str]) -> dict[str, float]:
    """Return a copy of the fallback median benchmarks for a given sector."""
    return dict(SECTOR_BENCHMARKS[canonical_sector_name(sector)])


def resolve_sector_benchmarks(
    sector: Optional[str],
    sector_averages: Optional[dict[str, Optional[float]]] = None,
) -> dict[str, float]:
    """Merge live/cached sector medians over the static sector fallback benchmarks."""
    bench = get_sector_benchmarks(sector)
    if not sector_averages:
        return bench

    # Support both canonical keys and Asset column aliases (rev_growth_1y -> rev_growth, eps_growth_1y -> eps_growth)
    key_map = {
        "rev_growth_1y": "rev_growth",
        "eps_growth_1y": "eps_growth",
    }
    for k, raw_val in sector_averages.items():
        val = safe_float(raw_val)
        if val is None:
            continue
        target_k = key_map.get(k, k)
        if target_k in bench:
            # Valuation & profitability benchmarks must be positive; growth benchmarks can be any reasonable number
            if target_k in {"rev_growth", "eps_growth", "fcf_growth"}:
                if -0.25 <= val <= 0.60:
                    bench[target_k] = val
            elif val > 0:
                bench[target_k] = val
    return bench


def _extract_growth_horizons(
    annual: list[dict[str, Any]],
    field: str,
) -> tuple[Optional[float], Optional[float], Optional[float]]:
    """Return (1Y, 3Y, 5Y) growth rates as decimals from chronologically sorted annual records."""
    if len(annual) < 2:
        return None, None, None

    end_rec = annual[-1]
    end_val = safe_float(end_rec.get(field))
    if end_val is None:
        return None, None, None

    # 1Y growth
    g_1y: Optional[float] = None
    prev_val = safe_float(annual[-2].get(field))
    if prev_val is not None and prev_val > 0:
        g_1y = compute_percent_change(prev_val, end_val)

    # 3Y CAGR (use 3Y span if >= 4 years, or 2Y span if 3 years available)
    g_3y: Optional[float] = None
    if len(annual) >= 4:
        start_rec = annual[-4]
        yrs = max(1, (end_rec.get("fiscal_year") or 0) - (start_rec.get("fiscal_year") or 0))
        if yrs <= 0 or yrs > 5:
            yrs = 3
        g_3y = compute_cagr(start_rec.get(field), end_val, yrs)
    elif len(annual) == 3:
        start_rec = annual[0]
        yrs = max(1, (end_rec.get("fiscal_year") or 0) - (start_rec.get("fiscal_year") or 0))
        if yrs <= 0 or yrs > 4:
            yrs = 2
        g_3y = compute_cagr(start_rec.get(field), end_val, yrs)

    # 5Y CAGR (when at least 5 annual statements exist)
    g_5y: Optional[float] = None
    if len(annual) >= 5:
        start_idx = max(0, len(annual) - 6)
        start_rec = annual[start_idx]
        yrs = max(1, (end_rec.get("fiscal_year") or 0) - (start_rec.get("fiscal_year") or 0))
        if yrs <= 0 or yrs > 6:
            yrs = len(annual) - 1 - start_idx
        g_5y = compute_cagr(start_rec.get(field), end_val, yrs)

    return g_1y, g_3y, g_5y


def _extract_forward_growth(
    estimates: dict[str, Any],
    metric_key: str,
    latest_actual: Optional[float] = None,
) -> Optional[float]:
    """Extract consensus forward growth (decimal) from fundamentals['estimates'][metric_key]."""
    bucket = estimates.get(metric_key) if isinstance(estimates, dict) else None
    if not isinstance(bucket, dict) or not bucket:
        return None

    candidates: list[float] = []
    for period_key in ("+1y", "0y"):
        row = bucket.get(period_key)
        if not isinstance(row, dict):
            continue
        g = safe_float(row.get("growth"))
        if g is not None and -0.90 <= g <= 3.0:
            candidates.append(g)

    if candidates:
        return round(sum(candidates) / len(candidates), 4)

    # Fallback: derive YoY growth from avg estimates (+1y vs 0y, +1y vs latest actual, or 0y vs latest actual)
    avg_0y = safe_float((bucket.get("0y") or {}).get("avg"))
    avg_1y = safe_float((bucket.get("+1y") or {}).get("avg"))
    if avg_0y is not None and avg_0y > 0 and avg_1y is not None:
        g = compute_percent_change(avg_0y, avg_1y)
        if g is not None and -0.90 <= g <= 3.0:
            return round(g, 4)
    if latest_actual is not None and latest_actual > 0 and avg_1y is not None:
        g = compute_percent_change(latest_actual, avg_1y)
        if g is not None and -0.90 <= g <= 3.0:
            return round(g, 4)
    if latest_actual is not None and latest_actual > 0 and avg_0y is not None:
        g = compute_percent_change(latest_actual, avg_0y)
        if g is not None and -0.90 <= g <= 3.0:
            return round(g, 4)
    return None


def detect_cycle_peak(
    quote: dict[str, Any],
    fundamentals: dict[str, Any],
    current_net_margin: Optional[float] = None,
) -> tuple[bool, Optional[str], Optional[float]]:
    """Detect atypical peak-of-cycle margins vs 5Y average or a loss year within the last 5 years.

    Returns (is_cycle_peak, reason_fr, net_margin_5y_avg). Never alters the numerical score.
    """
    annual = fundamentals.get("annual") or []
    recent_5y = annual[-5:]
    ttm = fundamentals.get("ttm") if isinstance(fundamentals.get("ttm"), dict) else {}

    nm_history: list[float] = []
    has_loss_year = False
    for rec in recent_5y:
        if not isinstance(rec, dict):
            continue
        nm = safe_float(rec.get("net_margin"))
        ni = safe_float(rec.get("net_income"))
        rev = safe_float(rec.get("revenue"))
        if nm is None and ni is not None and rev is not None and rev > 0:
            nm = ni / rev
        if nm is not None:
            nm_history.append(nm)
            if nm < 0:
                has_loss_year = True
        elif ni is not None and ni < 0:
            has_loss_year = True

    net_margin_5y_avg: Optional[float] = (
        round(sum(nm_history) / len(nm_history), 4) if len(nm_history) >= 2 else None
    )

    cur_nm = _first_not_none(
        ttm.get("net_margin"),
        quote.get("net_margin"),
        current_net_margin,
    )

    is_margin_spike = (
        cur_nm is not None
        and cur_nm > 0
        and net_margin_5y_avg is not None
        and net_margin_5y_avg > 0
        and cur_nm > 1.5 * net_margin_5y_avg
    )

    if not is_margin_spike and not has_loss_year:
        return False, None, net_margin_5y_avg

    reasons: list[str] = []
    if is_margin_spike and cur_nm is not None and net_margin_5y_avg is not None:
        reasons.append(
            f"Marge nette actuelle ({cur_nm * 100:.1f} %) > 1,5x sa moyenne 5 ans ({net_margin_5y_avg * 100:.1f} %)"
        )
    if has_loss_year:
        reasons.append("Au moins un exercice en perte nette sur les 5 dernières années")
    return True, " · ".join(reasons), net_margin_5y_avg


def extract_equity_metrics(quote: dict[str, Any], fundamentals: dict[str, Any]) -> dict[str, Any]:
    """Extract unified current multiples, forward estimates, historical averages, growth, margins, and health."""
    annual = fundamentals.get("annual") or []
    latest = annual[-1] if annual else {}
    ttm = fundamentals.get("ttm") if isinstance(fundamentals.get("ttm"), dict) else {}
    estimates = fundamentals.get("estimates") or {}

    price = safe_float(quote.get("price"))
    market_cap = safe_float(quote.get("market_cap"))
    ev = safe_float(quote.get("enterprise_value"))

    eps_current = _first_not_none(ttm.get("eps"), latest.get("eps"))

    pe = safe_float(quote.get("pe"))
    if pe is None and price is not None and price > 0:
        if eps_current is not None and eps_current > 0:
            pe = round(price / eps_current, 2)
    if eps_current is None and price is not None and price > 0 and pe is not None and pe > 0:
        eps_current = price / pe

    # Forward P/E fallback: quote.forward_pe -> price / forward_eps -> price / analyst N+1 (or 0y) EPS estimate
    forward_eps = safe_float(quote.get("forward_eps"))
    forward_pe = safe_float(quote.get("forward_pe"))
    if (forward_pe is None or forward_pe <= 0) and price is not None and price > 0:
        if forward_eps is not None and forward_eps > 0:
            forward_pe = round(price / forward_eps, 2)
        else:
            eps_est_bucket = estimates.get("eps") if isinstance(estimates, dict) else None
            if isinstance(eps_est_bucket, dict):
                for est_key in ("+1y", "0y"):
                    row = eps_est_bucket.get(est_key)
                    if isinstance(row, dict):
                        est_eps = safe_float(row.get("avg"))
                        if est_eps is not None and est_eps > 0:
                            forward_pe = round(price / est_eps, 2)
                            if forward_eps is None:
                                forward_eps = est_eps
                            break

    p_fcf: Optional[float] = None
    latest_fcf = _first_not_none(ttm.get("free_cash_flow"), latest.get("free_cash_flow"))
    fcf_ps = _first_not_none(ttm.get("fcf_per_share"), latest.get("fcf_per_share"))
    fcf_info = safe_float(quote.get("free_cashflow_info"))
    if market_cap is not None and market_cap > 0 and latest_fcf is not None and latest_fcf > 0:
        p_fcf = round(market_cap / latest_fcf, 2)
    elif price is not None and price > 0 and fcf_ps is not None and fcf_ps > 0:
        p_fcf = round(price / fcf_ps, 2)
    elif market_cap is not None and market_cap > 0 and fcf_info is not None and fcf_info > 0:
        p_fcf = round(market_cap / fcf_info, 2)

    # EV/EBITDA fallback: quote.ev_to_ebitda -> (enterpriseValue or (marketCap + totalDebt - totalCash)) / ebitda
    ev_ebitda = safe_float(quote.get("ev_to_ebitda"))
    if ev_ebitda is None or ev_ebitda <= 0:
        ev_for_ratio = ev if (ev is not None and ev > 0) else None
        if ev_for_ratio is None and market_cap is not None and market_cap > 0:
            td_val = _first_not_none(ttm.get("total_debt"), latest.get("total_debt"), quote.get("total_debt_info"))
            tc_val = _first_not_none(ttm.get("cash"), latest.get("cash"), quote.get("total_cash_info"))
            if td_val is not None or tc_val is not None:
                computed_ev = market_cap + (td_val or 0.0) - (tc_val or 0.0)
                if computed_ev > 0:
                    ev_for_ratio = computed_ev
        latest_ebitda = _first_not_none(ttm.get("ebitda"), latest.get("ebitda"), quote.get("ebitda_info"))
        if ev_for_ratio is not None and ev_for_ratio > 0 and latest_ebitda is not None and latest_ebitda > 0:
            ev_ebitda = round(ev_for_ratio / latest_ebitda, 2)
        else:
            ev_ebitda = None

    raw_peg = safe_float(quote.get("peg"))
    peg = raw_peg if (raw_peg is not None and raw_peg > 0) else None

    # Forward EPS growth fallbacks:
    # 1. Explicit quote.forward_eps_growth
    # 2. Analyst estimates (N+1 / 0y growth or avg vs current EPS)
    # 3. forward_eps vs current EPS
    # 4. Implied from PE / Forward PE - 1
    # 5. Deduced from PE / PEG (or Forward PE / PEG)
    forward_eps_growth = _first_not_none(
        quote.get("forward_eps_growth"),
        _extract_forward_growth(estimates, "eps", eps_current),
    )
    if (
        forward_eps_growth is None
        and forward_eps is not None
        and eps_current is not None
        and eps_current > 0
    ):
        g_fe = compute_percent_change(eps_current, forward_eps)
        if g_fe is not None and -0.80 <= g_fe <= 2.0:
            forward_eps_growth = round(g_fe, 4)
    if forward_eps_growth is None and pe is not None and pe > 0 and forward_pe is not None and forward_pe > 0:
        implied_g = (pe / forward_pe) - 1.0
        if -0.80 <= implied_g <= 2.0:
            forward_eps_growth = round(implied_g, 4)
    if forward_eps_growth is None and peg is not None and peg > 0:
        ref_pe = _first_not_none(forward_pe, pe)
        if ref_pe is not None and ref_pe > 0:
            peg_implied_g = (ref_pe / peg) / 100.0
            if 0.005 <= peg_implied_g <= 2.0:
                forward_eps_growth = round(peg_implied_g, 4)

    # Final Forward P/E fallback: PE / (1 + forward_eps_growth) when forward_pe is still missing
    if (
        (forward_pe is None or forward_pe <= 0)
        and pe is not None
        and pe > 0
        and forward_eps_growth is not None
        and (1.0 + forward_eps_growth) > 0.1
    ):
        computed_fpe = pe / (1.0 + forward_eps_growth)
        if 0 < computed_fpe <= 250.0:
            forward_pe = round(computed_fpe, 2)

    forward_rev_growth = _first_not_none(
        quote.get("forward_rev_growth"),
        _extract_forward_growth(estimates, "revenue", _first_not_none(ttm.get("revenue"), latest.get("revenue"))),
    )

    if peg is None and forward_pe is not None and forward_pe > 0:
        if forward_eps_growth is not None and forward_eps_growth > 0.01:
            peg = round(forward_pe / (forward_eps_growth * 100.0), 2)

    # Historical averages over 3-5 recent available years
    hist_mults = (fundamentals.get("historical_multiples") or [])[-5:]
    pe_hist = [v for m in hist_mults if (v := safe_float(m.get("pe"))) is not None and 0 < v <= 200]
    pfcf_hist = [v for m in hist_mults if (v := safe_float(m.get("p_fcf"))) is not None and 0 < v <= 200]
    ev_hist = [v for m in hist_mults if (v := safe_float(m.get("ev_ebitda"))) is not None and 0 < v <= 120]

    hist_avg_pe = round(sum(pe_hist) / len(pe_hist), 2) if pe_hist else None
    hist_avg_p_fcf = round(sum(pfcf_hist) / len(pfcf_hist), 2) if pfcf_hist else None
    hist_avg_ev_ebitda = round(sum(ev_hist) / len(ev_hist), 2) if ev_hist else None
    hist_years_count = min(5, int(fundamentals.get("historical_years_count") or len(hist_mults) or 0))

    # Growth
    rev_1y, rev_3y, rev_5y = _extract_growth_horizons(annual, "revenue")
    eps_1y, eps_3y, eps_5y = _extract_growth_horizons(annual, "eps")
    fcf_1y, fcf_3y, fcf_5y = _extract_growth_horizons(annual, "free_cash_flow")

    rev_1y = _first_not_none(rev_1y, quote.get("revenue_growth_info"))
    eps_1y = _first_not_none(eps_1y, quote.get("earnings_growth_info"))

    # Profitability
    gross_margin = _first_not_none(latest.get("gross_margin"), quote.get("gross_margin"))
    op_margin = _first_not_none(latest.get("op_margin"), quote.get("op_margin"))
    net_margin = _first_not_none(latest.get("net_margin"), quote.get("net_margin"))
    roe = _first_not_none(latest.get("roe"), quote.get("roe"))
    roic = safe_float(latest.get("roic"))
    fcf_conversion = safe_float(latest.get("fcf_conversion"))

    # Health
    net_debt_ebitda = safe_float(latest.get("net_debt_ebitda"))
    if net_debt_ebitda is None:
        td_info = safe_float(quote.get("total_debt_info"))
        tc_info = safe_float(quote.get("total_cash_info"))
        ebitda_info = safe_float(quote.get("ebitda_info"))
        if td_info is not None and tc_info is not None and ebitda_info is not None and ebitda_info > 0:
            net_debt_ebitda = round((td_info - tc_info) / ebitda_info, 2)

    debt_to_equity = safe_float(latest.get("debt_to_equity"))
    if debt_to_equity is None:
        de_info = safe_float(quote.get("debt_to_equity_info"))
        if de_info is not None:
            # Yahoo reports debtToEquity in percentage points (e.g. 45.2 means 0.452x)
            debt_to_equity = round(de_info / 100.0, 3)

    current_ratio = _first_not_none(latest.get("current_ratio"), quote.get("current_ratio_info"))

    _, _, net_margin_5y_avg = detect_cycle_peak(quote, fundamentals, current_net_margin=net_margin)

    return sanitize_for_json(
        {
            "pe": pe,
            "forward_pe": forward_pe,
            "p_fcf": p_fcf,
            "ev_ebitda": ev_ebitda,
            "peg": peg,
            "forward_eps_growth": forward_eps_growth,
            "forward_rev_growth": forward_rev_growth,
            "hist_avg_pe": hist_avg_pe,
            "hist_avg_p_fcf": hist_avg_p_fcf,
            "hist_avg_ev_ebitda": hist_avg_ev_ebitda,
            "hist_years_count": hist_years_count,
            "rev_growth_1y": rev_1y,
            "rev_growth_3y": rev_3y,
            "rev_growth_5y": rev_5y,
            "eps_growth_1y": eps_1y,
            "eps_growth_3y": eps_3y,
            "eps_growth_5y": eps_5y,
            "fcf_growth_1y": fcf_1y,
            "fcf_growth_3y": fcf_3y,
            "fcf_growth_5y": fcf_5y,
            "gross_margin": gross_margin,
            "op_margin": op_margin,
            "net_margin": net_margin,
            "net_margin_5y_avg": net_margin_5y_avg,
            "roe": roe,
            "roic": roic,
            "fcf_conversion": fcf_conversion,
            "net_debt_ebitda": net_debt_ebitda,
            "debt_to_equity": debt_to_equity,
            "current_ratio": current_ratio,
        }
    )


def get_cached_sector_averages(
    db: Session,
    sector: Optional[str],
    industry: Optional[str],
    exclude_ticker: str,
) -> dict[str, Optional[float]]:
    """Compute sector median benchmarks from cached Asset rows (zero network calls), with static fallbacks."""
    rows: list[Asset] = []
    if industry:
        rows = (
            db.query(Asset)
            .filter(
                Asset.asset_type == "EQUITY",
                Asset.industry == industry,
                Asset.ticker != exclude_ticker,
            )
            .all()
        )
    with_multiples = [r for r in rows if r.pe or r.forward_pe or r.p_fcf]
    if len(with_multiples) < 3 and sector:
        rows = (
            db.query(Asset)
            .filter(
                Asset.asset_type == "EQUITY",
                Asset.sector == sector,
                Asset.ticker != exclude_ticker,
            )
            .all()
        )

    def _median_clipped(attr: str, min_val: float, max_val: float, min_count: int = 3) -> Optional[float]:
        vals = [
            v
            for r in rows
            if (v := safe_float(getattr(r, attr, None))) is not None and min_val < v <= max_val
        ]
        if len(vals) < min_count:
            return None
        return round(float(median(vals)), 4)

    fallback = get_sector_benchmarks(sector)
    return {
        "pe": _median_clipped("pe", 0.0, 150.0, min_count=2) or fallback["pe"],
        "forward_pe": _median_clipped("forward_pe", 0.0, 150.0, min_count=2) or fallback["forward_pe"],
        "p_fcf": _median_clipped("p_fcf", 0.0, 150.0, min_count=2) or fallback["p_fcf"],
        "ev_ebitda": fallback["ev_ebitda"],
        "gross_margin": _median_clipped("gross_margin", 0.0, 1.0) or fallback["gross_margin"],
        "op_margin": _median_clipped("op_margin", 0.0, 0.90) or fallback["op_margin"],
        "net_margin": _median_clipped("net_margin", 0.0, 0.85) or fallback["net_margin"],
        "roe": _median_clipped("roe", 0.0, 1.50) or fallback["roe"],
        "roic": fallback["roic"],
        "fcf_conversion": fallback["fcf_conversion"],
        "rev_growth": _median_clipped("rev_growth_1y", -0.30, 0.80) or fallback["rev_growth"],
        "eps_growth": _median_clipped("eps_growth_1y", -0.40, 1.00) or fallback["eps_growth"],
        "fcf_growth": fallback["fcf_growth"],
    }


def _relative_multiple_score(current: Optional[float], reference: Optional[float]) -> tuple[Optional[float], Optional[float]]:
    if current is None or reference is None or current <= 0 or reference <= 0:
        return None, None
    diff_pct = ((current - reference) / reference) * 100.0
    score = piecewise_score(
        diff_pct,
        [(-35.0, 100.0), (-30.0, 98.0), (-15.0, 80.0), (0.0, 55.0), (20.0, 32.0), (40.0, 10.0), (60.0, 5.0)],
    )
    return score, diff_pct


def _relative_profitability_score(value: Optional[float], benchmark: Optional[float]) -> Optional[float]:
    """Score a profitability metric (margin, ROE, ROIC, FCF conversion) relative to its sector median."""
    v = safe_float(value)
    b = safe_float(benchmark)
    if v is None or b is None or b <= 0:
        return None
    if v <= 0:
        return piecewise_score(v, [(-0.15, 5.0), (-0.05, 8.0), (0.0, 15.0)])
    ratio = v / b
    return piecewise_score(
        ratio,
        [(0.0, 15.0), (0.50, 32.0), (0.75, 48.0), (1.00, 65.0), (1.25, 80.0), (1.50, 92.0), (2.00, 100.0)],
    )


def _relative_growth_score(value: Optional[float], benchmark: Optional[float]) -> Optional[float]:
    """Score a growth rate (decimal) relative to its sector median using excess spread."""
    v = safe_float(value)
    b = safe_float(benchmark)
    if v is None or b is None:
        return None
    diff = v - b
    score = piecewise_score(
        diff,
        [(-0.20, 5.0), (-0.10, 22.0), (-0.05, 40.0), (0.0, 60.0), (0.05, 76.0), (0.10, 88.0), (0.20, 100.0)],
    )
    if score is not None and v < 0:
        # Cap shrinking companies so negative growth cannot earn a high growth score even in slow sectors
        score = min(score, 35.0)
    return score


def score_equity(
    quote: dict[str, Any],
    fundamentals: dict[str, Any],
    sector_averages: Optional[dict[str, Optional[float]]] = None,
) -> dict[str, Any]:
    """Compute the 5 /100 scores (sector-relative & forward-looking), cycle-peak alert, badges, and metrics."""
    m = extract_equity_metrics(quote, fundamentals)
    sector_name = quote.get("sector")
    bench = resolve_sector_benchmarks(sector_name, sector_averages)
    financial_mode = is_financial_sector(sector_name, quote.get("industry"))

    # 1. Valorisation /100 (Forward-looking: Forward P/E 35%, PEG 30%, Own History 20%, Sector TTM Multiples 15%)
    fwd_pe_comp, _ = _relative_multiple_score(m.get("forward_pe"), bench.get("forward_pe"))

    peg_comp: Optional[float] = None
    if m.get("peg") is not None and m["peg"] > 0:
        # Strongly favor GARP profiles (PEG <= 1.2)
        peg_comp = piecewise_score(
            m["peg"],
            [
                (0.5, 100.0),
                (0.8, 96.0),
                (1.0, 92.0),
                (1.2, 85.0),
                (1.5, 68.0),
                (2.0, 48.0),
                (2.5, 30.0),
                (3.5, 12.0),
                (5.0, 5.0),
            ],
        )

    # Historical comparison vs own 3-5Y average (reduced weight on TTM P/E)
    hist_weighted_pairs = (
        (("pe", "hist_avg_pe", 1.0),)
        if financial_mode
        else (
            ("p_fcf", "hist_avg_p_fcf", 0.40),
            ("ev_ebitda", "hist_avg_ev_ebitda", 0.35),
            ("pe", "hist_avg_pe", 0.25),
        )
    )
    hist_score_pairs: list[tuple[Optional[float], float]] = []
    hist_diffs: list[float] = []
    for cur_k, hist_k, w in hist_weighted_pairs:
        s, diff = _relative_multiple_score(m.get(cur_k), m.get(hist_k))
        if s is not None and diff is not None:
            hist_score_pairs.append((s, w))
            hist_diffs.append(diff)
    hist_comp = weighted_average(hist_score_pairs)
    hist_diff_pct = round(float(median(hist_diffs)), 1) if hist_diffs else None

    # Sector TTM multiples (reduced weight on TTM P/E)
    sec_ttm_weighted = (
        (("pe", 1.0),)
        if financial_mode
        else (("p_fcf", 0.45), ("ev_ebitda", 0.35), ("pe", 0.20))
    )
    sec_ttm_pairs: list[tuple[Optional[float], float]] = []
    for k, w in sec_ttm_weighted:
        s, _ = _relative_multiple_score(m.get(k), bench.get(k))
        if s is not None:
            sec_ttm_pairs.append((s, w))
    sec_ttm_comp = weighted_average(sec_ttm_pairs)

    val_score = weighted_average(
        [
            (fwd_pe_comp, 0.35),
            (peg_comp, 0.30),
            (hist_comp, 0.20),
            (sec_ttm_comp, 0.15),
        ]
    )

    years_cnt = m.get("hist_years_count") or 0
    if hist_diff_pct is not None and years_cnt >= 2:
        if hist_diff_pct <= -10.0:
            valuation_verdict = f"Moins chère que d'habitude : {hist_diff_pct:.0f} % vs moyenne {years_cnt}A"
        elif hist_diff_pct >= 10.0:
            valuation_verdict = f"Plus chère que d'habitude : +{hist_diff_pct:.0f} % vs moyenne {years_cnt}A"
        else:
            valuation_verdict = f"En ligne avec sa moyenne {years_cnt}A ({hist_diff_pct:+.0f} %)"
    elif val_score is not None:
        if m.get("peg") is not None and 0 < m["peg"] <= 1.2 and val_score >= 65.0:
            valuation_verdict = f"Croissance à prix raisonnable (PEG {m['peg']:.2f})"
        elif val_score >= 65.0:
            valuation_verdict = "Valorisation attractive au regard du secteur et du futur"
        elif val_score >= 45.0:
            valuation_verdict = "Valorisation équilibrée vs secteur"
        else:
            valuation_verdict = "Valorisation exigeante vs secteur"
    else:
        valuation_verdict = "Données de valorisation limitées"

    # 2. Croissance /100 (Sector-relative + Forward EPS Growth priority)
    rev_b = bench["rev_growth"]
    eps_b = bench["eps_growth"]
    fcf_b = bench["fcf_growth"]

    fwd_eps_score = _relative_growth_score(m.get("forward_eps_growth"), eps_b)

    if m.get("forward_rev_growth") is not None:
        rev_score = weighted_average(
            [
                (_relative_growth_score(m.get("forward_rev_growth"), rev_b), 0.45),
                (_relative_growth_score(m.get("rev_growth_1y"), rev_b), 0.30),
                (_relative_growth_score(m.get("rev_growth_3y"), rev_b), 0.15),
                (_relative_growth_score(m.get("rev_growth_5y"), rev_b), 0.10),
            ]
        )
    else:
        rev_score = weighted_average(
            [
                (_relative_growth_score(m.get("rev_growth_1y"), rev_b), 0.45),
                (_relative_growth_score(m.get("rev_growth_3y"), rev_b), 0.35),
                (_relative_growth_score(m.get("rev_growth_5y"), rev_b), 0.20),
            ]
        )

    hist_eps_score = weighted_average(
        [
            (_relative_growth_score(m.get("eps_growth_1y"), eps_b), 0.45),
            (_relative_growth_score(m.get("eps_growth_3y"), eps_b), 0.35),
            (_relative_growth_score(m.get("eps_growth_5y"), eps_b), 0.20),
        ]
    )
    fcf_score = weighted_average(
        [
            (_relative_growth_score(m.get("fcf_growth_1y"), fcf_b), 0.45),
            (_relative_growth_score(m.get("fcf_growth_3y"), fcf_b), 0.35),
            (_relative_growth_score(m.get("fcf_growth_5y"), fcf_b), 0.20),
        ]
    )

    deltas: list[float] = []
    for k1, k3, k5 in (
        ("rev_growth_1y", "rev_growth_3y", "rev_growth_5y"),
        ("eps_growth_1y", "eps_growth_3y", "eps_growth_5y"),
    ):
        g1 = m.get(k1)
        glong = _first_not_none(m.get(k3), m.get(k5))
        if g1 is not None and glong is not None:
            deltas.append(g1 - glong)

    growth_trend = "Stable"
    dyn_score: Optional[float] = None
    bonus = 0.0
    if deltas:
        avg_delta = sum(deltas) / len(deltas)
        if avg_delta >= 0.03:
            growth_trend = "Accélération"
            dyn_score = min(100.0, 75.0 + avg_delta * 250.0)
            bonus = min(6.0, avg_delta * 60.0)
        elif avg_delta <= -0.03:
            growth_trend = "Ralentissement"
            dyn_score = max(5.0, 45.0 + avg_delta * 250.0)
            bonus = max(-6.0, avg_delta * 60.0)
        else:
            growth_trend = "Stable"
            dyn_score = 55.0

    growth_base = weighted_average(
        [
            (fwd_eps_score, 0.35),
            (rev_score, 0.25),
            (hist_eps_score, 0.20),
            (fcf_score, 0.10),
            (dyn_score, 0.10),
        ]
    )
    growth_score = (
        round(max(0.0, min(100.0, growth_base + bonus * 0.5)), 1)
        if growth_base is not None
        else None
    )

    # 3. Qualité & Rentabilité /100 (100% Sector-relative)
    gm_s = _relative_profitability_score(m.get("gross_margin"), bench["gross_margin"])
    om_s = _relative_profitability_score(m.get("op_margin"), bench["op_margin"])
    nm_s = _relative_profitability_score(m.get("net_margin"), bench["net_margin"])
    roe_s = _relative_profitability_score(m.get("roe"), bench["roe"])
    roic_s = _relative_profitability_score(m.get("roic"), bench["roic"])
    ret_s = weighted_average([(roe_s, 0.50), (roic_s, 0.50)])
    fcf_conv_s = _relative_profitability_score(m.get("fcf_conversion"), bench["fcf_conversion"])

    quality_score = weighted_average(
        [(gm_s, 0.20), (om_s, 0.20), (nm_s, 0.20), (ret_s, 0.25), (fcf_conv_s, 0.15)]
    )

    # 4. Santé Financière /100
    if financial_mode:
        fin_roe = _relative_profitability_score(m.get("roe"), bench["roe"])
        fin_nm = _relative_profitability_score(m.get("net_margin"), bench["net_margin"])
        fin_de = piecewise_score(
            m.get("debt_to_equity"), [(1.0, 90.0), (4.0, 70.0), (10.0, 50.0), (20.0, 25.0)]
        )
        health_score = weighted_average([(fin_roe, 0.50), (fin_nm, 0.30), (fin_de, 0.20)])
        health_expl = "Santé financière évaluée selon les critères du secteur financier"
    else:
        nd_s = piecewise_score(
            m.get("net_debt_ebitda"),
            [(-1.0, 100.0), (0.0, 100.0), (1.0, 80.0), (2.5, 55.0), (3.5, 30.0), (4.5, 10.0), (6.0, 5.0)],
        )
        de_s = piecewise_score(
            m.get("debt_to_equity"),
            [(0.0, 100.0), (0.3, 95.0), (1.0, 65.0), (1.8, 35.0), (2.5, 15.0), (4.0, 5.0)],
        )
        cr_s = piecewise_score(
            m.get("current_ratio"),
            [(0.5, 5.0), (0.8, 15.0), (1.0, 45.0), (1.5, 75.0), (2.0, 95.0), (2.5, 100.0)],
        )
        health_score = weighted_average([(nd_s, 0.45), (de_s, 0.30), (cr_s, 0.25)])
        if m.get("net_debt_ebitda") is not None and m["net_debt_ebitda"] <= 0:
            health_expl = "Trésorerie nette positive (bilan solide)"
        elif m.get("net_debt_ebitda") is not None:
            health_expl = f"Dette nette / EBITDA : {m['net_debt_ebitda']:.1f}x"
        else:
            health_expl = "Structure financière (dette / liquidité)"

    # 5. Note Globale /100
    global_score = weighted_average(
        [(val_score, 0.25), (growth_score, 0.25), (quality_score, 0.30), (health_score, 0.20)]
    )

    # Cycle-peak warning badge (non-destructive: does NOT overwrite the score)
    cycle_peak_warning, cycle_peak_reason, _ = detect_cycle_peak(
        quote, fundamentals, current_net_margin=m.get("net_margin")
    )

    # Summary Badge
    q_v = quality_score or 0.0
    v_v = val_score or 50.0
    g_v = growth_score or 50.0
    h_v = health_score or 50.0
    gl_v = global_score or 50.0

    if quality_score is not None and val_score is not None and q_v >= 70.0 and v_v >= 65.0:
        badge, badge_tone = "Leader sous-évalué", "emerald"
    elif quality_score is not None and val_score is not None and q_v >= 70.0 and v_v < 45.0:
        badge, badge_tone = "Qualité chère", "amber"
    elif growth_score is not None and health_score is not None and g_v >= 70.0 and h_v < 50.0:
        badge, badge_tone = "Croissance à risque", "coral"
    elif val_score is not None and growth_score is not None and v_v >= 75.0 and g_v < 45.0:
        badge, badge_tone = "Value / Décote", "emerald"
    elif gl_v >= 70.0:
        badge, badge_tone = "Fondamentaux solides", "emerald"
    elif gl_v >= 50.0:
        badge, badge_tone = "Équilibrée", "amber"
    else:
        badge, badge_tone = "À surveiller", "coral"

    growth_expl = f"Tendance : {growth_trend}"
    if m.get("forward_eps_growth") is not None:
        growth_expl += f" (BPA prév. {m['forward_eps_growth'] * 100:+.1f} %)"
    elif m.get("rev_growth_1y") is not None:
        growth_expl += f" (CA 1A {m['rev_growth_1y'] * 100:+.1f} %)"

    quality_parts: list[str] = []
    if m.get("net_margin") is not None:
        quality_parts.append(
            f"Marge nette {m['net_margin'] * 100:.1f} % (sect. {bench['net_margin'] * 100:.0f} %)"
        )
    elif m.get("op_margin") is not None:
        quality_parts.append(f"Marge opé {m['op_margin'] * 100:.1f} %")
    if m.get("roe") is not None:
        quality_parts.append(f"ROE {m['roe'] * 100:.1f} %")
    quality_expl = " · ".join(quality_parts) if quality_parts else "Rentabilité relative au secteur"

    return sanitize_for_json(
        {
            "mode": "EQUITY",
            "global": {
                "score": global_score,
                "label": "Note Globale",
                "tone": score_tone(global_score),
                "explanation": "Moyenne pondérée (25% Valo, 25% Croissance, 30% Qualité, 20% Santé)",
            },
            "valuation": {
                "score": val_score,
                "label": "Valorisation",
                "tone": score_tone(val_score),
                "explanation": valuation_verdict,
            },
            "growth": {
                "score": growth_score,
                "label": "Croissance",
                "tone": score_tone(growth_score),
                "explanation": growth_expl,
            },
            "quality": {
                "score": quality_score,
                "label": "Qualité & Rentabilité",
                "tone": score_tone(quality_score),
                "explanation": quality_expl,
            },
            "health": {
                "score": health_score,
                "label": "Santé Financière",
                "tone": score_tone(health_score),
                "explanation": health_expl,
            },
            "summary_badge": badge,
            "summary_tone": badge_tone,
            "valuation_verdict": valuation_verdict,
            "growth_trend": growth_trend,
            "cycle_peak_warning": cycle_peak_warning,
            "cycle_peak_reason": cycle_peak_reason,
            "historical_averages": {
                "years_count": years_cnt,
                "pe": m.get("hist_avg_pe"),
                "p_fcf": m.get("hist_avg_p_fcf"),
                "ev_ebitda": m.get("hist_avg_ev_ebitda"),
                "diff_pct": hist_diff_pct,
            },
            "metrics": m,
            "etf_metrics": None,
        }
    )


def _window_perf_and_cagr(points: list[dict[str, Any]], years: Optional[int]) -> tuple[Optional[float], Optional[float]]:
    if len(points) < 2:
        return None, None
    last_pt = points[-1]
    last_close = safe_float(last_pt.get("close"))
    if last_close is None or last_close <= 0:
        return None, None

    if years is None:
        subset = points
    else:
        last_dt = datetime.strptime(last_pt["date"], "%Y-%m-%d")
        cutoff_str = (last_dt - timedelta(days=int(round(years * 365.25)))).strftime("%Y-%m-%d")
        subset = [p for p in points if p["date"] >= cutoff_str]
        if len(subset) < 2:
            return None, None
        # Ensure we actually have meaningful span (at least 75% of requested years)
        d0 = datetime.strptime(subset[0]["date"], "%Y-%m-%d")
        if (last_dt - d0).days < years * 270:
            return None, None

    first_close = safe_float(subset[0].get("close"))
    if first_close is None or first_close <= 0:
        return None, None

    perf = compute_percent_change(first_close, last_close)
    perf_pct = round(perf * 100.0, 2) if perf is not None else None

    d0 = datetime.strptime(subset[0]["date"], "%Y-%m-%d")
    d1 = datetime.strptime(subset[-1]["date"], "%Y-%m-%d")
    span_days = (d1 - d0).days
    cagr_pct = None
    if span_days >= 360:
        cagr = compute_cagr(first_close, last_close, span_days / 365.25)
        if cagr is not None:
            cagr_pct = round(cagr * 100.0, 2)

    return perf_pct, cagr_pct


def score_etf(quote: dict[str, Any], price_history_max: dict[str, Any]) -> dict[str, Any]:
    """Compute /100 scores adapted for ETFs (TER, Performance, AUM, Volatility & Drawdown)."""
    points = price_history_max.get("points") or []
    perf_1y, cagr_1y = _window_perf_and_cagr(points, 1)
    perf_3y, cagr_3y = _window_perf_and_cagr(points, 3)
    perf_5y, cagr_5y = _window_perf_and_cagr(points, 5)
    perf_max, cagr_max = _window_perf_and_cagr(points, None)

    vol_pct = safe_float(price_history_max.get("annualized_volatility_pct"))
    mdd_pct = safe_float(price_history_max.get("max_drawdown_pct"))

    ter = safe_float(quote.get("expense_ratio"))
    aum = safe_float(quote.get("total_assets"))

    fees_raw = piecewise_score(
        ter,
        [(0.0005, 100.0), (0.0015, 92.0), (0.0030, 80.0), (0.0050, 62.0), (0.0080, 35.0), (0.0150, 10.0)],
    )
    fees_score = round(fees_raw, 1) if fees_raw is not None else None
    ref_cagr_dec = (
        (cagr_5y / 100.0)
        if cagr_5y is not None
        else (cagr_3y / 100.0 if cagr_3y is not None else (cagr_1y / 100.0 if cagr_1y is not None else None))
    )
    perf_raw = piecewise_score(
        ref_cagr_dec,
        [(0.0, 20.0), (0.05, 50.0), (0.09, 75.0), (0.14, 92.0), (0.20, 100.0)],
    )
    perf_score = round(perf_raw, 1) if perf_raw is not None else None
    aum_raw = piecewise_score(
        aum,
        [(50e6, 25.0), (250e6, 55.0), (1e9, 75.0), (5e9, 92.0), (20e9, 100.0)],
    )
    aum_score = round(aum_raw, 1) if aum_raw is not None else None
    vol_s = piecewise_score(vol_pct, [(10.0, 95.0), (16.0, 75.0), (22.0, 55.0), (35.0, 20.0)])
    mdd_abs = abs(mdd_pct) if mdd_pct is not None else None
    mdd_s = piecewise_score(mdd_abs, [(10.0, 95.0), (20.0, 75.0), (35.0, 50.0), (55.0, 15.0)])
    risk_score = weighted_average([(vol_s, 0.50), (mdd_s, 0.50)])

    global_score = weighted_average(
        [(fees_score, 0.30), (perf_score, 0.30), (aum_score, 0.20), (risk_score, 0.20)]
    )

    gl_v = global_score or 50.0
    if gl_v >= 75.0:
        badge, badge_tone = "ETF de référence", "emerald"
    elif gl_v >= 55.0:
        badge, badge_tone = "ETF solide", "emerald"
    else:
        badge, badge_tone = "ETF à comparer", "amber"

    ter_pct = round(ter * 100.0, 2) if ter is not None else None
    fees_expl = f"Frais courants (TER) : {ter_pct:.2f} %" if ter_pct is not None else "Frais courants non publiés"
    perf_expl = (
        f"CAGR 5A : {cagr_5y:+.1f} % / an"
        if cagr_5y is not None
        else (f"CAGR 3A : {cagr_3y:+.1f} % / an" if cagr_3y is not None else "Historique de performance")
    )
    aum_expl = f"Encours : {aum / 1e9:.2f} Md" if aum and aum >= 1e9 else (f"Encours : {aum / 1e6:.0f} M" if aum else "Encours non publié")
    risk_parts: list[str] = []
    if vol_pct is not None:
        risk_parts.append(f"Volatilité {vol_pct:.1f} %")
    if mdd_pct is not None:
        risk_parts.append(f"Drawdown max {mdd_pct:.1f} %")
    risk_expl = " · ".join(risk_parts) if risk_parts else "Volatilité et drawdown historique"

    return sanitize_for_json(
        {
            "mode": "ETF",
            "global": {
                "score": global_score,
                "label": "Note Globale ETF",
                "tone": score_tone(global_score),
                "explanation": "Moyenne pondérée (30% Frais, 30% Performance, 20% Encours, 20% Risque)",
            },
            "valuation": {
                "score": fees_score,
                "label": "Frais (TER)",
                "tone": score_tone(fees_score),
                "explanation": fees_expl,
            },
            "growth": {
                "score": perf_score,
                "label": "Performance",
                "tone": score_tone(perf_score),
                "explanation": perf_expl,
            },
            "quality": {
                "score": aum_score,
                "label": "Encours (AUM)",
                "tone": score_tone(aum_score),
                "explanation": aum_expl,
            },
            "health": {
                "score": risk_score,
                "label": "Risque & Drawdown",
                "tone": score_tone(risk_score),
                "explanation": risk_expl,
            },
            "summary_badge": badge,
            "summary_tone": badge_tone,
            "valuation_verdict": fees_expl,
            "growth_trend": "ETF",
            "cycle_peak_warning": False,
            "cycle_peak_reason": None,
            "historical_averages": None,
            "metrics": None,
            "etf_metrics": {
                "ter_pct": ter_pct,
                "aum": aum,
                "perf_1y_pct": perf_1y,
                "perf_3y_pct": perf_3y,
                "perf_5y_pct": perf_5y,
                "perf_max_pct": perf_max,
                "cagr_3y_pct": cagr_3y,
                "cagr_5y_pct": cagr_5y,
                "cagr_max_pct": cagr_max,
                "volatility_pct": vol_pct,
                "max_drawdown_pct": mdd_pct,
            },
        }
    )


def persist_asset_scores(
    db: Session,
    ticker: str,
    scores: dict[str, Any],
) -> None:
    """Persist computed metrics & 5 /100 scores onto the Asset row for Screener & Portfolio."""
    if _is_sqlite_session(db):
        with _sqlite_write_lock:
            _write_asset_scores(db, ticker, scores)
    else:
        _write_asset_scores(db, ticker, scores)


def _write_asset_scores(
    db: Session,
    ticker: str,
    scores: dict[str, Any],
) -> None:
    asset = db.get(Asset, ticker)
    metrics = scores.get("metrics") or {}
    if asset is not None:
        if metrics:
            if metrics.get("pe") is not None:
                asset.pe = metrics["pe"]
            if metrics.get("forward_pe") is not None:
                asset.forward_pe = metrics["forward_pe"]
            asset.p_fcf = metrics.get("p_fcf")
            if metrics.get("peg") is not None:
                asset.peg = metrics["peg"]
            asset.rev_growth_1y = metrics.get("rev_growth_1y")
            asset.rev_growth_3y = metrics.get("rev_growth_3y")
            asset.eps_growth_1y = metrics.get("eps_growth_1y")
            if metrics.get("gross_margin") is not None:
                asset.gross_margin = metrics["gross_margin"]
            if metrics.get("op_margin") is not None:
                asset.op_margin = metrics["op_margin"]
            if metrics.get("net_margin") is not None:
                asset.net_margin = metrics["net_margin"]
            if metrics.get("roe") is not None:
                asset.roe = metrics["roe"]
            asset.net_debt_ebitda = metrics.get("net_debt_ebitda")

        asset.score_global = (scores.get("global") or {}).get("score")
        asset.score_valuation = (scores.get("valuation") or {}).get("score")
        asset.score_growth = (scores.get("growth") or {}).get("score")
        asset.score_quality = (scores.get("quality") or {}).get("score")
        asset.score_health = (scores.get("health") or {}).get("score")
        asset.cycle_peak_warning = bool(scores.get("cycle_peak_warning", False))
        asset.cycle_peak_reason = scores.get("cycle_peak_reason")
        asset.updated_at = utc_now()

    g_score = safe_float((scores.get("global") or {}).get("score"))
    if g_score is not None:
        today_str = utc_now().strftime("%Y-%m-%d")
        snap = (
            db.query(ScoreSnapshot)
            .filter(ScoreSnapshot.ticker == ticker, ScoreSnapshot.snapshot_date == today_str)
            .first()
        )
        v_score = safe_float((scores.get("valuation") or {}).get("score"))
        gr_score = safe_float((scores.get("growth") or {}).get("score"))
        q_score = safe_float((scores.get("quality") or {}).get("score"))
        h_score = safe_float((scores.get("health") or {}).get("score"))
        if snap is None:
            db.add(
                ScoreSnapshot(
                    ticker=ticker,
                    snapshot_date=today_str,
                    score_global=g_score,
                    score_valuation=v_score,
                    score_growth=gr_score,
                    score_quality=q_score,
                    score_health=h_score,
                )
            )
        else:
            snap.score_global = g_score
            snap.score_valuation = v_score
            snap.score_growth = gr_score
            snap.score_quality = q_score
            snap.score_health = h_score

    try:
        db.commit()
    except Exception:
        db.rollback()


def compute_score_history(
    db: Session,
    ticker: str,
    quote: dict[str, Any],
    fundamentals: dict[str, Any],
    prices: Optional[dict[str, Any]],
    current_scores: dict[str, Any],
) -> dict[str, Any]:
    """Reconstruct historical annual scores using historical prices + statements, merged with saved DB snapshots."""
    sym = ticker.strip().upper()
    asset_type = quote.get("asset_type") or "EQUITY"
    points: list[dict[str, Any]] = []

    raw_px_points = (prices or {}).get("points") or []
    px_dates: list[str] = []
    px_closes: list[float] = []
    for pt in raw_px_points:
        dt = pt.get("date")
        c = safe_float(pt.get("close"))
        if dt and c is not None and c > 0:
            px_dates.append(str(dt)[:10])
            px_closes.append(float(c))

    cur_price = safe_float(quote.get("price")) or (px_closes[-1] if px_closes else None)
    cur_shares = safe_float(quote.get("shares_outstanding"))

    def _closest_price(target_dt: str) -> Optional[float]:
        if not px_dates:
            return cur_price
        idx = bisect_right(px_dates, target_dt) - 1
        if idx >= 0:
            return px_closes[idx]
        return px_closes[0]

    annual_raw = [r for r in (fundamentals.get("annual") or []) if isinstance(r, dict)]
    annual_sorted = sorted(
        annual_raw,
        key=lambda r: str(r.get("period_end") or r.get("year") or ""),
    )
    annual_tail = annual_sorted[-5:]
    annual_cutoff_idx = len(annual_sorted) - len(annual_tail)

    if asset_type != "ETF" and annual_tail:
        snapshot_clear_keys = (
            "pe",
            "forward_pe",
            "peg",
            "ev_to_ebitda",
            "enterprise_value",
            "gross_margin",
            "op_margin",
            "net_margin",
            "roe",
            "roa",
            "revenue_growth_info",
            "earnings_growth_info",
            "current_ratio_info",
            "debt_to_equity_info",
            "total_cash_info",
            "total_debt_info",
            "free_cashflow_info",
            "ebitda_info",
        )
        for offset, rec in enumerate(annual_tail):
            yr_label = str(rec.get("year") or str(rec.get("period_end") or "")[:4])
            if not yr_label:
                continue
            target_dt = str(rec.get("period_end") or f"{yr_label}-12-31")[:10]
            hist_px = _closest_price(target_dt)
            hist_quote = dict(quote)
            for k in snapshot_clear_keys:
                hist_quote[k] = None
            hist_quote["price"] = hist_px
            shares_rec = safe_float(rec.get("shares_outstanding")) or cur_shares
            if hist_px is not None and shares_rec is not None and shares_rec > 0:
                hist_quote["market_cap"] = hist_px * shares_rec
            elif (
                hist_px is not None
                and cur_price
                and cur_price > 0
                and safe_float(quote.get("market_cap"))
            ):
                hist_quote["market_cap"] = float(quote["market_cap"]) * (hist_px / cur_price)

            slice_funds = {
                "annual": annual_sorted[: annual_cutoff_idx + offset + 1],
                "ttm": rec,
            }
            try:
                hist_scores = score_equity(hist_quote, slice_funds, sector_averages=None)
                g_val = safe_float((hist_scores.get("global") or {}).get("score"))
                if g_val is not None:
                    points.append(
                        {
                            "label": yr_label,
                            "date": target_dt,
                            "score_global": round(g_val, 1),
                            "score_valuation": safe_float((hist_scores.get("valuation") or {}).get("score")),
                            "score_growth": safe_float((hist_scores.get("growth") or {}).get("score")),
                            "score_quality": safe_float((hist_scores.get("quality") or {}).get("score")),
                            "score_health": safe_float((hist_scores.get("health") or {}).get("score")),
                            "price": round(hist_px, 2) if hist_px is not None else None,
                            "source": "annual",
                        }
                    )
            except Exception:
                continue

    today_str = utc_now().strftime("%Y-%m-%d")
    last_annual_date = points[-1]["date"] if points else ""
    db_snaps = (
        db.query(ScoreSnapshot)
        .filter(ScoreSnapshot.ticker == sym)
        .order_by(ScoreSnapshot.snapshot_date.asc())
        .all()
    )
    for snap in db_snaps:
        if snap.snapshot_date == today_str:
            continue
        if last_annual_date and snap.snapshot_date <= last_annual_date:
            continue
        if snap.score_global is not None:
            points.append(
                {
                    "label": snap.snapshot_date,
                    "date": snap.snapshot_date,
                    "score_global": round(float(snap.score_global), 1),
                    "score_valuation": safe_float(snap.score_valuation),
                    "score_growth": safe_float(snap.score_growth),
                    "score_quality": safe_float(snap.score_quality),
                    "score_health": safe_float(snap.score_health),
                    "price": round(_closest_price(snap.snapshot_date), 2)
                    if _closest_price(snap.snapshot_date) is not None
                    else None,
                    "source": "snapshot",
                }
            )

    live_g = safe_float((current_scores.get("global") or {}).get("score"))
    if live_g is not None:
        points.append(
            {
                "label": "Actuel",
                "date": today_str,
                "score_global": round(live_g, 1),
                "score_valuation": safe_float((current_scores.get("valuation") or {}).get("score")),
                "score_growth": safe_float((current_scores.get("growth") or {}).get("score")),
                "score_quality": safe_float((current_scores.get("quality") or {}).get("score")),
                "score_health": safe_float((current_scores.get("health") or {}).get("score")),
                "price": round(cur_price, 2) if cur_price is not None else None,
                "source": "live",
            }
        )

    trend_delta_pts: Optional[float] = None
    trend_label = "Stable"
    scored_pts = [p["score_global"] for p in points if p.get("score_global") is not None]
    if len(scored_pts) >= 2:
        trend_delta_pts = round(scored_pts[-1] - scored_pts[0], 1)
        if trend_delta_pts >= 4.0:
            trend_label = "En amélioration"
        elif trend_delta_pts <= -4.0:
            trend_label = "En baisse"

    return sanitize_for_json(
        {
            "ticker": sym,
            "asset_type": asset_type,
            "points": points,
            "trend_delta_pts": trend_delta_pts,
            "trend_label": trend_label,
            "updated_at": utc_now().isoformat(),
        }
    )
