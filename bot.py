"""Scheduled public-data ingestion for the paper-only CRT-TBS project."""
import logging
from datetime import datetime, timezone

from dotenv import load_dotenv

from config import settings
from market_data.delta_client import DeltaPublicClient, RESOLUTION_SECONDS
from storage.state import Store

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
        log.info("MongoDB connection verified; candle persistence enabled.")
    else:
        log.warning("MONGODB_URI is not configured; running read-only fetch without persistence.")

    # Re-fetch a rolling window each run. This repairs short gaps after transient
    # workflow/API failures; MongoDB unique keys make repeated inserts harmless.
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
        log.info(
            "Public candle ingestion completed. mode=%s; no positions or orders were submitted.",
            settings.mode,
        )
    finally:
        if store:
            store.close()


if __name__ == "__main__":
    main()
