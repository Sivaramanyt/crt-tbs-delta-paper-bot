# CRT-TBS Delta Paper Trading Bot

A new standalone research and paper-trading project for Delta Exchange India.

## Initial markets
- XRPUSD
- XAUTUSD
- DOGEUSD
- LINKUSD

BTCUSD is an optional SMT reference only. SMT must never block an otherwise valid setup.

## Entry sequence
1. Confirm 4H CRT from two fully closed candles (C1 and C2).
2. Require valid 4H key-level confluence.
3. 15M is the primary TBS + Model #1 entry timeframe.
4. If the 15M entry is missed, 5M Option 1 reuses the same 15M TBS High/Low for confirmation.
5. If Option 1 is also missed, 5M Option 2 requires a fresh 5M TBS + its own Model #1 confirmation.
6. Maximum one paper trade per symbol per CRT setup.

## Safety
- This release is paper-only. BOT_MODE other than paper is rejected.
- No Delta private API or order-placement methods are implemented.
- No production trading keys are needed.
- Risk defaults are simulation settings: USD 2 per trade and 10x leverage.
- Leverage affects simulated margin, not dollar risk.
- Skip if sizing violates the risk cap or if target geometry is below 2R.
- Only closed candles may be used. Do not inspect a forming candle for a signal.

## Services
- GitHub Actions: scheduled scan every five minutes (UTC; schedule delays are possible).
- MongoDB Atlas: durable setup state and trade journal.
- Vercel: interactive dashboard (subsequent phase).
- Koyeb: optional API host (subsequent phase).
- Telegram: paper alerts (subsequent phase).

## Current implementation status
This is an initial foundation, not a validated complete strategy. Key-level confluence, exact TBS candle rules, MSS, tick/contract-aware sizing, chart API, dashboard, and full end-to-end journaling are follow-up phases.

Never enable live trading based on this scaffold. Validate strategy logic, data integrity, risk sizing, and paper results before considering Testnet.
