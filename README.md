# CRT-TBS Delta Paper Trading Bot

A new standalone research and paper-trading project for Delta Exchange India.

## Initial markets
- XRPUSD
- XAUTUSD
- DOGEUSD
- LINKUSD

BTCUSD is an optional SMT reference only. SMT must never block an otherwise valid setup.

## Intended entry sequence
1. Confirm 4H CRT from two fully closed candles (C1 and C2).
2. Annotate the CRT with pre-existing 4H key-level confluence. The current detector records confluence as information; it does not yet enforce confluence as a trade gate.
3. 15M is the primary TBS + Model #1 entry timeframe.
4. If the 15M entry is missed, 5M Option 1 reuses the same 15M TBS High/Low for confirmation.
5. If Option 1 is also missed, 5M Option 2 requires a fresh 5M TBS + its own Model #1 confirmation.
6. Maximum one paper trade per symbol per CRT setup.

The exact screenshot-level Model #1 and TBS candle rules remain provisional and must be verified before strategy validation.

## Safety
- This release is paper-only. BOT_MODE other than paper is rejected.
- No Delta private API or order-placement methods are implemented.
- No production trading keys are needed.
- Risk defaults are simulation settings: USD 2 per trade and 10x leverage.
- Leverage affects simulated margin, not dollar risk.
- Skip if sizing violates the risk cap or if target geometry is below 2R.
- Only closed candles may be used. Do not inspect a forming candle for a signal.

## Current implementation status
- Public Delta product metadata and historical candle reads.
- 4H, 15M and 5M closed-candle ingestion, oldest-first ordering, and API pagination.
- Rolling 48-hour re-fetch to repair short data gaps.
- MongoDB idempotent candle storage and ingestion checkpoints when MONGODB_URI is configured.
- Initial 4H CRT detector, key-level annotation, and 15M → 5M fallback state machine.
- Active-window CRT scanning and idempotent journaling of 15M/5M TBS candidates.
- Provisional 15M primary Model #1 close-confirmation candidates, stored separately with duplicate protection and explicit review-only status.
- MongoDB-persisted entry-state snapshots and an idempotent per-setup event log; the first 15M TBS is retained across scheduled runs.
- Ordered entry fallback is enabled: 15M primary, 5M Option 1 reusing the original 15M TBS, then 5M Option 2 requiring a fresh 5M TBS. Each stage is activated only after the preceding eligible window is missed; a paper fill locks the CRT setup.
- The read-only dashboard exposes current entry-stage snapshots and event history separately from orders and trades.
- Per-CRT 15M/5M strategy cursors process newly closed candles chronologically and stop at the first data gap rather than skipping it.
- Basic paper-trade geometry validation and trade-journal storage helpers.
- Decimal-based contract-aware sizing previews for supported vanilla perpetuals, including adverse tick rounding, integer contract sizing, position-size caps, estimated taker fees and leverage-based margin estimates.
- Option B primary 15M paper limit orders: orders remain pending until a later fully closed candle touches the entry reference; confirmation-candle touches do not fill.
- Pending-order states are persisted idempotently. Gap-through-stop orders are invalidated; same-candle entry/exit ambiguity is not counted as a fill; unfilled orders expire at the end of the CRT window using contiguous, gap-safe candles.
- Filled paper positions are managed on later closed 15M candles. Stop/target exits, adverse stop gaps, entry/exit taker-fee estimates, gross/net PnL and settlement currency are journaled. Same-candle stop-and-target ambiguity is moved to manual review, not assigned a fabricated result.
- Risk budget currency must match the product settlement asset; missing or mismatched metadata is rejected rather than guessed.

The scanner evaluates closed 15M candles in chronological order, retains the first 15M TBS in a durable entry-state record, and evaluates Model #1 against that exact TBS. It journals the earliest qualifying primary signal candidate per CRT setup using the provisional close-beyond-TBS-extreme rule and a minimum 2R geometry check. MongoDB stores versioned state snapshots and idempotent state events. Product-aware sizing is fail-closed for inverse/quanto products, incomplete metadata, non-operational products, settlement-currency mismatches, and minimum contract sizes that exceed the risk cap. For Option B, a signal creates a durable simulated limit order that can fill only on a later closed 15M candle touching the entry reference. Favorable gaps fill at the candle open when still inside the stop boundary. A gap through the stop invalidates the pending order. If entry and either exit level occur in the same candle, the result is marked ambiguous rather than counted as a fill. Unfilled orders expire at the CRT window close, and expiry processing stops at candle gaps. A recorded simulated fill becomes an open paper position. Later closed 15M candles are checked for stop/target exits; stop gaps use the adverse candle open, target gaps use the observed open, and same-candle stop/target touches are sent to manual review. Closed trades are persisted idempotently with gross PnL, entry and exit taker-fee estimates, net PnL and settlement currency. Positions stop processing at the first missing candle rather than skipping data gaps. The 5M fallback sequence is implemented and enabled in the paper worker. Its behavior must still be observed in forward paper monitoring before any strategy-performance claim. Exact screenshot-level TBS/Model #1 rules remain provisional.

## Read-only dashboard

A separate FastAPI dashboard service reads the MongoDB paper journal and displays:
- Pending simulated limit orders and their entry/stop/target levels.
- Open paper positions.
- Closed trades, gross PnL, estimated fees and net PnL grouped by settlement currency.
- Manual-review cases where candle data does not establish a safe exit sequence.
- Counts for each lifecycle state and a paper-only safety banner.

The dashboard never calls Delta order endpoints and exposes no write or trade-control routes. HTTP Basic authentication is required. Configure `DASHBOARD_USERNAME` and `DASHBOARD_PASSWORD` before deployment; the app returns HTTP 503 if either is missing. Keep the dashboard service private and use a strong unique password.

For a separate Koyeb Web Service, use the repository branch containing this dashboard, build command `pip install -r requirements.txt`, and run command `uvicorn dashboard:app --host 0.0.0.0 --port 8000`. Set `MONGODB_URI`, `MONGODB_DATABASE`, `DASHBOARD_USERNAME`, and `DASHBOARD_PASSWORD` as service environment variables. Do not put credentials in the repository. The scheduled GitHub Actions worker remains separate and continues to ingest public data and manage paper records.

## Services
- GitHub Actions: scheduled scan every five minutes (UTC; schedule delays are possible).
- MongoDB Atlas: durable candle storage, checkpoints, setup state and trade journal helpers. Add `MONGODB_URI` as a GitHub Actions repository secret to enable persistence.
- Vercel: interactive dashboard (subsequent phase).
- Koyeb: optional API host (subsequent phase).
- Telegram: paper alerts (subsequent phase).

Never enable live trading based on this scaffold. Validate strategy logic, data integrity, risk sizing, and paper results before considering Testnet.
