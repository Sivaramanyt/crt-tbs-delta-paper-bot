"""Scheduled public-data ingestion and paper-only CRT/TBS detection."""
import logging
from datetime import datetime, timezone

import pandas as pd
from dotenv import load_dotenv

from config import settings
from market_data.delta_client import DeltaPublicClient
from storage.state import Store
from strategy.processor import (
    active_crt_setups, tbs_candidates, model1_candidates, model1_diagnostic,
    fallback_model1_candidates, candles_after_checkpoint,
)
from strategy.tbs import TBSSetup
from strategy.entry_engine import EntryState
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

                # Build the contiguous processed candle frames for each timeframe.
                processed_fifteen = pd.DataFrame()
                processed_five = pd.DataFrame()
                primary_cursor = store.get_checkpoint(
                    f'strategy:{setup["setup_id"]}:15m'
                )
                fallback_cursor = store.get_checkpoint(
                    f'strategy:{setup["setup_id"]}:5m'
                )
                if not fifteen.empty and primary_cursor is not None:
                    processed_fifteen = fifteen[
                        fifteen["time"] <= int(primary_cursor)
                    ]
                if not five.empty and fallback_cursor is not None:
                    processed_five = five[
                        five["time"] <= int(fallback_cursor)
                    ]

                primary_tbs_frame = pd.DataFrame()
                if entry_state.fifteen_tbs is not None and not processed_fifteen.empty:
                    primary_tbs_frame = processed_fifteen[
                        processed_fifteen["time"] == entry_state.fifteen_tbs.time
                    ]

                signals = []
                primary_confirmation_frame = pd.DataFrame()
                if entry_state.stage == "15m_primary" and not primary_tbs_frame.empty:
                    # The primary Model #1 gets the first completed 15M candle
                    # after the marked TBS. Later 15M candles belong to fallback
                    # monitoring, not an indefinitely extended primary window.
                    primary_confirmation_frame = processed_fifteen[
                        processed_fifteen["time"] > int(entry_state.fifteen_tbs.time)
                    ].sort_values("time").head(1)
                    signals = model1_candidates(
                        setup, primary_tbs_frame, primary_confirmation_frame
                    )
                    diagnostic = model1_diagnostic(
                        setup, primary_tbs_frame, primary_confirmation_frame
                    )
                    if diagnostic:
                        store.save_model1_diagnostic(diagnostic)
                        log.info(
                            "%s Model #1 diagnostic: status=%s reason=%s evaluated=%d best_rr=%s",
                            symbol, diagnostic["status"], diagnostic["reason"],
                            diagnostic["confirmation_candles_evaluated"],
                            diagnostic.get("best_rr"),
                        )
                elif (
                    entry_state.stage == "5m_fallback_1"
                    and not primary_tbs_frame.empty
                    and not processed_five.empty
                ):
                    # Fallback 1 is the first eligible closed 5M confirmation
                    # using the original 15M TBS. If it is missed, fallback 2
                    # starts from the next 5M candle and requires a fresh TBS.
                    first_fallback_candle = processed_five[
                        processed_five["time"] >= int(entry_state.stage_activated_at or setup["active_from"])
                    ].sort_values("time").head(1)
                    signals = fallback_model1_candidates(
                        setup, primary_tbs_frame, first_fallback_candle,
                        "5m_fallback_1", min_rr=2.0,
                        after_time=entry_state.stage_activated_at,
                    )
                elif entry_state.stage == "5m_fallback_2" and not processed_five.empty:
                    signals = fallback_model1_candidates(
                        setup, processed_five, processed_five,
                        "5m_fallback_2", min_rr=2.0,
                        after_time=entry_state.stage_activated_at,
                    )

                for candidate in signals:
                    store.save_signal_candidate_once(candidate)
                    log.info(
                        "%s %s Model #1 signal candidate at %s (%.2fR)",
                        symbol, candidate["entry_stage"], candidate["confirmation_time"],
                        candidate["rr"],
                    )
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
                    except ValueError as exc:
                        sizing = {"status": "rejected", "reason": str(exc)}
                        log.warning("%s %s sizing rejected: %s", symbol, candidate["entry_stage"], exc)

                    store.save_sizing_candidate(
                        setup["setup_id"],
                        {
                            "signal_candidate_id": candidate["signal_candidate_id"],
                            "symbol": symbol,
                            "source_timeframe": candidate.get("source_timeframe", "15m"),
                            "entry_stage": candidate.get("entry_stage", "15m_primary"),
                            "confirmation_time": candidate["confirmation_time"],
                            "product_metadata": product_snapshot,
                            "risk_sizing": sizing,
                            "paper_position_created": False,
                            "live_order_placed": False,
                        },
                    )
                    if sizing.get("status") == "sizing_candidate_only":
                        interval = 300 if candidate.get("source_timeframe") == "5m" else 900
                        pending_order = make_pending_limit_order(
                            candidate, sizing, setup["active_until"],
                            timeframe_seconds=interval,
                        )
                        pending_order["entry_stage"] = candidate.get(
                            "entry_stage", "15m_primary"
                        )
                        store.save_pending_order_once(pending_order)

                # If the first eligible same-level 5M fallback candle closes
                # without a sizeable paper order, activate the fresh-5M-TBS
                # fallback. A pending order or manual-review outcome blocks it.
                if (
                    entry_state.stage == "5m_fallback_1"
                    and not store.pending_paper_orders(setup["setup_id"])
                    and not store.has_manual_review_orders(setup["setup_id"])
                ):
                    eligible_five = processed_five[
                        processed_five["time"] >= int(entry_state.stage_activated_at or setup["active_from"])
                    ].sort_values("time")
                    if not eligible_five.empty:
                        missed_time = int(eligible_five.iloc[0]["time"])
                        old_stage = entry_state.stage
                        activation_time = missed_time + 300
                        entry_state.fallback1_missed(activation_time)
                        saved_state = store.save_entry_state_event(
                            entry_state,
                            f'{setup["setup_id"]}:5m_fallback_1_missed:{missed_time}',
                            "5m_fallback_1_missed", missed_time,
                            {"reason": "first_same_level_5m_confirmation_closed_without_pending_order"},
                            expected_stage=old_stage,
                        )
                        if not saved_state:
                            entry_state = store.get_or_create_entry_state(
                                setup["setup_id"], setup["direction"]
                            )
                        else:
                            log.info(
                                "%s 5M same-level fallback missed; fresh 5M TBS fallback activated at %s",
                                symbol, activation_time,
                            )

                # If the first post-TBS 15M candle closed without a valid,
                # sizeable primary paper order, the primary opportunity is missed.
                # Activate 5M fallback 1 from the next 5M candle boundary.
                if (
                    entry_state.stage == "15m_primary"
                    and not primary_confirmation_frame.empty
                    and not store.pending_paper_orders(setup["setup_id"])
                ):
                    missed_candle = primary_confirmation_frame.iloc[0]
                    missed_time = int(missed_candle["time"])
                    activation_time = missed_time + 900
                    old_stage = entry_state.stage
                    entry_state.mark_15m_missed(activation_time)
                    saved_state = store.save_entry_state_event(
                        entry_state,
                        f'{setup["setup_id"]}:15m_entry_missed:{missed_time}',
                        "15m_entry_missed", missed_time,
                        {"reason": "first_15m_confirmation_window_closed_without_pending_order"},
                        expected_stage=old_stage,
                    )
                    if not saved_state:
                        entry_state = store.get_or_create_entry_state(
                            setup["setup_id"], setup["direction"]
                        )
                    else:
                        log.info(
                            "%s 15M primary window missed; 5M same-level fallback activated at %s",
                            symbol, activation_time,
                        )

                # Option A: only the first fully closed candle after a signal
                # can fill its simulated limit. If untouched, advance to the
                # next fallback stage. Ambiguous candles remain manual review.
                for pending in store.pending_paper_orders(setup["setup_id"]):
                    order_tf = pending.get("timeframe", "15m")
                    candle_frame = processed_five if order_tf == "5m" else processed_fifteen
                    if candle_frame.empty:
                        continue
                    later = candle_frame[
                        candle_frame["time"] > int(pending["last_evaluated_candle_time"])
                    ].sort_values("time")
                    if later.empty:
                        continue
                    candle_row = next(later.itertuples(index=False))
                    candle = candle_row._asdict()
                    advanced = evaluate_pending_limit_order(pending, candle)
                    if advanced["status"] == "pending":
                        advanced.update(
                            status="missed",
                            resolution_reason="next_closed_candle_did_not_fill",
                        )
                    elif advanced["status"] == "ambiguous_same_candle":
                        advanced["status"] = "manual_review"
                    expected_time = int(pending["last_evaluated_candle_time"])
                    saved = store.update_pending_order(
                        pending["order_id"], expected_time, advanced
                    )
                    if saved.modified_count != 1:
                        continue

                    old_stage = entry_state.stage
                    interval = 300 if order_tf == "5m" else 900
                    event_time = int(candle["time"])
                    if advanced["status"] == "open":
                        changed = entry_state.paper_filled()
                        if changed:
                            saved_state = store.save_entry_state_event(
                                entry_state,
                                f'{setup["setup_id"]}:paper_filled:{pending["order_id"]}',
                                "paper_entry_filled", event_time,
                                {"order_id": pending["order_id"], "entry_stage": pending.get("entry_stage")},
                                expected_stage=old_stage,
                            )
                            if not saved_state:
                                entry_state = store.get_or_create_entry_state(
                                    setup["setup_id"], setup["direction"]
                                )
                    elif advanced["status"] == "missed" or advanced["status"] == "invalidated":
                        if old_stage == "15m_primary":
                            entry_state.mark_15m_missed(event_time + interval)
                            event_type = "15m_entry_missed"
                        elif old_stage == "5m_fallback_1":
                            entry_state.fallback1_missed(event_time + interval)
                            event_type = "5m_fallback_1_missed"
                        else:
                            event_type = None
                        if event_type:
                            saved_state = store.save_entry_state_event(
                                entry_state,
                                f'{setup["setup_id"]}:{event_type}:{event_time}',
                                event_type, event_time,
                                {"order_id": pending["order_id"], "reason": advanced.get("resolution_reason")},
                                expected_stage=old_stage,
                            )
                            if not saved_state:
                                entry_state = store.get_or_create_entry_state(
                                    setup["setup_id"], setup["direction"]
                                )
                    log.info(
                        "%s %s paper attempt %s -> %s at %s (%s)",
                        symbol, pending.get("entry_stage"), pending["order_id"],
                        advanced["status"], event_time, advanced.get("resolution_reason"),
                    )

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
                order_tf = pending.get("timeframe", "15m")
                interval = 300 if order_tf == "5m" else 900
                start_after_confirmation = int(pending["confirmation_time"]) + interval
                expiry_candles = pd.DataFrame(store.candles_between(
                    symbol, order_tf, start_after_confirmation, int(pending["active_until"])
                ))
                if expiry_candles.empty:
                    continue
                contiguous = candles_after_checkpoint(
                    expiry_candles, order_tf, start_after_confirmation,
                    int(pending["active_until"]),
                    int(pending["last_evaluated_candle_time"]),
                ).head(1)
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

            # Close unfinished entry states whose CRT window has expired.
            # Pending orders are reconciled above; ambiguous fills stay visible
            # in manual review and are deliberately not auto-advanced.
            for document in store.unfinished_entry_states_for_symbol(symbol):
                active_until = document.get("active_until")
                setup_id = document["setup_id"]
                if active_until is None or now < int(active_until):
                    continue
                if store.pending_paper_orders(setup_id) or store.has_manual_review_orders(setup_id):
                    continue
                state = EntryState.from_document(document)
                old_stage = state.stage
                if not state.expire():
                    continue
                saved_state = store.save_entry_state_event(
                    state,
                    f"{setup_id}:entry_window_expired:{int(active_until)}",
                    "entry_window_expired", int(active_until),
                    {"reason": "crt_entry_window_closed"},
                    expected_stage=old_stage,
                )
                if not saved_state:
                    log.info("%s entry expiry CAS lost for %s; another scan updated it", symbol, setup_id)
                else:
                    log.info("%s entry lifecycle expired for %s", symbol, setup_id)

            # Manage already-filled positions independently of whether
            # their CRT setup is still active. Use the full persisted candle
            # history and stop at the first missing 15M candle.
            for position in store.open_paper_positions_for_symbol(symbol):
                position_tf = position.get("timeframe", "15m")
                position_interval = 300 if position_tf == "5m" else 900
                first_after_fill = int(position["fill_time"]) + position_interval
                position_candles = pd.DataFrame(store.candles_between(
                    symbol, position_tf, first_after_fill, now + 1
                ))
                if position_candles.empty:
                    continue
                contiguous = candles_after_checkpoint(
                    position_candles, position_tf, first_after_fill,
                    now + position_interval, int(position["last_evaluated_candle_time"]),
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
