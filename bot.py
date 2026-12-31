"""Scheduled public-data ingestion and paper-only CRT/TBS detection."""
import logging
from datetime import datetime, timezone

import pandas as pd
from dotenv import load_dotenv

from config import settings
from market_data.delta_client import DeltaPublicClient
from storage.state import Store
from strategy.processor import active_crt_setups, tbs_candidates, model1_candidates
from strategy.entry_engine import EntryState
from strategy.tbs import TBSSetup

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
                    if frame.empty:
                        continue
                    candidates = tbs_candidates(setup, frame, timeframe)
                    for candidate in candidates:
                        result = store.save_tbs_candidate_once(candidate)
                        if result.upserted_id is not None:
                            log.info(
                                "%s %s TBS candidate detected at %s",
                                symbol, timeframe, candidate["time"],
                            )
                        # Record the first 15M TBS in the durable entry state.
                        # 5M candidates remain observations until missed-entry
                        # timing is formally specified.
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

                # Evaluate Model #1 against the exact 15M TBS persisted in
                # EntryState, never a later independent TBS candidate.
                signals = []
                if entry_state.fifteen_tbs is not None and not fifteen.empty:
                    primary_tbs_frame = fifteen[
                        fifteen["time"] == entry_state.fifteen_tbs.time
                    ]
                    signals = model1_candidates(setup, primary_tbs_frame, fifteen)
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
                log.info(
                    "%s active %s CRT setup=%s confluence=%s",
                    symbol, setup["direction"], setup["setup_id"],
                    setup["confluence_valid"],
                )

        log.info(
            "Scan complete. mode=%s; TBS candidates are journaled for review; "
            "no paper entries or live orders were created.",
            settings.mode,
        )
    finally:
        if store:
            store.close()


if __name__ == "__main__":
    main()
