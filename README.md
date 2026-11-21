# tradIm — Halal Trader

AI-powered Shariah-compliant stock research and trading, as a self-contained
Mac app. Nothing runs in the cloud: the backend, scheduler, database and
dashboard all live inside `tradIm.app`, and API keys stay in the macOS Keychain.

- **Screening**: Zoya (AAOIFI) + financial-ratio fallback via Finnhub/Claude
- **Signals**: Claude morning analysis (news + RSI/MACD + earnings calendar)
- **Trading**: Alpaca with confidence-based position sizing and bracket orders
  (stop-loss/take-profit held at Alpaca, good-till-cancelled); buys are
  halal-gated at the API level
- **Feedback loop**: nightly forward-return tracking per signal vs SPUS benchmark
  (`/dashboard/performance`)
- **Compliance review**: quarterly forced re-screen of every holding with a
  permanent audit trail and alerts on holdings that became non-compliant —
  alert only, nothing is sold automatically (`/dashboard/compliance`)
- **Purification**: ledger of the impermissible share of each dividend
  (dividend × haram-revenue share; 5% ceiling when the share is unknown),
  with donated/outstanding tracking

## How it fits together

```
tradIm.app (SwiftUI)
├── Keychain ── keys ──▶ backend process (one per profile: Paper, Live)
│                         FastAPI + APScheduler + SQLite, on 127.0.0.1 only
│                         ├── /api/*  needs the per-launch token
│                         └── /       the dashboard (static Next.js export)
└── WKWebView ── token ──▶ dashboard
```

- `desktop/`: the Mac app and build scripts. See [desktop/README.md](desktop/README.md).
- `backend/`: Python API, jobs and the `serve.py` entry point the app runs.
- `frontend/`: the dashboard, exported as static files (`output: "export"`).
- Moving off Railway and going live: [docs/GOING-LIVE.md](docs/GOING-LIVE.md).

## Keys

Entered in the app (Settings → Keys) and stored in the Keychain. The app passes
them to the backend process as environment variables:

| Key | Profile | Purpose |
|---|---|---|
| Alpaca key ID + secret | one pair per profile | Trading + market data. Paper and live keys differ |
| `ANTHROPIC_API_KEY` | shared | Claude analysis |
| `ZOYA_API_KEY` | shared | Shariah screening |
| `FINNHUB_API_KEY` | shared | News + ratio fallback |
| `POLYGON_API_KEY` | shared, optional | Discovery price data |
| `TELEGRAM_BOT_TOKEN` / `TELEGRAM_CHAT_ID` | shared, optional | Alerts, prefixed `[PAPER]` / `[LIVE]` |

The app also sets `DATABASE_URL`, `ALPACA_BASE_URL`, `TRADIM_PROFILE`,
`TRADIM_PORT`, `TRADIM_LOCAL_TOKEN`, `TRADIM_WEB_DIR`, and `LIVE_TRADING_ENABLED`
(only when *Allow real-money orders* is on for the live profile; without it a
live backend refuses orders with 403).

## Scheduled jobs (ET, weekdays unless noted)

Jobs run inside each profile's backend while the Mac is awake. One the Mac
slept through runs when it wakes, if still within its grace period.

| Time | Job | Late-run grace |
|---|---|---|
| 08:00 | Morning analysis — screen, analyse, signal, alert | 6 h |
| 16:45 | Reconcile trade fills (fixes price=0 rows from unfilled orders) | 16 h |
| 17:30 | Signal forward-return update (1w/1m/3m vs SPUS) | 16 h |
| Sun 06:00 | Halal cache refresh | 3 days |
| Sat 07:00 | Purification sync — new Alpaca dividends into the ledger | 3 days |
| 07:00, 1st–7th of Mar/Jun/Sep/Dec | Quarterly compliance review (once per quarter; later days are retries) | 1 day |

## Development

```bash
# backend (Python 3.13: brew install python@3.13)
cd backend && python3.13 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest tests/
DATABASE_URL=sqlite:///dev.db .venv/bin/uvicorn main:app --reload   # no token: auth off

# frontend, against that backend
cd frontend && npm install && npm run dev

# the Mac app (freezes the backend, exports the dashboard, builds, installs)
./desktop/build.sh
```
