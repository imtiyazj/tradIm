"""
main.py — FastAPI backend entry point.
"""

import sys
import os

# Ensure the app root is always on the Python path
# This fixes Railway's module resolution regardless of how uvicorn is invoked
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import logging
import math
import time
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Optional

import requests
from fastapi import FastAPI, Depends, HTTPException, Request, status
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, field_validator
from sqlalchemy.orm import Session, sessionmaker

from db.models import (
    get_engine, create_tables,
    WatchlistItem, Signal, DailyReport, Trade,
    HalalStatus,
)
import halal_screen as halal_module
import claude as claude_module
import risk as risk_module
import auth as auth_module

ALPACA_DATA_URL = "https://data.alpaca.markets"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

# ── Config ─────────────────────────────────────────────────────────────────────

ALPACA_KEY      = os.environ.get("ALPACA_KEY", "")
ALPACA_SECRET   = os.environ.get("ALPACA_SECRET", "")
ALPACA_BASE_URL = os.environ.get("ALPACA_BASE_URL", "https://paper-api.alpaca.markets")
IS_PAPER        = "paper" in ALPACA_BASE_URL
# Real-money orders are refused unless this is explicitly "true" — pointing
# ALPACA_BASE_URL at the live API alone only enables viewing the live account.
LIVE_TRADING_ENABLED = os.environ.get("LIVE_TRADING_ENABLED", "").lower() == "true"
RAILWAY_ENV     = os.environ.get("RAILWAY_ENVIRONMENT_NAME", "local")

ALLOWED_ORIGINS = os.environ.get(
    "ALLOWED_ORIGINS",
    "http://localhost:3000"
).split(",")


# ── Database ────────────────────────────────────────────────────────────────────

engine = get_engine()
SessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# ── App lifecycle ───────────────────────────────────────────────────────────────

@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("Starting Halal Trader API...")
    if not auth_module.auth_enabled():
        logger.critical(
            "CLERK_ISSUER is not set — API AUTHENTICATION IS DISABLED. "
            "Anyone who can reach this server can place trades. "
            "Set CLERK_ISSUER to your Clerk Frontend API URL before deploying."
        )
    create_tables()
    logger.info("Database tables ready.")

    # Start the background scheduler (cron jobs)
    from apscheduler.schedulers.background import BackgroundScheduler
    from apscheduler.triggers.cron import CronTrigger
    from scheduler.jobs import (
        morning_job, weekly_refresh_halal_cache,
        reconcile_trade_fills, signal_performance_job,
        quarterly_compliance_job, purification_sync_job,
    )

    scheduler = BackgroundScheduler(timezone="America/New_York")
    scheduler.add_job(
        morning_job,
        trigger=CronTrigger(day_of_week="mon-fri", hour=8, minute=0, timezone="America/New_York"),
        id="morning_job",
        name="Daily morning analysis",
        max_instances=1,
        coalesce=True,
        misfire_grace_time=300,
    )
    scheduler.add_job(
        weekly_refresh_halal_cache,
        trigger=CronTrigger(day_of_week="sun", hour=6, minute=0, timezone="America/New_York"),
        id="halal_cache_refresh",
        name="Weekly halal cache refresh",
        max_instances=1,
        coalesce=True,
    )
    scheduler.add_job(
        reconcile_trade_fills,
        trigger=CronTrigger(day_of_week="mon-fri", hour=16, minute=45, timezone="America/New_York"),
        id="trade_reconcile",
        name="Reconcile trade fills",
        max_instances=1,
        coalesce=True,
    )
    scheduler.add_job(
        signal_performance_job,
        trigger=CronTrigger(day_of_week="mon-fri", hour=17, minute=30, timezone="America/New_York"),
        id="signal_performance",
        name="Signal forward-return update",
        max_instances=1,
        coalesce=True,
    )
    # No-op once the quarter is reviewed; days 2–7 are retries.
    scheduler.add_job(
        quarterly_compliance_job,
        trigger=CronTrigger(month="3,6,9,12", day="1-7", hour=7, minute=0, timezone="America/New_York"),
        id="quarterly_compliance",
        name="Quarterly compliance review",
        max_instances=1,
        coalesce=True,
    )
    scheduler.add_job(
        purification_sync_job,
        trigger=CronTrigger(day_of_week="sat", hour=7, minute=0, timezone="America/New_York"),
        id="purification_sync",
        name="Purification dividend sync",
        max_instances=1,
        coalesce=True,
    )
    scheduler.start()
    logger.info("Background scheduler started.")
    for job in scheduler.get_jobs():
        logger.info(f"  Scheduled: {job.name} — next run: {job.next_run_time}")

    yield

    scheduler.shutdown(wait=False)
    logger.info("Halal Trader API shutting down.")


# ── App ──────────────────────────────────────────────────────────────────────

app = FastAPI(
    title="Halal Trader API",
    version="0.1.0",
    description="AI-powered halal stock research and passive trading backend.",
    lifespan=lifespan,
    docs_url="/docs",
    redoc_url=None,
)

# NOTE: middleware order matters — the LAST middleware added runs FIRST.
# Auth is added before CORS so CORS ends up outermost: preflights and 401s
# still get proper CORS headers in the browser.
app.add_middleware(auth_module.ClerkAuthMiddleware)

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "DELETE", "PATCH"],
    allow_headers=["*"],
)


# ── Pydantic schemas ──────────────────────────────────────────────────────────

class UserSyncRequest(BaseModel):
    clerk_id: str
    email: str


class WatchlistAddRequest(BaseModel):
    symbol: str
    notes: Optional[str] = None

    @field_validator("symbol")
    @classmethod
    def symbol_upper(cls, v: str) -> str:
        return v.upper().strip()


class HealthResponse(BaseModel):
    status: str
    timestamp: str
    alpaca_mode: str
    environment: str
    live_trading_enabled: bool


# ── Routes ────────────────────────────────────────────────────────────────────

@app.get("/health", response_model=HealthResponse, tags=["system"])
def health_check():
    return {
        "status":      "ok",
        "timestamp":   datetime.now(timezone.utc).isoformat(),
        "alpaca_mode": "paper" if IS_PAPER else "live",
        "environment": RAILWAY_ENV,
        "live_trading_enabled": IS_PAPER or LIVE_TRADING_ENABLED,
    }


# ── Auth / user sync ─────────────────────────────────────────────────────────

@app.post("/api/auth/sync", tags=["system"])
def sync_user(body: UserSyncRequest, request: Request, db: Session = Depends(get_db)):
    """
    Called by the frontend after Clerk sign-in to ensure a matching User row
    exists in the database. Safe to call multiple times (upsert behaviour).

    The clerk_id is bound to the VERIFIED token subject — a client cannot
    sync as someone else by sending a different id in the body.
    """
    from db.models import User

    claims = getattr(request.state, "clerk", None)
    if claims is not None and body.clerk_id != claims.get("sub"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="clerk_id does not match the authenticated session.",
        )

    user = db.query(User).filter(User.clerk_id == body.clerk_id).first()
    created = False
    if not user:
        user = User(email=body.email, clerk_id=body.clerk_id)
        db.add(user)
        db.commit()
        db.refresh(user)
        created = True
        logger.info(f"Created new user: {body.email}")
    return {"id": str(user.id), "email": user.email, "created": created}


# ── Watchlist ─────────────────────────────────────────────────────────────────

@app.get("/api/watchlist", tags=["watchlist"])
def get_watchlist(db: Session = Depends(get_db)):
    items = db.query(WatchlistItem).filter(WatchlistItem.is_active == True).all()
    return [
        {
            "id":       str(item.id),
            "symbol":   item.symbol,
            "notes":    item.notes,
            "added_at": item.added_at.isoformat(),
        }
        for item in items
    ]


@app.post("/api/watchlist", status_code=status.HTTP_201_CREATED, tags=["watchlist"])
def add_to_watchlist(
    body: WatchlistAddRequest,
    db:   Session = Depends(get_db),
):
    existing = (
        db.query(WatchlistItem)
        .filter(
            WatchlistItem.symbol    == body.symbol,
            WatchlistItem.is_active == True,
        )
        .first()
    )
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"{body.symbol} is already on your watchlist.",
        )

    screen = halal_module.screen_stock(body.symbol, db)
    if screen["final_status"] == HalalStatus.NON_COMPLIANT:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"{body.symbol} is not Shariah-compliant. "
                   f"Reason: {screen.get('notes', 'Non-compliant per Zoya screen')}",
        )

    item = WatchlistItem(
        symbol  = body.symbol,
        notes   = body.notes,
        user_id = _get_default_user_id(db),
    )
    db.add(item)
    db.commit()
    db.refresh(item)

    return {
        "id":           str(item.id),
        "symbol":       item.symbol,
        "halal_status": str(screen["final_status"]),
        "notes":        item.notes,
        "added_at":     item.added_at.isoformat(),
    }


@app.delete("/api/watchlist/{symbol}", tags=["watchlist"])
def remove_from_watchlist(symbol: str, db: Session = Depends(get_db)):
    item = (
        db.query(WatchlistItem)
        .filter(
            WatchlistItem.symbol    == symbol.upper(),
            WatchlistItem.is_active == True,
        )
        .first()
    )
    if not item:
        raise HTTPException(status_code=404, detail=f"{symbol} not found in watchlist.")
    item.is_active = False
    db.commit()
    return {"message": f"{symbol} removed from watchlist."}


# ── Halal screening ───────────────────────────────────────────────────────────

@app.get("/api/screen/{symbol}", tags=["halal"])
def screen_symbol(
    symbol:        str,
    force_refresh: bool = False,
    db:            Session = Depends(get_db),
):
    return halal_module.screen_stock(symbol.upper(), db, force_refresh=force_refresh)


@app.delete("/api/screen/cache", tags=["halal"])
def clear_halal_cache(status_filter: str = "doubtful,unknown", db: Session = Depends(get_db)):
    """
    Delete cached halal screen results for DOUBTFUL/UNKNOWN stocks so they get re-screened.
    Useful after fixing screening logic. Pass status_filter=all to wipe everything.
    """
    from db.models import HalalScreenResult
    statuses = [s.strip().upper() for s in status_filter.split(",")]
    query = db.query(HalalScreenResult)
    if "ALL" not in statuses:
        query = query.filter(
            HalalScreenResult.final_status.in_(statuses)
        )
    deleted = query.delete(synchronize_session=False)
    db.commit()
    logger.info(f"Cleared {deleted} halal cache entries (filter: {status_filter})")
    return {"deleted": deleted, "filter": status_filter}


# ── Signals ───────────────────────────────────────────────────────────────────

@app.get("/api/signals", tags=["signals"])
def get_signals(days: int = 7, db: Session = Depends(get_db)):
    from datetime import timedelta
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    signals = (
        db.query(Signal)
        .filter(Signal.triggered_at >= cutoff)
        .order_by(Signal.triggered_at.desc())
        .limit(100)
        .all()
    )
    return [
        {
            "id":           str(s.id),
            "symbol":       s.symbol,
            "type":         s.signal_type,
            "confidence":   float(s.confidence) if s.confidence else None,
            "reasoning":    s.reasoning,
            "price_at":     float(s.price_at) if s.price_at else None,
            "triggered_at": s.triggered_at.isoformat(),
            "acted_on":     s.acted_on,
        }
        for s in signals
    ]


# ── Portfolio ──────────────────────────────────────────────────────────────────

@app.get("/api/portfolio", tags=["portfolio"])
def get_portfolio():
    try:
        resp = requests.get(
            f"{ALPACA_BASE_URL}/v2/positions",
            headers={
                "APCA-API-KEY-ID":     ALPACA_KEY,
                "APCA-API-SECRET-KEY": ALPACA_SECRET,
            },
            timeout=10,
        )
        resp.raise_for_status()
        return {
            "positions":   resp.json(),
            "count":       len(resp.json()),
            "alpaca_mode": "paper" if "paper" in ALPACA_BASE_URL else "live",
        }
    except Exception as e:
        logger.error(f"Failed to fetch Alpaca positions: {e}")
        raise HTTPException(status_code=503, detail="Could not reach Alpaca API.")


# ── Daily reports ─────────────────────────────────────────────────────────────

@app.get("/api/reports", tags=["reports"])
def list_reports(limit: int = 30, db: Session = Depends(get_db)):
    reports = (
        db.query(DailyReport)
        .order_by(DailyReport.report_date.desc())
        .limit(limit)
        .all()
    )
    return [_report_to_dict(r) for r in reports]


@app.get("/api/reports/{report_date}", tags=["reports"])
def get_report(report_date: str, db: Session = Depends(get_db)):
    try:
        target = datetime.strptime(report_date, "%Y-%m-%d").date()
    except ValueError:
        raise HTTPException(status_code=400, detail="Date must be YYYY-MM-DD format.")
    report = (
        db.query(DailyReport)
        .filter(DailyReport.report_date >= datetime(target.year, target.month, target.day))
        .order_by(DailyReport.report_date)
        .first()
    )
    if not report:
        raise HTTPException(status_code=404, detail=f"No report found for {report_date}.")
    return _report_to_dict(report)


def _report_to_dict(r: DailyReport) -> dict:
    return {
        "id":              str(r.id),
        "report_date":     r.report_date.strftime("%Y-%m-%d"),
        "stocks_screened": r.stocks_screened,
        "halal_passed":    r.halal_passed,
        "signals_fired":   r.signals_fired,
        "trades_executed": r.trades_executed,
        "alerts_sent":     r.alerts_sent,
        "summary":         r.summary,
    }


# ── Tax ───────────────────────────────────────────────────────────────────────

@app.get("/api/tax/summary", tags=["tax"])
def get_tax_summary(year: int = datetime.now().year, db: Session = Depends(get_db)):
    year_start = datetime(year, 1, 1, tzinfo=timezone.utc)
    year_end   = datetime(year, 12, 31, 23, 59, 59, tzinfo=timezone.utc)
    trades = (
        db.query(Trade)
        .filter(Trade.traded_at >= year_start, Trade.traded_at <= year_end)
        .order_by(Trade.traded_at)
        .all()
    )
    trades_data = [
        {
            "symbol":      t.symbol,
            "side":        str(t.side),
            "quantity":    float(t.quantity),
            "price":       float(t.price),
            "total_value": float(t.total_value),
            "traded_at":   t.traded_at.isoformat(),
        }
        for t in trades
    ]
    try:
        resp = requests.get(
            f"{ALPACA_BASE_URL}/v2/positions",
            headers={
                "APCA-API-KEY-ID":     ALPACA_KEY,
                "APCA-API-SECRET-KEY": ALPACA_SECRET,
            },
            timeout=10,
        )
        current_positions = resp.json() if resp.ok else []
    except Exception:
        current_positions = []

    summary = claude_module.generate_tax_summary(trades_data, current_positions, year)
    return {"year": year, "trade_count": len(trades_data), "summary": summary}


# ── Manual scheduler trigger ──────────────────────────────────────────────────

@app.post("/api/scheduler/run", tags=["system"])
def trigger_morning_job(force: bool = True):
    """
    Manually trigger the morning job. Defaults to force=True so the
    dashboard button re-runs analysis even if the scheduled 08:00 run
    already produced a report today.
    """
    import threading
    from scheduler.jobs import morning_job

    thread = threading.Thread(target=morning_job, kwargs={"force": force}, daemon=True)
    thread.start()
    return {"message": "Morning job triggered. Check Telegram for updates."}


# ── Discovery ─────────────────────────────────────────────────────────────────

@app.get("/api/discover", tags=["discovery"])
def discover_stocks(
    top_n:     int  = 10,
    min_price: float = 10.0,
    db:        Session = Depends(get_db),
):
    """
    Run the halal stock discovery engine.
    Scans ~100 pre-screened halal-friendly stocks, ranks by momentum + Claude analysis.
    Results are cached for 1 hour to avoid excessive API costs.
    """
    import redis as redis_lib
    import json as json_lib

    REDIS_URL = os.environ.get("REDIS_URL", "")
    cache_key = f"discovery:top{top_n}:min{min_price}"

    # Try cache first (1 hour TTL)
    if REDIS_URL:
        try:
            r = redis_lib.from_url(REDIS_URL)
            cached = r.get(cache_key)
            if cached:
                logger.info("Discovery cache hit")
                return json_lib.loads(cached)
        except Exception as e:
            logger.warning(f"Redis cache miss: {e}")

    # Run fresh discovery
    import discovery as discovery_module
    result = discovery_module.run_discovery(db=db, top_n=top_n, min_price=min_price)

    # Cache for 1 hour
    if REDIS_URL:
        try:
            r = redis_lib.from_url(REDIS_URL)
            r.setex(cache_key, 3600, json_lib.dumps(result, default=str))
        except Exception as e:
            logger.warning(f"Redis cache set failed: {e}")

    return result


@app.post("/api/discover/refresh", tags=["discovery"])
def refresh_discovery(
    top_n:     int   = 10,
    min_price: float = 10.0,
    db:        Session = Depends(get_db),
):
    """Force refresh discovery — bypasses cache."""
    import discovery as discovery_module
    return discovery_module.run_discovery(db=db, top_n=top_n, min_price=min_price)


# ── Account ───────────────────────────────────────────────────────────────────

@app.get("/api/account", tags=["trading"])
def get_account():
    """Fetch Alpaca account info — portfolio value, cash, buying power, equity."""
    if not ALPACA_KEY or not ALPACA_SECRET:
        raise HTTPException(status_code=503, detail="Alpaca credentials not configured")
    try:
        resp = requests.get(
            f"{ALPACA_BASE_URL}/v2/account",
            headers={
                "APCA-API-KEY-ID":     ALPACA_KEY,
                "APCA-API-SECRET-KEY": ALPACA_SECRET,
            },
            timeout=10,
        )
        resp.raise_for_status()
        acct = resp.json()
        return {
            "portfolio_value": float(acct.get("portfolio_value") or acct.get("equity") or 0),
            "cash":            float(acct.get("cash", 0)),
            "buying_power":    float(acct.get("buying_power", 0)),
            "equity":          float(acct.get("equity", 0)),
            "last_equity":     float(acct.get("last_equity", 0)),
            "paper":           IS_PAPER,
        }
    except requests.HTTPError as e:
        detail = e.response.text if e.response else str(e)
        logger.error(f"Alpaca account fetch failed: {detail}")
        raise HTTPException(status_code=502, detail=f"Alpaca error: {detail}")
    except Exception as e:
        logger.error(f"Account fetch error: {e}")
        raise HTTPException(status_code=503, detail="Could not reach Alpaca API.")


def _fetch_alpaca_price(symbol: str) -> float:
    """Fetch the latest trade price for a symbol via Alpaca market data."""
    resp = requests.get(
        f"{ALPACA_DATA_URL}/v2/stocks/{symbol}/snapshot",
        params={"feed": "iex"},
        headers={
            "APCA-API-KEY-ID":     ALPACA_KEY,
            "APCA-API-SECRET-KEY": ALPACA_SECRET,
        },
        timeout=10,
    )
    resp.raise_for_status()
    data = resp.json()
    # latestTrade.p is the most reliable price field from the snapshot
    price = (
        data.get("latestTrade", {}).get("p")
        or data.get("latestQuote", {}).get("ap")
        or data.get("minuteBar", {}).get("c")
        or 0
    )
    return float(price)


def _poll_order_fill(order_id: str, attempts: int = 5, delay: float = 0.8) -> dict:
    """
    Poll Alpaca for an order's fill after submission. Market orders during
    trading hours usually fill in under a second; orders placed outside
    hours stay 'accepted' until the next open — those keep price=0 in the
    Trade table and are corrected by the reconcile job after the close.

    Returns the latest order dict (may still be unfilled).
    """
    order: dict = {}
    for _ in range(attempts):
        time.sleep(delay)
        try:
            resp = requests.get(
                f"{ALPACA_BASE_URL}/v2/orders/{order_id}",
                headers={
                    "APCA-API-KEY-ID":     ALPACA_KEY,
                    "APCA-API-SECRET-KEY": ALPACA_SECRET,
                },
                timeout=10,
            )
            resp.raise_for_status()
            order = resp.json()
            if order.get("filled_avg_price"):
                return order
        except Exception as e:
            logger.warning(f"Order fill poll failed for {order_id}: {e}")
    return order


# ── Paper trading ─────────────────────────────────────────────────────────────

class TradeRequest(BaseModel):
    symbol: str
    qty: float
    side: str  # "buy" | "sell"
    confidence: Optional[float] = None
    auto_size:  bool = False  # if True, calculate qty from portfolio value using risk.py
    use_bracket: bool = True  # if True, place bracket order with stop-loss + take-profit

    @field_validator("symbol")
    @classmethod
    def symbol_upper(cls, v: str) -> str:
        return v.upper().strip()

    @field_validator("side")
    @classmethod
    def side_lower(cls, v: str) -> str:
        v = v.lower()
        if v not in ("buy", "sell"):
            raise ValueError("side must be 'buy' or 'sell'")
        return v

    @field_validator("qty")
    @classmethod
    def qty_positive(cls, v: float) -> float:
        if v <= 0:
            raise ValueError("qty must be positive")
        return v


@app.post("/api/trade", tags=["trading"])
def place_trade(req: TradeRequest, db: Session = Depends(get_db)):
    """
    Place a paper (or live) market order via Alpaca.
    Supports auto-sizing by confidence and bracket orders with stop-loss + take-profit.

    Buys are halal-gated: NON_COMPLIANT symbols are refused outright.
    Sells are never blocked (divesting a non-compliant holding must always work).
    """
    if not ALPACA_KEY or not ALPACA_SECRET:
        raise HTTPException(status_code=503, detail="Alpaca credentials not configured")
    if not IS_PAPER and not LIVE_TRADING_ENABLED:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Live trading is disabled. Set LIVE_TRADING_ENABLED=true on the "
                   "backend to place real-money orders.",
        )

    qty           = req.qty
    current_price = 0.0
    portfolio_pct = None
    sl_price      = None
    tp_price      = None
    use_bracket   = req.use_bracket
    is_paper      = "paper" in ALPACA_BASE_URL
    warnings: list[str] = []

    # ── Halal gate (buys only) ────────────────────────────────────────────────
    # screen_stock is cache-backed, so this is normally instant.
    halal_status = HalalStatus.UNKNOWN
    try:
        screen = halal_module.screen_stock(req.symbol, db)
        halal_status = screen.get("final_status") or HalalStatus.UNKNOWN
    except Exception as e:
        logger.warning(f"Halal screen failed for {req.symbol} during trade: {e}")

    if req.side == "buy":
        if halal_status == HalalStatus.NON_COMPLIANT:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"{req.symbol} is not Shariah-compliant — buy refused. "
                       f"Reason: {screen.get('notes', 'failed Shariah screening')}",
            )
        if halal_status in (HalalStatus.DOUBTFUL, HalalStatus.UNKNOWN):
            warnings.append(
                f"Halal status of {req.symbol} is {halal_status.value} — "
                f"verify before holding long-term."
            )

    try:
        # ── Auto-sizing ──────────────────────────────────────────────────────
        if req.auto_size and req.confidence is not None:
            # Fetch portfolio value
            acct_resp = requests.get(
                f"{ALPACA_BASE_URL}/v2/account",
                headers={
                    "APCA-API-KEY-ID":     ALPACA_KEY,
                    "APCA-API-SECRET-KEY": ALPACA_SECRET,
                },
                timeout=10,
            )
            acct_resp.raise_for_status()
            acct         = acct_resp.json()
            portfolio_val = float(acct.get("portfolio_value") or acct.get("equity") or 0)

            # Fetch current price
            current_price = _fetch_alpaca_price(req.symbol)
            if current_price <= 0:
                raise HTTPException(status_code=422, detail=f"Could not fetch price for {req.symbol}")

            qty           = risk_module.position_size_shares(req.confidence, portfolio_val, current_price)
            portfolio_pct = risk_module._portfolio_pct(req.confidence) * 100
            if qty <= 0:
                raise HTTPException(
                    status_code=422,
                    detail=f"Confidence {req.confidence:.0%} is below minimum {risk_module.MIN_CONFIDENCE:.0%} — trade skipped.",
                )

        # ── Fetch price for bracket order (if not already fetched) ───────────
        if use_bracket and req.side == "buy" and current_price <= 0:
            try:
                current_price = _fetch_alpaca_price(req.symbol)
            except Exception as e:
                logger.warning(f"Could not fetch price for bracket; falling back to market-only: {e}")

        # Bracket only possible with a price for the stop/limit legs
        if use_bracket and req.side == "buy" and current_price <= 0:
            use_bracket = False
            warnings.append(
                "Could not fetch a live price — placed as a simple market "
                "order without stop-loss/take-profit."
            )

        # ── Bracket orders require whole shares on Alpaca ─────────────────────
        # Fractional quantities are only accepted on simple orders, so round
        # down; if that leaves less than 1 share, drop the bracket instead of
        # dropping the trade.
        if use_bracket and req.side == "buy":
            whole_qty = math.floor(qty)
            if whole_qty >= 1:
                if whole_qty != qty:
                    warnings.append(
                        f"Quantity rounded down {qty} → {whole_qty} shares "
                        f"(Alpaca bracket orders require whole shares)."
                    )
                qty = float(whole_qty)
            else:
                use_bracket = False
                warnings.append(
                    "Position sizes to less than 1 share — placed as a simple "
                    "fractional order without stop-loss/take-profit."
                )

        # ── Build order payload ──────────────────────────────────────────────
        if use_bracket and req.side == "buy":
            sl_price = risk_module.stop_loss_price(current_price)
            tp_price = risk_module.take_profit_price(current_price)
            payload = {
                "symbol":        req.symbol,
                "qty":           str(qty),
                "side":          "buy",
                "type":          "market",
                # The stop-loss / take-profit legs inherit this. "day" would
                # cancel them at the close, leaving the position unprotected.
                "time_in_force": "gtc",
                "order_class":   "bracket",
                "stop_loss":     {"stop_price": str(sl_price)},
                "take_profit":   {"limit_price": str(tp_price)},
            }
        else:
            sl_price = None
            tp_price = None
            payload = {
                "symbol":        req.symbol,
                "qty":           str(qty),
                "side":          req.side,
                "type":          "market",
                "time_in_force": "day",
            }

        resp = requests.post(
            f"{ALPACA_BASE_URL}/v2/orders",
            json=payload,
            headers={
                "APCA-API-KEY-ID":     ALPACA_KEY,
                "APCA-API-SECRET-KEY": ALPACA_SECRET,
            },
            timeout=10,
        )
        resp.raise_for_status()
        order = resp.json()
        logger.info(f"Order placed: {req.side} {qty} {req.symbol} id={order.get('id')} bracket={use_bracket and req.side == 'buy'}")

        # ── Wait briefly for the fill so we log the real execution price ─────
        # Market orders during trading hours fill almost instantly. If the
        # order doesn't fill (e.g. placed outside market hours), we record
        # price=0 and the reconcile job fixes it after the close — never
        # log a guessed price as if it were the actual fill.
        filled = _poll_order_fill(order.get("id")) or order
        filled_price = float(filled.get("filled_avg_price") or 0)
        filled_qty   = float(filled.get("filled_qty") or 0) or qty
        fill_pending = filled_price <= 0
        if fill_pending:
            warnings.append(
                "Order not filled yet (market likely closed) — fill price "
                "will be recorded by the end-of-day reconcile job."
            )

        # Log to Trade table
        from db.models import Trade, TradeSide
        user_id = _get_default_user_id(db)
        trade = Trade(
            user_id         = user_id,
            alpaca_order_id = order.get("id"),
            symbol          = req.symbol,
            side            = TradeSide.BUY if req.side == "buy" else TradeSide.SELL,
            quantity        = filled_qty,
            price           = filled_price,
            total_value     = filled_price * filled_qty,
            halal_status    = halal_status,
            is_paper        = is_paper,
            traded_at       = datetime.now(timezone.utc),
        )
        db.add(trade)
        db.commit()

        return {
            "ok":              True,
            "order_id":        order.get("id"),
            "symbol":          req.symbol,
            "side":            req.side,
            "qty":             filled_qty,
            "status":          filled.get("status", order.get("status")),
            "filled_price":    filled_price if not fill_pending else None,
            "fill_pending":    fill_pending,
            "halal_status":    halal_status.value if hasattr(halal_status, "value") else str(halal_status),
            "stop_loss_price": sl_price,
            "take_profit_price": tp_price,
            "portfolio_pct":   portfolio_pct,
            "warnings":        warnings,
            "paper":           is_paper,
        }
    except HTTPException:
        raise
    except requests.HTTPError as e:
        detail = e.response.text if e.response else str(e)
        logger.error(f"Alpaca order failed: {detail}")
        raise HTTPException(status_code=502, detail=f"Alpaca error: {detail}")
    except Exception as e:
        logger.error(f"Trade placement error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/trade/size", tags=["trading"])
def get_trade_size(symbol: str, confidence: float):
    """
    Calculate position size for a symbol + confidence score.
    Fetches live account value and current price from Alpaca.
    Returns a full risk sizing summary.
    """
    if not ALPACA_KEY or not ALPACA_SECRET:
        raise HTTPException(status_code=503, detail="Alpaca credentials not configured")
    try:
        # Fetch portfolio value
        acct_resp = requests.get(
            f"{ALPACA_BASE_URL}/v2/account",
            headers={
                "APCA-API-KEY-ID":     ALPACA_KEY,
                "APCA-API-SECRET-KEY": ALPACA_SECRET,
            },
            timeout=10,
        )
        acct_resp.raise_for_status()
        acct          = acct_resp.json()
        portfolio_val = float(acct.get("portfolio_value") or acct.get("equity") or 0)

        # Fetch current price
        current_price = _fetch_alpaca_price(symbol.upper())
        if current_price <= 0:
            raise HTTPException(status_code=422, detail=f"Could not fetch price for {symbol}")

        summary = risk_module.size_summary(confidence, portfolio_val, current_price)
        summary["symbol"]          = symbol.upper()
        summary["price"]           = round(current_price, 2)
        summary["portfolio_value"] = round(portfolio_val, 2)
        summary["paper"]           = "paper" in ALPACA_BASE_URL
        return summary
    except HTTPException:
        raise
    except requests.HTTPError as e:
        detail = e.response.text if e.response else str(e)
        logger.error(f"Trade size fetch failed: {detail}")
        raise HTTPException(status_code=502, detail=f"Alpaca error: {detail}")
    except Exception as e:
        logger.error(f"Trade size error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/trades/reconcile", tags=["trading"])
def reconcile_trades():
    """
    Re-fetch fill data from Alpaca for recent trades that were logged before
    their orders filled (price=0). Runs automatically after the close; this
    endpoint triggers it manually.
    """
    from scheduler.jobs import reconcile_trade_fills
    result = reconcile_trade_fills()
    return result


# ── Signal performance ────────────────────────────────────────────────────────

@app.get("/api/performance/summary", tags=["performance"])
def get_performance_summary(db: Session = Depends(get_db)):
    """
    Hit-rates, average forward returns, and alpha vs SPUS — grouped by
    signal type and confidence bucket. The honest answer to "do the
    signals actually work?"
    """
    import performance as performance_module
    return performance_module.performance_summary(db)


@app.get("/api/performance/signals", tags=["performance"])
def get_performance_signals(limit: int = 50, db: Session = Depends(get_db)):
    """Most recent tracked signals with their measured forward returns."""
    import performance as performance_module
    return performance_module.recent_performance(db, limit=limit)


@app.post("/api/performance/update", tags=["performance"])
def trigger_performance_update(db: Session = Depends(get_db)):
    """Manually run the forward-return update (normally nightly at 17:30 ET)."""
    import performance as performance_module
    return performance_module.update_signal_performance(db)


# ── Compliance review + purification ──────────────────────────────────────────

class PurificationPaidRequest(BaseModel):
    is_paid: bool


@app.get("/api/compliance/latest", tags=["compliance"])
def get_latest_compliance_review(db: Session = Depends(get_db)):
    """
    The most recent quarterly compliance review: every symbol checked, plus
    the holdings that need action. `review` is null until the first run.
    """
    import compliance as compliance_module
    return {
        "review":  compliance_module.latest_review(db),
        "changes": compliance_module.recent_changes(db, limit=50),
    }


@app.post("/api/compliance/run", tags=["compliance"])
def trigger_compliance_review():
    """
    Manually run the compliance review now (normally quarterly). Runs in the
    background — it force-refreshes every holding's screen, which is slow.
    """
    import threading
    from scheduler.jobs import quarterly_compliance_job

    thread = threading.Thread(target=quarterly_compliance_job, kwargs={"force": True}, daemon=True)
    thread.start()
    return {"message": "Compliance review started. Results appear here and on Telegram in a minute or two."}


@app.get("/api/purification", tags=["compliance"])
def get_purification(db: Session = Depends(get_db)):
    """Purification ledger: dividends received, amount to donate, amount paid."""
    import compliance as compliance_module
    return compliance_module.purification_summary(db)


@app.post("/api/purification/sync", tags=["compliance"])
def sync_purification(db: Session = Depends(get_db)):
    """Pull new dividends from Alpaca into the ledger (normally weekly)."""
    import compliance as compliance_module
    result = compliance_module.sync_dividends(db, _get_default_user_id(db))
    if result.get("error"):
        raise HTTPException(status_code=503, detail=result["error"])
    return result


@app.post("/api/purification/mark-all-paid", tags=["compliance"])
def mark_all_purification_paid(db: Session = Depends(get_db)):
    """Mark every outstanding entry as donated."""
    import compliance as compliance_module
    return compliance_module.mark_all_paid(db)


@app.patch("/api/purification/{entry_id}", tags=["compliance"])
def set_purification_paid(entry_id: str, body: PurificationPaidRequest, db: Session = Depends(get_db)):
    """Mark one ledger entry as donated, or undo it."""
    import compliance as compliance_module
    entry = compliance_module.set_entry_paid(db, entry_id, body.is_paid)
    if entry is None:
        raise HTTPException(status_code=404, detail="Purification entry not found.")
    return entry


# ── Technicals + Earnings ─────────────────────────────────────────────────────

@app.get("/api/technicals/{symbol}", tags=["data"])
def get_technicals(symbol: str):
    import technicals as t
    data = t.get_indicators(symbol.upper())
    if not data:
        raise HTTPException(status_code=404, detail=f"No technical data for {symbol}")
    return data


@app.get("/api/earnings/{symbol}", tags=["data"])
def get_earnings(symbol: str):
    import earnings as e
    days = e.days_until_earnings(symbol.upper())
    next_e = e.get_next_earnings(symbol.upper())
    return {
        "days_until": days,
        "next_date":  next_e["date"] if next_e else None,
        "imminent":   days is not None and days <= 3,
    }


# ── Utility ───────────────────────────────────────────────────────────────────

def _get_default_user_id(db: Session):
    from db.models import User
    user = db.query(User).first()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="No user found. Please complete onboarding.",
        )
    return user.id
