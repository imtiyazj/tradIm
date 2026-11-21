"""
Tests for order placement in /api/trade: the Alpaca payload and the live-trading
gate. Alpaca, the halal screen and the price feed are stubbed out.

    cd backend && python -m pytest tests/
"""

import os
import sys
import tempfile

# Must be set before any backend module is imported.
os.environ.setdefault("DATABASE_URL", f"sqlite:///{tempfile.mkdtemp(prefix='tradim-test-')}/test.db")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

import main
from db.models import Base, HalalStatus, User, get_engine


class _Resp:
    def __init__(self, data):
        self._data = data

    def raise_for_status(self):
        pass

    def json(self):
        return self._data


@pytest.fixture
def orders(monkeypatch):
    """Capture every order payload sent to Alpaca."""
    engine = get_engine()
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        if not db.query(User).first():
            db.add(User(email="test@example.com", clerk_id="user_test"))
            db.commit()
    sent = []

    def fake_post(url, json=None, **kwargs):
        sent.append(json)
        return _Resp({"id": str(uuid.uuid4()), "status": "accepted"})

    monkeypatch.setattr(main, "ALPACA_KEY", "test-key")
    monkeypatch.setattr(main, "ALPACA_SECRET", "test-secret")
    monkeypatch.setattr(main, "IS_PAPER", True)
    monkeypatch.setattr(main.requests, "post", fake_post)
    monkeypatch.setattr(main, "_fetch_alpaca_price", lambda symbol: 100.0)
    monkeypatch.setattr(main, "_poll_order_fill", lambda order_id: None)
    monkeypatch.setattr(
        main.halal_module, "screen_stock",
        lambda symbol, db: {"final_status": HalalStatus.COMPLIANT, "notes": ""},
    )
    return sent


def _trade(**body):
    return TestClient(main.app, base_url="http://127.0.0.1").post("/api/trade", json={"symbol": "AAPL", "qty": 3, **body})


def test_bracket_legs_are_good_till_cancelled(orders):
    r = _trade(side="buy", use_bracket=True)
    assert r.status_code == 200, r.text
    order = orders[0]
    assert order["order_class"] == "bracket"
    # "day" would cancel the stop-loss and take-profit at the close.
    assert order["time_in_force"] == "gtc"
    assert "stop_price" in order["stop_loss"]
    assert "limit_price" in order["take_profit"]


def test_sell_is_plain_market_order(orders):
    r = _trade(side="sell")
    assert r.status_code == 200, r.text
    assert "order_class" not in orders[0]


def test_live_orders_refused_unless_enabled(orders, monkeypatch):
    monkeypatch.setattr(main, "IS_PAPER", False)
    monkeypatch.setattr(main, "LIVE_TRADING_ENABLED", False)
    r = _trade(side="buy")
    assert r.status_code == 403
    assert "Live trading is disabled" in r.json()["detail"]
    assert orders == []

    monkeypatch.setattr(main, "LIVE_TRADING_ENABLED", True)
    assert _trade(side="buy").status_code == 200
