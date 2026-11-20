# Moving off Railway, then going live

## 1. Rotate every key

Railway's October 2026 incident exposed environment variables, so treat every
key that was stored there as leaked. Generate new ones and don't put them
anywhere but tradIm's Settings:

- **Anthropic:** console.anthropic.com → API Keys. Also check Usage for spend you don't recognise.
- **Alpaca paper:** app.alpaca.markets → Paper account → API Keys → Regenerate.
- **Zoya, Finnhub, Polygon:** regenerate in each dashboard.
- **Telegram:** @BotFather → /revoke, then /token.

## 2. Set up the app

```bash
./desktop/build.sh
```

Paste the new keys into the setup screen. The Paper profile starts as soon as
its Alpaca keys are saved.

## 3. Bring over your history (optional)

Your signals, performance tracking, reports, trades and watchlist live in
Railway's **staging** Postgres. Copy them into the Paper profile once, with the
app quit:

```bash
osascript -e 'quit app "tradIm"'
cd backend
SOURCE_DATABASE_URL=$(railway variables -s Postgres -e staging --kv | grep '^DATABASE_PUBLIC_URL=' | cut -d= -f2-) \
  ../desktop/build/pyenv/bin/python tools/import_postgres.py \
  ~/Library/Containers/com.imtiyaz.tradim/Data/Library/Application\ Support/tradIm/paper/tradim.db
```

It only reads from Railway, and refuses to overwrite a profile that already has data.

## 4. Shut down Railway

Once the app has run a morning job or two, delete the Railway project
(Settings → Danger). That removes the services, both Postgres databases and
every stored variable.

## 5. Going live

1. In Alpaca, open your **Live** account and generate API keys (they differ from paper keys).
2. In tradIm Settings, enter them under *Live trading*. The Live profile starts
   view-only: the red banner reads "real-money orders are off".
3. Check that the equity in the toolbar matches your Alpaca live dashboard.
4. Turn on **Allow real-money orders**. Every order dialog then shows the
   dollar amount and needs a real-money checkbox before it submits.

Turn the switch off at any time to block orders again; viewing keeps working.

### Real money differs from paper

- **Pattern day trader rule:** a margin account under $25k is limited to 3 day
  trades (buy and sell of the same stock on the same day) per rolling 5 business days.
- **Bracket orders** need whole shares (already enforced). Their stop-loss and
  take-profit legs sit at Alpaca as good-till-cancelled, so they protect the
  position even while the Mac is off.
- **Orders outside market hours** queue until the open. The fill is recorded
  by the 16:45 ET reconcile job.
