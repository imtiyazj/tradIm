"""
Tests for discovery speed-ups: no screening on the scan path, AI runs stop
screening once they have enough halal stocks, technicals ask Alpaca for real
history, and the Claude ratio prompt only gets current metrics.

    cd backend && python -m pytest tests/
"""

import os
import sys
import tempfile
import threading

os.environ.setdefault("DATABASE_URL", f"sqlite:///{tempfile.mkdtemp(prefix='tradim-test-')}/test.db")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest
from sqlalchemy.orm import Session

import claude
import discovery
import earnings
import halal_screen
import technicals
from db.models import Base, DiscoveryRun, get_engine


@pytest.fixture
def db():
    engine = get_engine()
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.query(DiscoveryRun).delete()
        session.commit()
        yield session


def _market(symbols):
    # Higher index = bigger move, so momentum order is reverse alphabetical-ish.
    return {s: {"price": 50.0 + i, "change_pct": i * 0.05, "volume": 100, "avg_volume": 100,
                "high": 0, "low": 0, "prev_close": 50.0}
            for i, s in enumerate(symbols)}


def test_scan_never_screens_on_the_request_path(db, monkeypatch):
    symbols = discovery.HALAL_UNIVERSE[:5]
    monkeypatch.setattr(discovery, "HALAL_UNIVERSE", symbols)
    monkeypatch.setattr(discovery, "_fetch_snapshot", _market)
    monkeypatch.setattr(halal_screen, "screen_stock", lambda *a, **k: pytest.fail("screened during scan"))
    started = []
    monkeypatch.setattr(discovery, "_start_warmup", lambda syms: started.append(syms))

    result = discovery.scan(db)

    assert [r["symbol"] for r in result["rows"]] == symbols
    assert all(r["halal_status"] == "unscreened" for r in result["rows"])
    assert started == [symbols]  # handed to the background warm-up instead


def test_run_stops_screening_once_it_has_enough(db, monkeypatch):
    symbols = [f"S{i:02d}" for i in range(60)]
    monkeypatch.setattr(discovery, "_fetch_snapshot", _market)
    screened = []
    lock = threading.Lock()

    def fake_screen(sym):
        with lock:
            screened.append(sym)
        return {"symbol": sym, "final_status": "compliant", "notes": ""}

    monkeypatch.setattr(discovery, "_screen", fake_screen)
    monkeypatch.setattr(earnings, "get_earnings_batch", lambda syms: {})
    monkeypatch.setattr(technicals, "get_indicators_batch", lambda syms: {})
    monkeypatch.setattr(discovery, "_fetch_news_batch", lambda syms: {})
    monkeypatch.setattr(claude, "analyse_discovery", lambda **kw: {
        "picks": [{"symbol": kw["candidates"][0]["symbol"], "signal": "buy", "confidence": 0.8, "price": 1.0}],
        "summary": "ok",
    })

    result = discovery.run_discovery(db, symbols=symbols)

    assert len(screened) == 24          # two batches of 12, not all 60
    assert result["compliant"] == discovery.AI_CANDIDATES
    pick = result["top_picks"][0]
    assert pick["symbol"] == "S59"      # highest momentum first
    assert pick["price"] == 109.0       # from market data, not the model's echo
    assert discovery.latest_run(db)["run_at"] == result["run_at"]


def test_earnings_filter_drops_stocks_reporting_soon(db, monkeypatch):
    monkeypatch.setattr(discovery, "_fetch_snapshot", _market)
    monkeypatch.setattr(discovery, "_screen", lambda s: {"symbol": s, "final_status": "compliant"})
    monkeypatch.setattr(earnings, "get_earnings_batch",
                        lambda syms: {s: {"days_until": 2 if s == "AAA" else 30} for s in syms})
    monkeypatch.setattr(technicals, "get_indicators_batch", lambda syms: {})
    monkeypatch.setattr(discovery, "_fetch_news_batch", lambda syms: {})
    seen = {}
    monkeypatch.setattr(claude, "analyse_discovery",
                        lambda **kw: seen.update(kw) or {"picks": [], "summary": ""})

    discovery.run_discovery(db, symbols=["AAA", "BBB"], exclude_earnings_days=5)

    assert [c["symbol"] for c in seen["candidates"]] == ["BBB"]


def test_technicals_request_history_not_just_today(monkeypatch):
    calls = []

    class Resp:
        def raise_for_status(self): pass
        def json(self):
            closes = [100 + (i % 7) for i in range(80)]
            return {"bars": {"AAPL": [{"c": c} for c in closes]}, "next_page_token": None}

    def fake_get(url, params=None, **kw):
        calls.append(params)
        return Resp()

    monkeypatch.setattr(technicals, "ALPACA_KEY", "k")
    monkeypatch.setattr(technicals, "ALPACA_SECRET", "s")
    monkeypatch.setattr(technicals.httpx, "get", fake_get)
    technicals._CACHE.clear()

    result = technicals.get_indicators_batch(["AAPL"])

    assert "start" in calls[0]          # without it Alpaca returns only today's bar
    assert set(result["AAPL"]) >= {"rsi", "macd_trend", "verdict"}


def test_ratio_prompt_gets_current_metrics_only(monkeypatch):
    class Resp:
        def __init__(self, data): self._data = data; self.text = "{}"
        def raise_for_status(self): pass
        def json(self): return self._data

    class Client:
        def __init__(self, **kw): pass
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def get(self, path, headers=None):
            if "profile2" in path:
                return Resp({"name": "Apple", "finnhubIndustry": "Technology"})
            return Resp({"metric": {"totalDebt/totalEquityQuarterly": 1.5},
                         "series": {"annual": {"eps": [{"v": 1}] * 5000}}})

    monkeypatch.setattr(halal_screen.httpx, "Client", Client)
    financials = halal_screen._finnhub_financials("AAPL")

    assert financials["metrics"] == {"totalDebt/totalEquityQuarterly": 1.5}
    assert financials["profile"]["finnhubIndustry"] == "Technology"
