# Going live: production with real money

Staging and production run the same code. The only differences are a few
Railway variables. Do the steps in order: production starts **view-only** and
can't place real orders until the last step.

## What differs between the environments

| Variable | Service | Staging | Production |
|---|---|---|---|
| `ALPACA_KEY` / `ALPACA_SECRET` | backend, scheduler | paper keys | **live** keys |
| `ALPACA_BASE_URL` | backend, scheduler | unset (defaults to paper) | `https://api.alpaca.markets` |
| `LIVE_TRADING_ENABLED` | backend | unset | `true`, only at step 4 |
| `DATABASE_URL` | backend, scheduler | staging Postgres | production Postgres |
| `ALLOWED_ORIGINS` | backend | staging frontend URL | production frontend URL |
| `NEXT_PUBLIC_API_URL` | frontend | staging backend URL | production backend URL |

Everything else (`ANTHROPIC_API_KEY`, `ZOYA_API_KEY`, `FINNHUB_API_KEY`,
`TELEGRAM_*`, `CLERK_*`) can hold the same values in both environments.
A single-user app can keep using the same Clerk development instance in production.

**Tip:** to stop copying values between services, put the shared ones in
*Project Settings → Shared Variables* for the production environment, then add
them to each service as `${{shared.ALPACA_KEY}}` and so on.

## Steps

1. **Get live Alpaca keys.** Log in at alpaca.markets, switch the dashboard
   from *Paper* to your *Live* account, and generate API keys there. Paper
   and live keys are different, and each only works against its own URL.

2. **Set the production variables** from the table above on the production
   backend and scheduler. Leave `LIVE_TRADING_ENABLED` unset. Make sure
   `CLERK_ISSUER` is set on the production backend, or its API is unauthenticated.
   Then deploy all three services (Cmd+K → *Deploy Latest Commit*).
   `NEXT_PUBLIC_API_URL` is baked in at build time, so the frontend needs a
   fresh deploy whenever it changes.

3. **Verify while still view-only.** Open production in the tradIm desktop app
   (or the browser):
   - The red banner reads **"LIVE ACCOUNT: order placement is disabled on the server"**.
   - The equity in the toolbar matches your Alpaca live dashboard.
   - The *Overview* page says "● Live trading".

   If you see PAPER instead, `ALPACA_BASE_URL` didn't reach the backend.

4. **Enable real orders.** Set `LIVE_TRADING_ENABLED=true` on the production
   backend and redeploy it. The banner changes to **"LIVE TRADING: orders use
   real money"**. Every order dialog now shows the real-money amount and needs
   a checkbox before it will submit.

To stop real trading immediately, delete `LIVE_TRADING_ENABLED` (or set it to
anything other than `true`) and redeploy the backend. Viewing keeps working.

## Things that behave differently with real money

- **Pattern day trader rule:** a margin account under $25k is limited to 3 day
  trades (buy + sell of the same stock on the same day) per rolling 5 business days.
- **Bracket orders** need whole shares (already enforced). Fractional sells are fine.
- **Orders outside market hours** queue until the open. The fill is recorded
  after the 16:45 ET reconcile job runs.
- **Staging data doesn't carry over:** production has its own database, so
  signals, performance history and the purification ledger start empty.
