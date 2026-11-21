"""
discovery.py — Halal stock discovery.

Two speeds:
  scan()           instant: price, move and volume for the whole universe
                   (one Alpaca call) with each stock's cached halal status.
                   Sorting and filtering happen in the dashboard.
  run_discovery()  on demand: screens the chosen stocks in momentum order
                   until it has 20 halal ones, gathers news, technicals and
                   earnings dates for those, and has Claude rank them. The
                   last run is stored so the tab shows it immediately.

Stocks the scan finds unscreened are screened in a background thread, so
the cache stays warm and AI runs rarely have to screen much themselves.

Universe sources:
  - SPUS (SP Funds S&P 500 Sharia ETF) holdings
  - HLAL (Wahed FTSE USA Shariah ETF) holdings
  - Manually curated halal-friendly sectors
"""

import json
import os
import logging
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Optional

import httpx

import ratelimit

logger = logging.getLogger(__name__)

POLYGON_API_KEY = os.environ.get("POLYGON_API_KEY", "")
FINNHUB_API_KEY  = os.environ.get("FINNHUB_API_KEY", "")
ALPACA_KEY       = os.environ.get("ALPACA_KEY", "")
ALPACA_SECRET    = os.environ.get("ALPACA_SECRET", "")

# How many halal stocks an AI run hands to Claude.
AI_CANDIDATES = 20

# ── Halal universe ────────────────────────────────────────────────────────────
# Sourced from SPUS + HLAL ETF holdings + curated halal-friendly sectors, all
# pre-filtered to exclude hard-blocked sectors (banking, alcohol, weapons etc.).
# Legacy automakers (F, GM, TM, HMC) are excluded — their captive financing
# arms reliably fail AAOIFI interest-income screens.

SECTORS: dict[str, list[str]] = {
    "Semiconductors": [
        "NVDA", "AMD", "AVGO", "QCOM", "TSM", "AMAT", "LRCX", "KLAC", "MRVL", "ON",
        "TXN", "ADI", "MCHP", "SWKS", "MPWR", "ENTG", "ONTO", "ACLS",
    ],
    "Software & Cloud": [
        "MSFT", "GOOGL", "ORCL", "CRM", "ADBE", "NOW", "SNOW", "DDOG", "PANW", "CRWD",
        "NET", "ZS", "MDB", "GTLB", "HUBS", "TEAM", "OKTA", "VEEV", "WDAY", "ANSS",
        "CDNS", "SNPS", "PTC", "PAYC", "PCTY", "BILL", "FRSH", "S", "ESTC", "CFLT",
        "DOMO",
    ],
    "Hardware & Devices": [
        "AAPL", "DELL", "HPQ", "PSTG", "NTAP", "WDC", "STX", "FFIV", "JNPR", "ZBRA",
        "TRMB", "ITRI",
    ],
    "Healthcare & Biotech": [
        "LLY", "ABBV", "TMO", "DHR", "ISRG", "DXCM", "IDXX", "MTD", "WAT", "REGN",
        "VRTX", "MRNA", "AMGN", "GILD", "BIIB", "ILMN", "IQV", "CRL", "MEDP", "NTRA",
        "EXAS", "QDEL", "HOLX", "ALGN", "STE", "WST", "PODD", "INSP", "TNDM", "IRTC",
    ],
    "Industrials & Engineering": [
        "CAT", "DE", "HON", "GE", "ETN", "PWR", "EMR", "ROK", "PH", "AME",
        "CSGP", "FAST", "GWW", "VRSK", "CPRT", "CTAS", "RSG", "WM", "ROP", "FTV",
        "GNRC", "AXON", "TDY", "LDOS", "SAIC", "BWXT", "TT", "CARR", "OTIS", "XYL",
        "IEX",
    ],
    "Clean Energy & Utilities": [
        "NEE", "ENPH", "FSLR", "SEDG", "RUN", "BE", "PLUG", "ARRY", "AEE", "WEC",
        "CMS", "LNT", "EVRG",
    ],
    "Consumer & Retail": [
        "AMZN", "COST", "WMT", "TGT", "NKE", "LULU", "SBUX", "MCD", "CMG", "TSLA",
        "RIVN", "LCID", "DECK", "SKX", "CROX", "WWW", "COLM", "MNST", "CELH", "KDP",
    ],
    "Communications & Media": [
        "META", "NFLX", "DIS", "TTWO", "EA", "RBLX", "U", "GOOG", "AKAM", "FSLY",
    ],
    "Real Estate": [
        "PLD", "AMT", "EQIX", "DLR", "CCI",
    ],
    "Materials": [
        "LIN", "APD", "ECL", "SHW", "NEM", "FCX", "ALB", "LAC", "MP", "NOVT",
    ],
    "E-commerce & Fintech": [
        "SHOP", "XYZ", "PYPL", "MELI", "SE", "GRAB", "GLBE",
    ],
    "Space": [
        "RKLB", "ASTS", "LUNR",
    ],
}

SYMBOL_SECTOR = {sym: sector for sector, syms in SECTORS.items() for sym in syms}
HALAL_UNIVERSE = list(SYMBOL_SECTOR)


# ── Market data fetchers ──────────────────────────────────────────────────────

_ALPACA_HEADERS = lambda: {
    "APCA-API-KEY-ID":     ALPACA_KEY,
    "APCA-API-SECRET-KEY": ALPACA_SECRET,
}

def _fetch_snapshot(symbols: list[str]) -> dict:
    """
    Fetch market snapshot for multiple symbols using Alpaca market data API.
    Free with paper trading credentials. Supports up to 1000 symbols per call.
    Falls back to Polygon per-symbol calls if Alpaca is unavailable.
    """
    results = {}

    # ── Try Alpaca first (free with paper account) ──
    if ALPACA_KEY and ALPACA_SECRET:
        try:
            # Alpaca accepts comma-separated symbols list
            resp = httpx.get(
                "https://data.alpaca.markets/v2/stocks/snapshots",
                params={"symbols": ",".join(symbols), "feed": "iex"},
                headers=_ALPACA_HEADERS(),
                timeout=20,
            )
            resp.raise_for_status()
            data = resp.json()
            for sym, snap in data.items():
                daily  = snap.get("dailyBar") or {}
                prev   = snap.get("prevDailyBar") or {}
                latest = snap.get("latestTrade") or {}
                quote  = snap.get("latestQuote") or {}

                # Price cascade: latest trade → daily close → prev close → mid quote
                price = (
                    latest.get("p")
                    or daily.get("c")
                    or prev.get("c")
                    or ((quote.get("bp", 0) + quote.get("ap", 0)) / 2) or 0
                )
                prev_close = prev.get("c") or 0
                change_pct = (
                    ((price - prev_close) / prev_close * 100)
                    if prev_close else 0
                )
                results[sym] = {
                    "price":      round(price, 4),
                    "change_pct": round(change_pct, 2),
                    "volume":     daily.get("v", 0) or prev.get("v", 0),
                    "avg_volume": prev.get("v", 0),
                    "high":       daily.get("h", 0) or prev.get("h", 0),
                    "low":        daily.get("l", 0) or prev.get("l", 0),
                    "prev_close": prev_close,
                }
            logger.info(f"Alpaca snapshot: got data for {len(results)}/{len(symbols)} symbols")
            return results
        except Exception as e:
            logger.warning(f"Alpaca snapshot failed, falling back to Polygon: {e}")

    # ── Fallback: Polygon per-symbol prev-day endpoint (free tier) ──
    logger.info("Using Polygon per-symbol fallback for market data...")
    for sym in symbols:
        try:
            resp = httpx.get(
                f"https://api.polygon.io/v2/aggs/ticker/{sym}/prev",
                params={"apiKey": POLYGON_API_KEY},
                timeout=8,
            )
            if resp.is_success:
                bars = resp.json().get("results", [])
                if bars:
                    bar = bars[0]
                    results[sym] = {
                        "price":      bar.get("c", 0),
                        "change_pct": round(
                            ((bar.get("c", 0) - bar.get("o", 0)) / bar.get("o", 1)) * 100, 2
                        ),
                        "volume":     bar.get("v", 0),
                        "avg_volume": bar.get("v", 0),
                        "high":       bar.get("h", 0),
                        "low":        bar.get("l", 0),
                        "prev_close": bar.get("c", 0),
                    }
        except Exception:
            pass
    logger.info(f"Polygon fallback: got data for {len(results)}/{len(symbols)} symbols")
    return results


def _fetch_news_batch(symbols: list[str], limit: int = 3) -> dict[str, list]:
    """Latest headlines per symbol from the past week (Finnhub), in parallel."""
    today = datetime.now(timezone.utc).date()
    params_base = {"from": (today - timedelta(days=7)).isoformat(), "to": today.isoformat()}
    headers = {"X-Finnhub-Token": FINNHUB_API_KEY}

    def one(sym: str) -> list:
        try:
            ratelimit.finnhub.wait()
            resp = httpx.get(
                "https://finnhub.io/api/v1/company-news",
                params={"symbol": sym, **params_base},
                headers=headers,
                timeout=8,
                follow_redirects=True,
            )
            if resp.is_success:
                return [{"headline": i.get("headline", "")} for i in resp.json()[:limit]]
        except Exception as e:
            logger.warning(f"News fetch failed for {sym}: {e}")
        return []

    return {sym: news for sym, news in zip(symbols, ratelimit.parallel_map(one, symbols)) if news}


# ── Scoring ───────────────────────────────────────────────────────────────────

def _momentum_score(market_data: dict) -> float:
    """
    Simple momentum score 0-1 based on:
    - Price change % today (50%)
    - Volume vs prev day (50%)
    """
    change_pct  = market_data.get("change_pct", 0)
    volume      = market_data.get("volume", 0)
    avg_volume  = market_data.get("avg_volume", 1) or 1
    vol_ratio   = min(volume / avg_volume, 5) / 5   # cap at 5x, normalize to 0-1

    # Normalize change_pct: assume ±5% is the full range
    change_norm = max(min((change_pct + 5) / 10, 1), 0)

    return round((change_norm * 0.5) + (vol_ratio * 0.5), 3)


# ── Halal screening, de-duplicated across threads ─────────────────────────────

_inflight: dict[str, threading.Event] = {}
_inflight_lock = threading.Lock()


def _screen(symbol: str) -> dict:
    """screen_stock in its own session. If another thread (an AI run or the
    background warm-up) is already screening this symbol, wait for its result
    instead of paying for a second screen."""
    import halal_screen as halal_module

    with _inflight_lock:
        event = _inflight.get(symbol)
        owner = event is None
        if owner:
            event = _inflight[symbol] = threading.Event()
    if not owner:
        event.wait(timeout=180)

    session = halal_module._new_session()
    try:
        return halal_module.screen_stock(symbol, session)
    except Exception as e:
        logger.error(f"Failed to screen {symbol}: {e}")
        return {"symbol": symbol, "final_status": "unknown", "notes": f"Screening error: {e}"}
    finally:
        session.close()
        if owner:
            event.set()
            with _inflight_lock:
                _inflight.pop(symbol, None)


_warmup = {"running": False, "done": 0, "total": 0}
_warmup_lock = threading.Lock()


def _start_warmup(symbols: list[str]) -> None:
    """Screen `symbols` in the background (one warm-up at a time)."""
    with _warmup_lock:
        if _warmup["running"] or not symbols:
            return
        _warmup.update(running=True, done=0, total=len(symbols))

    def work():
        def one(sym: str):
            _screen(sym)
            with _warmup_lock:
                _warmup["done"] += 1
        try:
            logger.info(f"Discovery warm-up: screening {len(symbols)} uncached symbols")
            ratelimit.parallel_map(one, symbols, workers=4)
        finally:
            with _warmup_lock:
                _warmup["running"] = False
            logger.info("Discovery warm-up finished")

    threading.Thread(target=work, name="discovery-warmup", daemon=True).start()


def _status_value(status) -> str:
    return getattr(status, "value", None) or str(status or "unknown").lower()


# ── Scan ──────────────────────────────────────────────────────────────────────

def scan(db) -> dict:
    """
    Every universe stock with today's market data and its cached halal status.
    One Alpaca call and one DB query; no screening on the request path.
    """
    import halal_screen as halal_module

    market = _fetch_snapshot(HALAL_UNIVERSE)
    cached = halal_module.cached_statuses(HALAL_UNIVERSE, db)

    rows, unscreened = [], []
    for sym in HALAL_UNIVERSE:
        m = market.get(sym)
        if not m or not m.get("price"):
            continue
        screen = cached.get(sym)
        if not screen:
            unscreened.append(sym)
        prev_volume = m.get("avg_volume") or 0
        rows.append({
            "symbol":       sym,
            "sector":       SYMBOL_SECTOR.get(sym, ""),
            "industry":     (screen.sector if screen else "") or "",
            "price":        m["price"],
            "change_pct":   m.get("change_pct", 0),
            "volume":       m.get("volume", 0),
            "volume_ratio": round(m["volume"] / prev_volume, 2) if prev_volume and m.get("volume") else None,
            "momentum":     _momentum_score(m),
            "halal_status": _status_value(screen.final_status) if screen else "unscreened",
            "halal_notes":  (screen.notes if screen else "") or "",
        })

    _start_warmup(unscreened)
    with _warmup_lock:
        warmup = dict(_warmup)
    return {
        "rows":      rows,
        "sectors":   list(SECTORS),
        "screening": {"running": warmup["running"], "done": warmup["done"], "total": warmup["total"]},
        "run_at":    datetime.now(timezone.utc).isoformat(),
    }


# ── AI discovery ──────────────────────────────────────────────────────────────

def run_discovery(
    db,
    symbols: Optional[list[str]] = None,
    top_n: int = 10,
    include_doubtful: bool = False,
    exclude_earnings_days: Optional[int] = None,
    min_price: float = 10.0,
) -> dict:
    """
    Claude's top picks from `symbols` (default: the whole universe above
    `min_price`). Candidates are screened in momentum order, in parallel
    batches, until AI_CANDIDATES halal ones are found — never the whole list.
    """
    import claude as claude_module
    import earnings as earnings_module
    import technicals as technicals_module
    from db.models import DiscoveryRun

    started = time.monotonic()
    timings: dict[str, float] = {}

    def lap(name: str, since: float) -> float:
        now = time.monotonic()
        timings[name] = round(now - since, 1)
        return now

    universe = list(dict.fromkeys(s.strip().upper() for s in (symbols or HALAL_UNIVERSE) if s.strip()))
    market = _fetch_snapshot(universe)
    candidates = [
        s for s in universe
        if market.get(s, {}).get("price", 0) > 0
        and (symbols or market[s]["price"] >= min_price)
    ]
    candidates.sort(key=lambda s: _momentum_score(market[s]), reverse=True)
    t = lap("market_data", started)

    allowed = {"compliant"} | ({"doubtful"} if include_doubtful else set())
    halal, screened = [], 0
    for i in range(0, len(candidates), 12):
        batch = candidates[i:i + 12]
        results = ratelimit.parallel_map(_screen, batch, workers=6)
        screened += len(batch)
        halal += [r for r in results if _status_value(r.get("final_status")) in allowed]
        if len(halal) >= AI_CANDIDATES:
            break
    halal = halal[:AI_CANDIDATES]
    t = lap("halal_screening", t)

    syms = [r["symbol"] for r in halal]
    earnings_data = earnings_module.get_earnings_batch(syms)
    if exclude_earnings_days is not None:
        def reports_soon(sym: str) -> bool:
            days = earnings_data.get(sym, {}).get("days_until")
            return days is not None and 0 <= days <= exclude_earnings_days
        halal = [r for r in halal if not reports_soon(r["symbol"])]
        syms = [r["symbol"] for r in halal]
    news_data = _fetch_news_batch(syms)
    technicals_data = technicals_module.get_indicators_batch(syms)
    t = lap("news_technicals_earnings", t)
    logger.info(
        f"Discovery: {len(candidates)} candidates, screened {screened}, {len(halal)} halal | "
        f"technicals for {len(technicals_data)} | earnings imminent: "
        f"{sum(1 for s in syms if earnings_data.get(s, {}).get('imminent'))}"
    )

    if halal:
        claude_result = claude_module.analyse_discovery(
            candidates     = [
                {"symbol": r["symbol"], "momentum": _momentum_score(market[r["symbol"]]),
                 "halal_notes": r.get("notes", ""), "debt_ratio": r.get("debt_ratio")}
                for r in halal
            ],
            market_data    = {s: market[s] for s in syms},
            news_by_symbol = news_data,
            top_n          = top_n,
            technicals     = technicals_data,
            earnings       = {s: earnings_data[s] for s in syms if s in earnings_data},
        )
    else:
        claude_result = {"picks": [], "summary": "No halal stocks matched these filters."}
    lap("claude", t)

    # Market numbers come from the data, not from the model's echo of them.
    picks = []
    for pick in claude_result.get("picks", []):
        sym = str(pick.get("symbol", "")).upper()
        if sym not in market:
            continue
        m = market[sym]
        tech = technicals_data.get(sym, {})
        earn = earnings_data.get(sym, {})
        picks.append({
            **pick,
            "symbol":        sym,
            "price":         m["price"],
            "change_pct":    m.get("change_pct", 0),
            "sector":        SYMBOL_SECTOR.get(sym, ""),
            "momentum":      _momentum_score(m),
            "rsi":           tech.get("rsi"),
            "earnings_days": earn.get("days_until"),
        })

    timings["total"] = round(time.monotonic() - started, 1)
    result = {
        "top_picks":  picks,
        "summary":    claude_result.get("summary", ""),
        "candidates": len(candidates),
        "screened":   screened,
        "compliant":  len(halal),
        "timings":    timings,
        "run_at":     datetime.now(timezone.utc).isoformat(),
    }
    logger.info(f"Discovery timings (s): {timings}")

    request = {"symbols": symbols, "top_n": top_n, "include_doubtful": include_doubtful,
               "exclude_earnings_days": exclude_earnings_days}
    db.add(DiscoveryRun(request=json.dumps(request), result=json.dumps(result, default=str)))
    db.commit()
    return result


def latest_run(db) -> Optional[dict]:
    """The most recent stored AI run, or None."""
    from db.models import DiscoveryRun
    row = db.query(DiscoveryRun).order_by(DiscoveryRun.run_at.desc()).first()
    return json.loads(row.result) if row else None
