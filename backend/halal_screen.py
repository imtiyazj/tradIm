"""
halal_screen.py — Two-layer Shariah compliance screening.

Layer 1: Zoya API    — sector hard block (pass / fail / doubtful)
Layer 2: Finnhub API — financial ratio verification via Claude

Results are cached in the database for about a week to minimise API calls.
"""

import os
import random
import time
import logging
from datetime import datetime, timedelta, timezone
from typing import Optional

import httpx
from sqlalchemy.orm import Session, sessionmaker

from db.models import HalalStatus, HalalScreenResult, get_engine
import claude as claude_module
import ratelimit

logger = logging.getLogger(__name__)

ZOYA_API_KEY    = os.environ.get("ZOYA_API_KEY", "")
FINNHUB_API_KEY = os.environ.get("FINNHUB_API_KEY", "")

ZOYA_BASE_URL    = "https://api.zoya.finance/graphql"
FINNHUB_BASE_URL = "https://finnhub.io/api/v1"

CACHE_DAYS_COMPLIANT    = 7   # Re-screen compliant stocks weekly
CACHE_DAYS_NON_COMPLIANT = 15  # Re-screen non-compliant stocks every 15 days
CACHE_DAYS_DOUBTFUL     = 7
CACHE_DAYS = 7  # default fallback


# ── Layer 1: Zoya ─────────────────────────────────────────────────────────────

def _zoya_screen(symbol: str) -> dict:
    """
    Call Zoya's GraphQL API for the compliance status.

    Zoya's BasicComplianceReport has no ratio fields (asking for debtRatio etc.
    fails validation), so ratios come from Layer 2.
    """
    query = """
    query GetCompliance($symbol: String!) {
      basicCompliance {
        report(symbol: $symbol) {
          symbol
          name
          exchange
          status
        }
      }
    }
    """
    headers = {
        "Authorization": ZOYA_API_KEY,
        "Content-Type": "application/json",
    }
    payload = {"query": query, "variables": {"symbol": symbol}}

    logger.info(f"Calling Zoya for {symbol} (key prefix: {ZOYA_API_KEY[:10]}...)")

    # Retry up to 3 times with backoff — Zoya is occasionally slow or drops connections
    last_error: Exception = Exception("Unknown error")
    for attempt in range(3):
        if attempt > 0:
            wait = 2 ** attempt   # 2s, 4s
            logger.info(f"Zoya retry {attempt} for {symbol} after {wait}s...")
            time.sleep(wait)
        try:
            with httpx.Client(timeout=15) as client:
                resp = client.post(ZOYA_BASE_URL, json=payload, headers=headers)

            logger.info(f"Zoya response status: {resp.status_code}")

            if resp.status_code == 401:
                logger.error(f"Zoya 401 — check API key. Response: {resp.text[:200]}")
                return {"status": HalalStatus.UNKNOWN, "sector": "", "ratios": {}, "raw": {}}

            if resp.status_code == 429:
                logger.warning(f"Zoya rate-limited for {symbol} — will retry")
                last_error = Exception("Rate limited")
                continue

            resp.raise_for_status()
            data = resp.json()

            if data.get("errors"):
                logger.warning(f"Zoya GraphQL errors for {symbol}: {data['errors']}")
                return {"status": HalalStatus.UNKNOWN, "sector": "", "ratios": {}, "raw": data}

            # Navigate basicCompliance.report path
            report = (
                data.get("data", {})
                    .get("basicCompliance", {})
                    .get("report", {})
            )

            if not report:
                logger.warning(f"Zoya returned no report for {symbol}: {data}")
                return {"status": HalalStatus.UNKNOWN, "sector": "", "ratios": {}, "raw": data}

            raw_status = report.get("status", "unknown").upper()
            logger.info(f"Zoya status for {symbol}: {raw_status}")

            status_map = {
                "COMPLIANT":     HalalStatus.COMPLIANT,
                "HALAL":         HalalStatus.COMPLIANT,
                "NON_COMPLIANT": HalalStatus.NON_COMPLIANT,
                "NOT_HALAL":     HalalStatus.NON_COMPLIANT,
                "HARAM":         HalalStatus.NON_COMPLIANT,
                "QUESTIONABLE":  HalalStatus.DOUBTFUL,
                "DOUBTFUL":      HalalStatus.DOUBTFUL,
                "UNKNOWN":       HalalStatus.UNKNOWN,
            }
            status = status_map.get(raw_status, HalalStatus.UNKNOWN)

            return {
                "status":  status,
                "sector":  report.get("exchange", ""),
                "ratios":  {},
                "raw":     report,
            }

        except (httpx.TimeoutException, httpx.ConnectError) as e:
            logger.warning(f"Zoya connection error for {symbol} (attempt {attempt+1}/3): {e}")
            last_error = e
            continue
        except httpx.HTTPStatusError as e:
            logger.error(f"Zoya HTTP error for {symbol}: {e} — {e.response.text[:200]}")
            return {"status": HalalStatus.UNKNOWN, "sector": "", "ratios": {}, "raw": {}}
        except Exception as e:
            logger.error(f"Unexpected Zoya error for {symbol}: {e}")
            last_error = e
            continue

    # All retries exhausted — Zoya is down, fall back to Finnhub-only screen
    logger.error(f"Zoya unavailable for {symbol} after 3 attempts ({last_error}) — using Finnhub fallback")
    return _zoya_unavailable_fallback(symbol)


def _zoya_unavailable_fallback(symbol: str) -> dict:
    """
    Called when Zoya API is unreachable after retries.
    Returns DOUBTFUL (not UNKNOWN) so the stock isn't silently skipped,
    and uses Finnhub+Claude for ratio screening where possible.
    The stock can still be shown with a clear note rather than a cryptic error.
    """
    return {
        "status":  HalalStatus.DOUBTFUL,
        "sector":  "",
        "ratios":  {},
        "raw":     {},
        "zoya_unavailable": True,
    }


# ── Layer 2: Finnhub + Claude ratio check ──────────────────────────────────────

def _finnhub_financials(symbol: str) -> dict:
    """
    Company profile + current key metrics from Finnhub. Only the latest metric
    values are kept: `metric=all` also returns years of per-period series,
    which made the Claude prompt too long for some companies.
    """
    results = {}
    endpoints = {
        "profile": f"/stock/profile2?symbol={symbol}",
        "metrics": f"/stock/metric?symbol={symbol}&metric=all",
    }
    headers = {"X-Finnhub-Token": FINNHUB_API_KEY}

    with httpx.Client(
        base_url=FINNHUB_BASE_URL,
        timeout=10,
        follow_redirects=True,
    ) as client:
        for key, path in endpoints.items():
            try:
                ratelimit.finnhub.wait()
                resp = client.get(path, headers=headers)
                resp.raise_for_status()
                # Guard against empty or non-JSON responses
                content = resp.text.strip()
                if not content or content.startswith("<"):
                    logger.warning(f"Finnhub {key} for {symbol}: non-JSON response, skipping")
                    results[key] = {}
                    continue
                results[key] = resp.json()
            except httpx.HTTPStatusError as e:
                logger.warning(f"Finnhub {key} HTTP error for {symbol}: {e}")
                results[key] = {}
            except Exception as e:
                logger.warning(f"Finnhub {key} error for {symbol}: {e}")
                results[key] = {}

    results["metrics"] = (results.get("metrics") or {}).get("metric") or {}
    return results


def _ratio_screen(symbol: str) -> dict:
    """
    Run Layer 2 ratio check using Finnhub data analysed by Claude.
    Also returns the company's industry (Finnhub) as `industry`.
    """
    financials = _finnhub_financials(symbol)
    profile = financials.get("profile") or {}
    if not profile:
        logger.warning(f"No Finnhub profile for {symbol} — skipping ratio check")
        return {
            "debt_ratio":          None,
            "interest_income_pct": None,
            "haram_revenue_pct":   None,
            "ratio_pass":          None,
            "notes":               "Finnhub data unavailable — ratio check skipped.",
            "industry":            "",
        }
    result = claude_module.check_financial_ratios(symbol, profile.get("name", symbol), financials)
    result["industry"] = profile.get("finnhubIndustry", "")
    return result


# ── Cache helpers ─────────────────────────────────────────────────────────────

def _get_cached(symbol: str, db: Session) -> Optional[HalalScreenResult]:
    now = datetime.now(timezone.utc)
    return (
        db.query(HalalScreenResult)
        .filter(
            HalalScreenResult.symbol     == symbol,
            HalalScreenResult.expires_at >  now,
        )
        .order_by(HalalScreenResult.screened_at.desc())
        .first()
    )


def _cache_ttl(final_status, zoya_unavailable: bool = False) -> int:
    """Return cache TTL in days based on the screening result."""
    if zoya_unavailable:
        return 1   # Re-try tomorrow — this was a transient API failure
    if final_status == HalalStatus.NON_COMPLIANT:
        return CACHE_DAYS_NON_COMPLIANT  # 15 days — no need to re-check frequently
    if final_status == HalalStatus.COMPLIANT:
        return CACHE_DAYS_COMPLIANT      # 7 days — re-verify weekly
    return CACHE_DAYS_DOUBTFUL           # 7 days for doubtful/unknown


def _save_result(result: dict, db: Session) -> HalalScreenResult:
    record = HalalScreenResult(
        symbol              = result["symbol"],
        zoya_status         = result["zoya_status"],
        sector              = result.get("sector", ""),
        debt_ratio          = result.get("debt_ratio"),
        interest_income_pct = result.get("interest_income_pct"),
        haram_revenue_pct   = result.get("haram_revenue_pct"),
        ratio_pass          = result.get("ratio_pass"),
        final_status        = result["final_status"],
        notes               = result.get("notes", ""),
        # Up to 2 extra days so a batch screened together doesn't expire together.
        expires_at          = datetime.now(timezone.utc) + timedelta(
            days=_cache_ttl(result["final_status"], result.get("zoya_unavailable", False)) + random.uniform(0, 2)
        ),
    )
    db.add(record)
    db.commit()
    db.refresh(record)
    return record


# ── Main public function ──────────────────────────────────────────────────────

def screen_stock(symbol: str, db: Session, force_refresh: bool = False) -> dict:
    """
    Run the full two-layer halal screen for a symbol.
    """
    if not force_refresh:
        cached = _get_cached(symbol, db)
        if cached:
            logger.info(f"Halal screen cache hit: {symbol}")
            return {
                "symbol":              cached.symbol,
                "zoya_status":         cached.zoya_status,
                "final_status":        cached.final_status,
                "sector":              cached.sector,
                # `is not None`, not truthiness: a genuine 0% (e.g. no haram
                # revenue) must survive the cache — purification relies on it.
                "debt_ratio":          float(cached.debt_ratio) if cached.debt_ratio is not None else None,
                "interest_income_pct": float(cached.interest_income_pct) if cached.interest_income_pct is not None else None,
                "haram_revenue_pct":   float(cached.haram_revenue_pct) if cached.haram_revenue_pct is not None else None,
                "ratio_pass":          cached.ratio_pass,
                "notes":               cached.notes,
                "from_cache":          True,
            }

    logger.info(f"Running fresh halal screen for {symbol}")

    # ── Layer 1: Zoya ──
    zoya             = _zoya_screen(symbol)
    zoya_status      = zoya["status"]
    zoya_unavailable = zoya.get("zoya_unavailable", False)

    # Hard block — skip ratio check entirely
    if zoya_status == HalalStatus.NON_COMPLIANT:
        result = {
            "symbol":              symbol,
            "zoya_status":         zoya_status,
            "final_status":        HalalStatus.NON_COMPLIANT,
            "sector":              zoya.get("sector", ""),
            "debt_ratio":          None,
            "interest_income_pct": None,
            "haram_revenue_pct":   None,
            "ratio_pass":          None,
            "notes":               f"Hard blocked by Zoya. Sector: {zoya.get('sector', 'unknown')}",
            "from_cache":          False,
        }
        _save_result(result, db)
        return result

    # ── Layer 2: Financial ratios (Finnhub + Claude) ──
    ratios              = _ratio_screen(symbol)
    ratio_pass          = ratios.get("ratio_pass")
    debt_ratio          = ratios.get("debt_ratio")
    interest_income_pct = ratios.get("interest_income_pct")
    haram_revenue_pct   = ratios.get("haram_revenue_pct")
    notes               = ratios.get("notes", "")
    if zoya_unavailable:
        notes = "Zoya was unavailable — will recheck tomorrow. " + notes

    # Decision matrix:
    # - Zoya NON_COMPLIANT                 → NON_COMPLIANT (hard sector block)
    # - ratio_pass explicitly False        → NON_COMPLIANT (financial violation)
    # - Zoya COMPLIANT                     → COMPLIANT (trust Zoya as authoritative)
    # - Zoya DOUBTFUL                      → DOUBTFUL
    # - else                               → UNKNOWN
    if zoya_status == HalalStatus.NON_COMPLIANT:
        final_status = HalalStatus.NON_COMPLIANT
    elif ratio_pass is False:
        final_status = HalalStatus.NON_COMPLIANT
    elif zoya_status == HalalStatus.COMPLIANT:
        final_status = HalalStatus.COMPLIANT
    elif zoya_status == HalalStatus.DOUBTFUL:
        final_status = HalalStatus.DOUBTFUL
    else:
        final_status = HalalStatus.UNKNOWN

    result = {
        "symbol":              symbol,
        "zoya_status":         zoya_status,
        "final_status":        final_status,
        "sector":              ratios.get("industry") or zoya.get("sector", ""),
        "debt_ratio":          debt_ratio,
        "interest_income_pct": interest_income_pct,
        "haram_revenue_pct":   haram_revenue_pct,
        "ratio_pass":          ratio_pass,
        "notes":               notes,
        "zoya_unavailable":    zoya_unavailable,
        "from_cache":          False,
    }
    _save_result(result, db)
    return result


_SessionFactory = None


def _new_session() -> Session:
    global _SessionFactory
    if _SessionFactory is None:
        _SessionFactory = sessionmaker(bind=get_engine())
    return _SessionFactory()


def cached_statuses(symbols: list[str], db: Session) -> dict[str, HalalScreenResult]:
    """Latest unexpired screen per symbol, in one query. No API calls."""
    now = datetime.now(timezone.utc)
    rows = (
        db.query(HalalScreenResult)
        .filter(HalalScreenResult.symbol.in_(symbols), HalalScreenResult.expires_at > now)
        .order_by(HalalScreenResult.screened_at.asc())
        .all()
    )
    return {r.symbol: r for r in rows}  # later rows overwrite: newest wins


def screen_watchlist(symbols: list[str], db: Session, workers: int = 6) -> list[dict]:
    """
    Screen many symbols, in input order. Cache hits are answered from `db`;
    the rest run in parallel, each worker with its own session (sessions
    aren't thread-safe). Finnhub calls share the process-wide rate limit.
    """
    def screen_one(symbol: str) -> dict:
        session = _new_session()
        try:
            return screen_stock(symbol, session)
        except Exception as e:
            logger.error(f"Failed to screen {symbol}: {e}")
            return {
                "symbol":       symbol,
                "final_status": HalalStatus.UNKNOWN,
                "notes":        f"Screening error: {str(e)}",
                "from_cache":   False,
            }
        finally:
            session.close()

    return ratelimit.parallel_map(screen_one, symbols, workers=workers)
