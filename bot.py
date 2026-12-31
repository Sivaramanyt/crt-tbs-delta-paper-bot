"""Scheduled public-data ingestion and paper-only CRT/TBS detection."""
import logging
from datetime import datetime, timezone

import pandas as pd
from dotenv import load_dotenv

from config import settings
from market_data.delta_client import DeltaPublicClient
from storage.state import Store
from strategy.processor import active_crt_setups, tbs_candidates, model1_candidates, model1_diagnostic, candles_after_checkpoint
from strategy.tbs import TBSSetup
from execution.paper_trader import (
    size_paper_trade, make_pending_limit_order, evaluate_pending_limit_order,
    evaluate_open_paper_position,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("crt-tbs-paper")


def main():
    load_dotenv()
    settings.validate()
    client = DeltaPublicClient(settings.base_url)

    payload = client.products()
    products = payload if isinstance(payload, list) else payload.get("result", [])
    by_symbol = {
        product.get("symbol"): product
        for product in products
        if isinstance(product, dict)
    }

    store = Store(settings.mongodb_uri, settings.mongodb_database) if settings.mongodb_uri else None
    if store:
        store.ping()
        log.info("MongoDB connection verified; candle and detection journaling enabled.")
    else:
        log.warning("MONGODB_URI is not configured; fetch-only mode. No persistent strategy scan.")

    now = int(datetime.now(timezone.utc).timestamp())
    lookback_seconds = 48 * 60 * 60
    start = now - lookback_seconds
    timeframes = ("4h", "15m", "5m")
    symbols = list(settings.markets)
    if settings.reference_market and settings.reference_market not in symbols:
        symbols.append(settings.reference_market)

    try:
        for symbol in symbols:
            if symbol not in by_symbol:
                log.warning("%s: product metadata missing; skipping candle fetch", symbol)
                continue
            product = by_symbol[symbol]
            log.info(
                "%s product_id=%s tick_size=%s contract_value=%s",
                symbol, product.get("id"), product.get("tick_size"),
                product.get("contract_value"),
            )
            for timeframe in timeframes:
                rows = client.candles(symbol, timeframe, start, now)
                closed = client.closed_candles(rows, timeframe, now)
                inserted = store.save_candles_once(symbol, timeframe, closed) if store else 0
                if store and closed:
                    checkpoint_id = f"ingestion:{symbol}:{timeframe}"
                    store.set_checkpoint(checkpoint_id, max(int(row["time"]) for row in closed))
                log.info(
                    "%s %s: fetched=%d closed=%d newly_persisted=%d",
                    symbol, timeframe, len(rows), len(closed), inserted,
                )

            # BTC is an optional SMT reference only; it is never a trade candidate.
            if not store or symbol == settings.reference_market:
                continue

            four_h = pd.DataFrame(store.candles_between(symbol, "4h", start, now))
            if four_h.empty:
                continue
            setups = active_crt_setups(symbol, four_h, now)
            fifteen = pd.DataFrame(store.candles_between(symbol, "15m", start, now))
            five = pd.DataFrame(store.candles_between(symbol, "5m", start, now))

            for setup in setups:
                store.save_setup_once(setup["setup_id"], setup)
                entry_state = store.get_or_create_entry_state(
                    setup["setup_id"], setup["direction"]
                )
                activation_event = f'{setup["setup_id"]}:setup_activated'
                if not entry_state.events:
                    entry_state.events.append("setup_activated")
                    store.save_entry_state_event(
                        entry_state, activation_event, "setup_activated",
                        setup["active_from"], {"symbol": symbol},
                    )

                for timeframe, frame in (("15m", fifteen), ("5m", five)):
                    checkpoint_id = f'strategy:{setup["setup_id"]}:{timeframe}'
                    last_processed = store.get_checkpoint(checkpoint_id)
                    new_candles = candles_after_checkpoint(
                        frame, timeframe, setup["active_from"],
                        setup["active_until"], last_processed,
                    )
                    if new_candles.empty:
                        # A gap means wait for the rolling public-data refresh;
                        # never jump the strategy cursor over missing candles.
                        expected = (
                            setup["active_from"] if last_processed is None
                            else int(last_processed) + (900 if timeframe == "15m" else 300)
                        )
                        if not frame.empty and int(frame["time"].max()) >= expected:
                            log.warning(
                                "%s %s strategy cursor waiting for candle at %s",
                                symbol, timeframe, expected,
                            )
                        continue

                    for candle_row in new_candles.itertuples(index=False):
                        one_candle = pd.DataFrame([candle_row._asdict()])
                        candidates = tbs_candidates(setup, one_candle, timeframe)
                        for candidate in candidates:
                            result = store.save_tbs_candidate_once(candidate)
                            if result.upserted_id is not None:
                                log.info(
                                    "%s %s TBS candidate detected at %s",
                                    symbol, timeframe, candidate["time"],
                                )
                            # Store the first primary 15M TBS in durable state.
                            # 5M observations do not trigger fallback transitions.
                            if timeframe == "15m" and entry_state.record_15m_tbs(
                                TBSSetup(
                                    direction=candidate["direction"],
                                    time=candidate["time"],
                                    high=candidate["high"],
                                    low=candidate["low"],
                                    close=candidate["close"],
                                    crt_high=candidate["crt_high"],
                                    crt_low=candidate["crt_low"],
                                )
                            ):
                                store.save_entry_state_event(
                                    entry_state,
                                    f'{setup["setup_id"]}:15m_tbs:{candidate["time"]}',
                                    "15m_tbs_marked",
                                    candidate["time"],
                                    {"high": candidate["high"], "low": candidate["low"]},
                                )
                        # Advance only after this candle's detection/journaling.
                        store.set_checkpoint(checkpoint_id, int(candle_row.time))
                    log.info(
                        "%s %s strategy cursor advanced through %s",
                        symbol, timeframe, int(new_candles.iloc[-1]["time"]),
                    )

                # Evaluate Model #1 against the exact 15M TBS persisted in
                # EntryState, never a later independent TBS candidate.
                signals = []
                processed_fifteen = pd.DataFrame()
                primary_cursor = store.get_checkpoint(
                    f'strategy:{setup["setup_id"]}:15m'
                )
                if (
                    entry_state.fifteen_tbs is not None
                    and not fifteen.empty
                    and primary_cursor is not None
                ):
                    # Never use a later confirmation candle beyond a gap-stopped
                    # strategy cursor, even if that candle is already in MongoDB.
                    processed_fifteen = fifteen[
                        fifteen["time"] <= int(primary_cursor)
                    ]
                    primary_tbs_frame = processed_fifteen[
                        processed_fifteen["time"] == entry_state.fifteen_tbs.time
                    ]
                    signals = model1_candidates(
                        setup, primary_tbs_frame, processed_fifteen
                    )
                    diagnostic = model1_diagnostic(
                        setup, primary_tbs_frame, processed_fifteen
                    )
                    if diagnostic:
                        store.save_model1_diagnostic(diagnostic)
                        log.info(
                            "%s Model #1 diagnostic: status=%s reason=%s "
                            "evaluated=%d best_rr=%s 5m_fallback=%s",
                            symbol, diagnostic["status"], diagnostic["reason"],
                            diagnostic["confirmation_candles_evaluated"],
                            diagnostic.get("best_rr"),
                            diagnostic["five_minute_fallback_status"],
                        )
                for candidate in signals:
                    result = store.save_signal_candidate_once(candidate)
                    if result.upserted_id is not None:
                        entry_state.events.append("15m_model1_signal_candidate")
                        store.save_entry_state_event(
                            entry_state,
                            candidate["signal_candidate_id"] + ":detected",
                            "15m_model1_signal_candidate",
                            candidate["confirmation_time"],
                            {"rr": candidate["rr"]},
                        )
                        log.info(
                            "%s 15m Model #1 signal candidate at %s (%.2fR)",
                            symbol, candidate["confirmation_time"], candidate["rr"],
                        )

                    # Size a research-only preview using the current public
                    # product metadata. This never creates a paper position.
                    product_snapshot = {
                        key: product.get(key) for key in (
                            "id", "symbol", "contract_type", "notional_type",
                            "contract_value", "contract_unit_currency", "tick_size",
                            "taker_commission_rate", "maker_commission_rate",
                            "position_size_limit", "state", "trading_status",
                            "is_quanto", "settling_asset",
                        )
                    }
                    try:
                        sizing = size_paper_trade(
                            {
                                "direction": candidate["direction"],
                                "entry": candidate["entry_reference"],
                                "stop": candidate["stop_reference"],
                                "target": candidate["target_reference"],
                            },
                            product,
                            risk_budget=settings.risk_budget,
                            risk_currency=settings.risk_currency,
                            leverage=settings.leverage,
                            size_step=str(product.get("size_step", "1")),
                            min_size=str(product.get("min_order_size", "1")),
                        )
                        log.info(
                            "%s paper sizing preview: qty=%s estimated_risk=%s %s",
                            symbol, sizing["quantity"], sizing["estimated_total_risk"],
                            sizing["risk_currency"],
                        )
                    except ValueError as exc:
                        sizing = {"status": "rejected", "reason": str(exc)}
                        log.warning("%s sizing preview rejected: %s", symbol, exc)

                    store.save_sizing_candidate(
                        setup["setup_id"],
                        {
                            "signal_candidate_id": candidate["signal_candidate_id"],
                            "symbol": symbol,
                            "source_timeframe": "15m",
                            "confirmation_time": candidate["confirmation_time"],
                            "product_metadata": product_snapshot,
                            "risk_sizing": sizing,
                            "paper_position_created": False,
                            "live_order_placed": False,
                        },
                    )
                    if sizing.get("status") == "sizing_candidate_only":
                        pending_order = make_pending_limit_order(
                            candidate, sizing, setup["active_until"], timeframe_seconds=900
                        )
                        store.save_pending_order_once(pending_order)

                # Option B: evaluate pending limit orders only against closed
                # 15M candles after the confirmation candle. A gap-stopped
                # cursor cannot be bypassed because processed_fifteen is
                # bounded by the durable contiguous cursor above.
                if not processed_fifteen.empty:
                    for pending in store.pending_paper_orders(setup["setup_id"]):
                        current_order = pending
                        later_candles = processed_fifteen[
                            processed_fifteen["time"] > int(
                                current_order["last_evaluated_candle_time"]
                            )
                        ].sort_values("time")
                        for candle_row in later_candles.itertuples(index=False):
                            advanced = evaluate_pending_limit_order(
                                current_order, candle_row._asdict()
                            )
                            expected_time = int(
                                current_order["last_evaluated_candle_time"]
                            )
                            saved = store.update_pending_order(
                                current_order["order_id"], expected_time, advanced
                            )
                            if saved.modified_count != 1:
                                # Another worker or a repeated run advanced it.
                                refreshed = store.paper_order(current_order["order_id"])
                                if refreshed:
                                    current_order = refreshed
                                break
                            current_order = advanced
                            log.info(
                                "%s paper order %s -> %s at candle %s (%s)",
                                symbol, current_order["order_id"],
                                current_order["status"], int(candle_row.time),
                                current_order.get("resolution_reason"),
                            )
                            if current_order["status"] != "pending":
                                break

                log.info(
                    "%s active %s CRT setup=%s confluence=%s",
                    symbol, setup["direction"], setup["setup_id"],
                    setup["confluence_valid"],
                )

            # A setup disappears from active_crt_setups at active_until.
            # Reconcile pending orders independently so they cannot remain
            # pending forever after the CRT window has closed.
            for pending in store.pending_paper_orders_for_symbol(symbol):
                if now < int(pending["active_until"]):
                    continue
                start_after_confirmation = int(pending["confirmation_time"]) + 900
                expiry_candles = pd.DataFrame(store.candles_between(
                    symbol, "15m", start_after_confirmation, int(pending["active_until"])
                ))
                if expiry_candles.empty:
                    continue
                contiguous = candles_after_checkpoint(
                    expiry_candles, "15m", start_after_confirmation,
                    int(pending["active_until"]),
                    int(pending["last_evaluated_candle_time"]),
                )
                current_order = pending
                for candle_row in contiguous.itertuples(index=False):
                    advanced = evaluate_pending_limit_order(
                        current_order, candle_row._asdict()
                    )
                    expected_time = int(current_order["last_evaluated_candle_time"])
                    saved = store.update_pending_order(
                        current_order["order_id"], expected_time, advanced
                    )
                    if saved.modified_count != 1:
                        refreshed = store.paper_order(current_order["order_id"])
                        if refreshed:
                            current_order = refreshed
                        break
                    current_order = advanced
                    log.info(
                        "%s expired-window paper order %s -> %s at candle %s",
                        symbol, current_order["order_id"], current_order["status"],
                        int(candle_row.time),
                    )
                    if current_order["status"] != "pending":
                        break

            # Manage already-filled positions independently of whether
            # their CRT setup is still active. Use the full persisted candle
            # history and stop at the first missing 15M candle.
            for position in store.open_paper_positions_for_symbol(symbol):
                first_after_fill = int(position["fill_time"]) + 900
                position_candles = pd.DataFrame(store.candles_between(
                    symbol, "15m", first_after_fill, now + 1
                ))
                if position_candles.empty:
                    continue
                contiguous = candles_after_checkpoint(
                    position_candles, "15m", first_after_fill, now + 900,
                    int(position["last_evaluated_candle_time"]),
                )
                current_position = position
                for candle_row in contiguous.itertuples(index=False):
                    advanced = evaluate_open_paper_position(
                        current_position, candle_row._asdict()
                    )
                    expected_time = int(
                        current_position["last_evaluated_candle_time"]
                    )
                    # Save the immutable closed-trade journal first. Its
                    # trade_id is unique, so a retry cannot duplicate it.
                    if advanced.get("status") == "closed":
                        store.save_trade_once(
                            current_position["order_id"],
                            {
                                **advanced,
                                "side": advanced["direction"],
                                "entry": advanced["fill_price"],
                                "exit": advanced["exit_price"],
                                "created_at": int(advanced["fill_time"]),
                                "closed_at": int(advanced["exit_time"]),
                            },
                        )
                    saved = store.update_open_position(
                        current_position["order_id"], expected_time, advanced
                    )
                    if saved.modified_count != 1:
                        break
                    current_position = advanced
                    log.info(
                        "%s paper position %s -> %s at candle %s (%s)",
                        symbol, current_position["order_id"],
                        current_position["status"], int(candle_row.time),
                        current_position.get("resolution_reason"),
                    )
                    if current_position["status"] != "open":
                        break

        log.info(
            "Scan complete. mode=%s; pending orders and paper positions reconciled; "
            "no live orders or exchange order calls were made.",
            settings.mode,
        )
    finally:
        if store:
            store.close()


if __name__ == "__main__":
    main()
