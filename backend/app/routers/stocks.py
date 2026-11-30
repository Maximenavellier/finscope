from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.db.database import get_db
from app.schemas.market import (
    AnalystsResponse,
    FundamentalsResponse,
    PriceHistoryResponse,
    SegmentsResponse,
    StockInfoResponse,
    StockNewsResponse,
    SurprisesResponse,
)
from app.schemas.scoring import (
    FairValueRequest,
    FairValueResponse,
    PeerOverrideRequest,
    PeerOverridesResponse,
    PeersComparisonResponse,
    ScoreHistoryResponse,
    StockOverviewResponse,
)
from app.services.cache_service import cache_service
from app.services.market_data import market_data_service, normalize_ticker
from app.services.peers_service import peers_service, update_peer_override
from app.services.scoring_engine import (
    compute_score_history,
    get_cached_sector_averages,
    persist_asset_scores,
    score_equity,
    score_etf,
)
from app.services.decision_engine import detect_red_flags
from app.services.valuation_engine import calculate_fair_value, compute_default_fair_value
from app.utils.math_utils import safe_float, utc_now

router = APIRouter(prefix="/api/stocks", tags=["stocks"])


def _with_per_share_fields(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    enriched: list[dict[str, Any]] = []
    for rec in records:
        item = dict(rec)
        shares = item.get("shares_outstanding")
        if shares and shares > 0:
            if item.get("cash") is not None and item.get("cash_per_share") is None:
                item["cash_per_share"] = item["cash"] / shares
            if item.get("total_debt") is not None and item.get("total_debt_per_share") is None:
                item["total_debt_per_share"] = item["total_debt"] / shares
        enriched.append(item)
    return enriched


@router.get("/{ticker}/info", response_model=StockInfoResponse)
def get_stock_info(
    ticker: str,
    refresh: bool = Query(False),
    db: Session = Depends(get_db),
):
    try:
        return market_data_service.get_quote_and_info(db, ticker, refresh=refresh)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/{ticker}/prices", response_model=PriceHistoryResponse)
def get_stock_prices(
    ticker: str,
    period: str = Query("MAX"),
    currency: Optional[str] = Query(None),
    refresh: bool = Query(False),
    db: Session = Depends(get_db),
):
    try:
        return market_data_service.get_price_history(
            db,
            ticker,
            period=period,
            currency=currency,
            refresh=refresh,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/{ticker}/fundamentals", response_model=FundamentalsResponse)
def get_stock_fundamentals(
    ticker: str,
    frequency: str = Query("annual"),
    per_share: bool = Query(False),
    refresh: bool = Query(False),
    db: Session = Depends(get_db),
):
    try:
        data = market_data_service.get_fundamentals(db, ticker, refresh=refresh)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    freq_norm = "quarterly" if frequency.strip().lower() == "quarterly" else "annual"
    annual = _with_per_share_fields(data.get("annual") or [])
    quarterly = _with_per_share_fields(data.get("quarterly") or [])
    raw_ttm = data.get("ttm")
    ttm = _with_per_share_fields([raw_ttm])[0] if isinstance(raw_ttm, dict) else None
    series = quarterly if freq_norm == "quarterly" else annual

    return {
        **data,
        "frequency": freq_norm,
        "per_share": per_share,
        "series": series,
        "annual": annual,
        "quarterly": quarterly,
        "ttm": ttm,
    }


@router.get("/{ticker}/analysts", response_model=AnalystsResponse)
def get_stock_analysts(
    ticker: str,
    refresh: bool = Query(False),
    db: Session = Depends(get_db),
):
    try:
        return market_data_service.get_analysts(db, ticker, refresh=refresh)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/{ticker}/surprises", response_model=SurprisesResponse)
def get_stock_surprises(
    ticker: str,
    refresh: bool = Query(False),
    db: Session = Depends(get_db),
):
    try:
        return market_data_service.get_surprises(db, ticker, refresh=refresh)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/{ticker}/segments", response_model=SegmentsResponse)
def get_stock_segments(
    ticker: str,
    refresh: bool = Query(False),
    db: Session = Depends(get_db),
):
    try:
        return market_data_service.get_segments(db, ticker, refresh=refresh)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/{ticker}/overview", response_model=StockOverviewResponse)
def get_stock_overview(
    ticker: str,
    refresh: bool = Query(False),
    db: Session = Depends(get_db),
):
    sym = normalize_ticker(ticker)
    if refresh:
        cache_service.invalidate(db, f"peers:{sym}")
    try:
        quote = market_data_service.get_quote_and_info(db, sym, refresh=refresh)
        if quote.get("asset_type") == "ETF":
            price_history = market_data_service.get_price_history(
                db, sym, period="MAX", refresh=refresh
            )
            scores = score_etf(quote, price_history)
            fair_value = compute_default_fair_value(quote, {"available": False})
            red_flags: list[dict[str, Any]] = []
        else:
            fundamentals = market_data_service.get_fundamentals(db, sym, refresh=refresh)
            # If yfinance estimates are empty, enrich from cached analysts forecasts (zero network calls)
            est_eps = ((fundamentals.get("estimates") or {}).get("eps") or {})
            if not est_eps:
                cached_an = cache_service.get(db, f"analysts:{sym}", allow_stale=True)
                if cached_an is not None and isinstance(cached_an.payload, dict):
                    future_pts = [
                        pt
                        for pt in (cached_an.payload.get("eps_forecasts") or [])
                        if not pt.get("is_actual") and safe_float(pt.get("avg")) is not None
                    ]
                    if future_pts:
                        synth_eps: dict[str, Any] = {}
                        synth_eps["0y"] = {"avg": safe_float(future_pts[0].get("avg"))}
                        if len(future_pts) >= 2:
                            synth_eps["+1y"] = {"avg": safe_float(future_pts[1].get("avg"))}
                        fundamentals = {
                            **fundamentals,
                            "estimates": {
                                **(fundamentals.get("estimates") or {}),
                                "eps": synth_eps,
                            },
                        }

            sector_avg = get_cached_sector_averages(
                db, quote.get("sector"), quote.get("industry"), sym
            )
            scores = score_equity(quote, fundamentals, sector_averages=sector_avg)

            # Backfill missing quote display fields from computed metrics & fundamentals
            quote_out = dict(quote)
            sc_metrics = scores.get("metrics") or {}
            if quote_out.get("forward_pe") is None and sc_metrics.get("forward_pe") is not None:
                quote_out["forward_pe"] = sc_metrics["forward_pe"]
            if quote_out.get("ev_to_ebitda") is None and sc_metrics.get("ev_ebitda") is not None:
                quote_out["ev_to_ebitda"] = sc_metrics["ev_ebitda"]
            if quote_out.get("peg") is None and sc_metrics.get("peg") is not None:
                quote_out["peg"] = sc_metrics["peg"]
            if quote_out.get("dividend_yield") is None:
                px_val = safe_float(quote_out.get("price"))
                div_rate = safe_float(quote_out.get("dividend_rate"))
                if div_rate is not None and div_rate > 0 and px_val is not None and px_val > 0:
                    ratio = div_rate / px_val
                    if 0.0 < ratio <= 0.30:
                        quote_out["dividend_yield"] = round(ratio, 5)
                elif px_val is not None and px_val > 0:
                    divs = fundamentals.get("dividends_annual") or []
                    cur_yr = utc_now().year
                    recent_divs = [
                        d for d in divs
                        if isinstance(d, dict)
                        and (d.get("year") or 0) >= cur_yr - 2
                        and (safe_float(d.get("dividend_per_share")) or 0.0) > 0
                    ]
                    if recent_divs:
                        last_dps = safe_float(recent_divs[-1].get("dividend_per_share"))
                        if last_dps is not None and 0.0 < (last_dps / px_val) <= 0.30:
                            quote_out["dividend_yield"] = round(last_dps / px_val, 5)
            quote = quote_out

            fair_value = compute_default_fair_value(quote, fundamentals)
            if (
                scores.get("summary_badge") == "Leader sous-évalué"
                and fair_value.get("available")
                and fair_value.get("upside_pct") is not None
                and fair_value["upside_pct"] < -10.0
            ):
                scores["summary_badge"] = "Leader de qualité"
            red_flags = detect_red_flags(quote, fundamentals)

        persist_asset_scores(db, sym, scores)
        return {
            "info": quote,
            "scores": scores,
            "fair_value": fair_value,
            "red_flags": red_flags,
            "updated_at": quote["updated_at"],
            "is_stale": bool(quote.get("is_stale", False)),
        }
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/{ticker}/fair-value", response_model=FairValueResponse)
def calculate_stock_fair_value(
    ticker: str,
    body: FairValueRequest,
    db: Session = Depends(get_db),
):
    try:
        quote = market_data_service.get_quote_and_info(db, ticker, refresh=False)
        fundamentals = market_data_service.get_fundamentals(db, ticker, refresh=False)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    defaults = compute_default_fair_value(quote, fundamentals)
    annual = fundamentals.get("annual") or []
    latest = annual[-1] if annual else {}

    metric_used = body.metric_used or defaults.get("metric_used") or "EPS"
    base_metric: Optional[float] = None
    if metric_used == "FCF":
        base_metric = latest.get("fcf_per_share")
    else:
        base_metric = latest.get("eps")
        if (base_metric is None or base_metric <= 0) and quote.get("price") and quote.get("pe"):
            if quote["pe"] > 0:
                base_metric = quote["price"] / quote["pe"]

    if base_metric is None or base_metric <= 0:
        base_metric = defaults.get("base_metric_per_share")
        metric_used = defaults.get("metric_used") or metric_used

    result = calculate_fair_value(
        current_price=quote.get("price"),
        base_metric_per_share=base_metric,
        expected_growth_pct=body.expected_growth_pct,
        exit_multiple=body.exit_multiple,
        required_return_pct=body.required_return_pct,
        horizon_years=body.horizon_years,
        metric_used=metric_used,
    )
    result["default_growth_pct"] = defaults.get("default_growth_pct")
    result["default_exit_multiple"] = defaults.get("default_exit_multiple")
    result["default_required_return_pct"] = defaults.get("default_required_return_pct")
    return result


@router.get("/{ticker}/peers", response_model=PeersComparisonResponse)
def get_stock_peers(
    ticker: str,
    extra: Optional[str] = Query(None),
    exclude: Optional[str] = Query(None),
    refresh: bool = Query(False),
    db: Session = Depends(get_db),
):
    extra_list = [s.strip() for s in extra.split(",") if s.strip()] if extra else None
    exclude_list = [s.strip() for s in exclude.split(",") if s.strip()] if exclude else None
    try:
        return peers_service.get_peers_comparison(
            db,
            ticker,
            extra=extra_list,
            exclude=exclude_list,
            refresh=refresh,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.put("/{ticker}/peers/overrides", response_model=PeerOverridesResponse)
def put_stock_peer_override(
    ticker: str,
    body: PeerOverrideRequest,
    db: Session = Depends(get_db),
):
    try:
        return update_peer_override(db, ticker, body.peer_ticker, body.action)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/{ticker}/news", response_model=StockNewsResponse)
def get_stock_news(
    ticker: str,
    limit: int = Query(5, ge=1, le=15),
    refresh: bool = Query(False),
    db: Session = Depends(get_db),
):
    return market_data_service.get_stock_news(db, ticker, limit=limit, refresh=refresh)


@router.get("/{ticker}/score-history", response_model=ScoreHistoryResponse)
def get_stock_score_history(
    ticker: str,
    refresh: bool = Query(False),
    db: Session = Depends(get_db),
):
    sym = normalize_ticker(ticker)
    try:
        quote = market_data_service.get_quote_and_info(db, sym, refresh=refresh)
        prices: Optional[dict[str, Any]] = None
        try:
            prices = market_data_service.get_price_history(db, sym, period="MAX", refresh=refresh)
        except Exception:
            prices = None

        if quote.get("asset_type") == "ETF":
            fundamentals = {"annual": []}
            current_scores = score_etf(quote, prices or {"points": []})
        else:
            fundamentals = market_data_service.get_fundamentals(db, sym, refresh=refresh)
            sector_avg = get_cached_sector_averages(
                db, quote.get("sector"), quote.get("industry"), sym
            )
            current_scores = score_equity(quote, fundamentals, sector_averages=sector_avg)

        persist_asset_scores(db, sym, current_scores)
        return compute_score_history(db, sym, quote, fundamentals, prices, current_scores)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
