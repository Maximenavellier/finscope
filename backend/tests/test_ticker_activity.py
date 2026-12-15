from types import SimpleNamespace

import numpy as np
import pandas as pd

from app.db.models import Asset


def _mock_ticker(price: float = 150.0, currency: str = "EUR", name: str = "Acme Corp"):
    dates = pd.date_range(end="2026-11-20", periods=10, freq="B")
    hist_df = pd.DataFrame(
        {
            "Open": np.full(10, price),
            "High": np.full(10, price),
            "Low": np.full(10, price),
            "Close": np.full(10, price),
            "Volume": np.full(10, 500_000),
            "Stock Splits": np.zeros(10),
        },
        index=dates,
    )
    info = {
        "longName": name,
        "quoteType": "EQUITY",
        "currency": currency,
        "sector": "Technology",
        "currentPrice": price,
        "regularMarketPrice": price,
    }
    return SimpleNamespace(
        info=info,
        fast_info=SimpleNamespace(last_price=price, previous_close=price, currency=currency),
        history=lambda **kwargs: hist_df,
        quarterly_income_stmt=pd.DataFrame(),
        income_stmt=pd.DataFrame(),
        quarterly_balance_sheet=pd.DataFrame(),
        balance_sheet=pd.DataFrame(),
        quarterly_cashflow=pd.DataFrame(),
        cashflow=pd.DataFrame(),
        dividends=pd.Series(dtype=float),
        earnings_history=None,
        recommendations_summary=None,
    )


def test_ticker_activity_buys_reinforce_and_sells(client, monkeypatch):
    mock_eq = _mock_ticker(150.0, "EUR", "LVMH Test")
    mock_fx = SimpleNamespace(
        fast_info=SimpleNamespace(last_price=1.10),
        info={"regularMarketPrice": 1.10},
        history=lambda **kwargs: pd.DataFrame({"Close": [1.10]}),
    )

    def fake_yf_ticker(sym: str):
        if sym == "EURUSD=X":
            return mock_fx
        return mock_eq

    monkeypatch.setattr("app.services.market_data.yf.Ticker", fake_yf_ticker)

    # 1. Not in portfolio yet
    r0 = client.get("/api/portfolio/ticker/MC.PA/activity")
    assert r0.status_code == 200
    d0 = r0.json()
    assert d0["in_portfolio"] is False
    assert d0["transactions"] == []

    # 2. Initial buy
    r_create = client.post(
        "/api/portfolio/positions",
        json={
            "ticker": "MC.PA",
            "envelope": "PEA",
            "quantity": 10,
            "pru": 100.0,
            "currency": "EUR",
            "purchase_date": "2025-01-15",
        },
    )
    assert r_create.status_code == 201
    pos_id = r_create.json()["id"]

    # 3. Reinforce (second buy lot)
    r_reinf = client.post(
        f"/api/portfolio/positions/{pos_id}/reinforce",
        json={
            "quantity": 5,
            "price": 120.0,
            "currency": "EUR",
            "purchase_date": "2025-06-10",
        },
    )
    assert r_reinf.status_code == 200

    # 4. Partial sell
    r_sell = client.post(
        f"/api/portfolio/positions/{pos_id}/sell",
        json={
            "mode": "partial",
            "sell_quantity": 5,
            "sell_price": 150.0,
            "sell_currency": "EUR",
            "sale_date": "2026-02-20",
        },
    )
    assert r_sell.status_code == 200

    r_act = client.get("/api/portfolio/ticker/MC.PA/activity")
    assert r_act.status_code == 200
    act = r_act.json()
    assert act["in_portfolio"] is True
    assert act["envelopes"] == ["PEA"]
    assert act["positions_count"] == 1
    assert len(act["transactions"]) == 3
    assert [t["type"] for t in act["transactions"]] == ["buy", "buy", "sell"]
    assert [t["date"] for t in act["transactions"]] == ["2025-01-15", "2025-06-10", "2026-02-20"]
    assert act["transactions"][2]["realized_pnl_eur"] > 0

    # 5. Screener and search reflect in_portfolio=True
    r_scr = client.get("/api/screener?q=MC.PA")
    assert r_scr.status_code == 200
    scr_items = [i for i in r_scr.json()["items"] if i["ticker"] == "MC.PA"]
    if scr_items:
        assert scr_items[0]["in_portfolio"] is True

    # 6. Full sell closes position but keeps sell history on chart
    r_full = client.post(
        f"/api/portfolio/positions/{pos_id}/sell",
        json={
            "mode": "full",
            "sell_price": 160.0,
            "sell_currency": "EUR",
            "sale_date": "2026-05-01",
        },
    )
    assert r_full.status_code == 200

    r_after = client.get("/api/portfolio/ticker/MC.PA/activity")
    assert r_after.status_code == 200
    after = r_after.json()
    assert after["in_portfolio"] is False
    assert after["positions_count"] == 0
    assert len(after["transactions"]) == 2
    assert all(t["type"] == "sell" for t in after["transactions"])
