# CRT-TBS Delta Paper Trading Bot

A research and paper-trading system for Delta Exchange India. This repository starts in **paper-only mode**. It does not submit real orders.

## Initial markets
- XRPUSD
- XAUTUSD
- DOGEUSD
- LINKUSD

BTCUSD is a reference market for optional SMT analysis, not an entry market. XAUT SMT may optionally use SI=F as an external reference; it is informational only.

## Strategy sequence
1. Confirm a 4H CRT using two fully closed candles (C1 then C2).
2. Require a valid 4H key-level confluence.
3. During the next valid CRT window, monitor 15M for TBS and Model #1 confirmation.
4. If the 15M entry is missed, first monitor the **same 15M TBS high/low** on 5M (fallback Option 1).
5. If Option 1 is also missed, look for a **fresh 5M TBS + Model #1** (fallback Option 2).
6. Maximum one paper trade per symbol per CRT setup. Expired/invalid setups cannot trigger entries.

## Safety
- `BOT_MODE=paper` is the only supported mode in this initial release.
- No Delta private API credentials are required or read by the paper executor.
- No live order placement implementation is included.
- Risk defaults are simulation settings only: USD 2 risk and 10x leverage.
- Leverage affects simulated margin, not the dollar risk budget.
- If contract metadata/minimum size makes risk exceed the configured budget, skip the trade.
- If a valid CRT-boundary target cannot provide at least 2R, skip rather than inventing a farther target.
- All decisions must use closed candles only. The latest forming candle must never be used.

## Deployment architecture
- GitHub Actions: scheduled scan every five minutes (UTC cron; runner delays are possible).
- MongoDB Atlas: durable bot state, setup state, and trade journal.
- Vercel: dashboard frontend.
- Koyeb: optional API service if a persistent backend is needed.
- Telegram: paper setup/trade notifications.

Only one scheduler should be active to avoid duplicate scans. The workflow uses concurrency protection and a MongoDB-backed idempotency key.

## Configuration
See `.env.example`. Secrets belong in GitHub Actions Secrets or the hosting provider's secret manager, never in source control.

## Development status
This is the initial project scaffold. Strategy rules, Delta public market-data adapter, chart API, dashboard, and deployment workflows are added and tested in subsequent commits. Do not interpret scaffold status as a validated trading strategy.

## Validation before any future Testnet phase
- Unit tests for candle closure, CRT, key levels, TBS, fallback order, risk sizing, and idempotency.
- Replay tests using historical candles without lookahead.
- Paper operation with real-time data and journal review.
- Testnet must be a separately approved later phase; production trading remains out of scope.
