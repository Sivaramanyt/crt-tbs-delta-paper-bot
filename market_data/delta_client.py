"""Public-only Delta Exchange India market-data client.

The history endpoint returns newest candles first and supports at most 2,000
candles per request. This client normalizes ordering and pages long ranges.
"""
from datetime import datetime, timezone

import requests

RESOLUTION_SECONDS = {
    "5m": 300,
    "15m": 900,
    "4h": 14_400,
}
MAX_CANDLES_PER_REQUEST = 2_000
REQUIRED_CANDLE_FIELDS = {"time", "open", "high", "low", "close", "volume"}


class DeltaPublicClient:
    def __init__(self, base_url, timeout=15, session=None):
        self.base_url = base_url.rstrip("/")
        self.session = session or requests.Session()
        self.timeout = timeout

    def _get(self, path, params=None):
        response = self.session.get(
            self.base_url + path, params=params, timeout=self.timeout
        )
        response.raise_for_status()
        payload = response.json()
        if payload.get("success") is False:
            raise RuntimeError(f"Delta API error: {payload}")
        return payload.get("result", payload)

    def products(self):
        return self._get("/v2/products")

    def candles(self, symbol, resolution, start, end):
        """Fetch a bounded range, returning unique candles oldest-first."""
        if resolution not in RESOLUTION_SECONDS:
            raise ValueError(f"Unsupported resolution: {resolution}")
        start, end = int(start), int(end)
        if start < 0 or end <= start:
            raise ValueError("Candle range must have start >= 0 and end > start")

        step = RESOLUTION_SECONDS[resolution]
        # The endpoint caps each response at 2,000. Keep a small overlap so
        # boundary behavior cannot leave a gap; de-duplicate by candle time.
        page_span = (MAX_CANDLES_PER_REQUEST - 1) * step
        rows_by_time = {}
        page_start = start
        while page_start < end:
            page_end = min(end, page_start + page_span)
            rows = self._get(
                "/v2/history/candles",
                {
                    "symbol": symbol,
                    "resolution": resolution,
                    "start": page_start,
                    "end": page_end,
                },
            )
            if not isinstance(rows, list):
                raise ValueError("Delta candle response result must be a list")
            for row in rows:
                if not isinstance(row, dict) or not REQUIRED_CANDLE_FIELDS.issubset(row):
                    raise ValueError("Delta returned a candle with missing fields")
                candle = {key: row[key] for key in REQUIRED_CANDLE_FIELDS}
                candle["time"] = int(candle["time"])
                if start <= candle["time"] < end:
                    rows_by_time[candle["time"]] = candle
            page_start = page_end

        return [rows_by_time[t] for t in sorted(rows_by_time)]

    @staticmethod
    def closed_candles(rows, resolution, now=None):
        """Keep candles whose full interval has elapsed (timestamps are open times)."""
        if resolution not in RESOLUTION_SECONDS:
            raise ValueError(f"Unsupported resolution: {resolution}")
        now_epoch = int(now if now is not None else datetime.now(timezone.utc).timestamp())
        interval = RESOLUTION_SECONDS[resolution]
        return [row for row in rows if int(row["time"]) + interval <= now_epoch]
