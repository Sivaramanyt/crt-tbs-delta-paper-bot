from market_data.delta_client import DeltaPublicClient


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload

    def raise_for_status(self):
        return None

    def json(self):
        return self.payload


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def get(self, url, params=None, timeout=None):
        self.calls.append((url, params, timeout))
        return FakeResponse(self.responses.pop(0))


def candle(t):
    return {
        "time": t, "open": 10, "high": 12, "low": 9,
        "close": 11, "volume": 1,
    }


def test_candles_are_sorted_oldest_first_and_deduplicated():
    session = FakeSession([{
        "success": True,
        "result": [candle(600), candle(300), candle(300)],
    }])
    client = DeltaPublicClient("https://api.india.delta.exchange", session=session)

    result = client.candles("XRPUSD", "5m", 0, 900)

    assert [row["time"] for row in result] == [300, 600]
    assert session.calls[0][1]["resolution"] == "5m"


def test_closed_candles_excludes_forming_candle():
    rows = [candle(0), candle(300), candle(600)]
    result = DeltaPublicClient.closed_candles(rows, "5m", now=899)

    assert [row["time"] for row in result] == [0, 300]


def test_closed_candles_includes_candle_when_interval_has_elapsed():
    rows = [candle(300)]
    result = DeltaPublicClient.closed_candles(rows, "5m", now=600)

    assert [row["time"] for row in result] == [300]


def test_invalid_resolution_is_rejected():
    client = DeltaPublicClient("https://api.india.delta.exchange")
    try:
        client.candles("XRPUSD", "7m", 0, 900)
    except ValueError as exc:
        assert "Unsupported resolution" in str(exc)
    else:
        raise AssertionError("unsupported resolution should fail")



def test_long_range_is_paged_and_boundary_candles_are_kept_once():
    session = FakeSession([
        {"success": True, "result": [candle(599400)]},
        {"success": True, "result": [candle(599700), candle(599400)]},
    ])
    client = DeltaPublicClient("https://api.india.delta.exchange", session=session)

    result = client.candles("XRPUSD", "5m", 0, 600000)

    assert len(session.calls) == 2
    assert [row["time"] for row in result] == [599400, 599700]
