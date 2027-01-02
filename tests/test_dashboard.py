from datetime import datetime, timezone
from decimal import Decimal

from dashboard import _json_safe, dashboard_data, health_check


class FakeStore:
    def dashboard_snapshot(self, limit=200):
        assert limit == 200
        return {
            "pending_orders": [{"symbol": "XRPUSD", "status": "pending", "_id": "hidden"}],
            "open_positions": [{"symbol": "LINKUSD", "status": "open"}],
            "closed_trades": [{
                "symbol": "XRPUSD", "net_pnl": 1.25, "pnl_currency": "USD"
            }],
            "manual_review": [{"symbol": "ADAUSD", "status": "manual_review"}],
            "crt_setups": [{"symbol": "XAUTUSD", "direction": "short"}],
            "tbs_candidates": [{"symbol": "XAUTUSD", "timeframe": "15m"}],
            "model1_candidates": [{"symbol": "XAUTUSD", "rr": 2.5}],
            "model1_diagnostics": [{"symbol": "XAUTUSD", "reason": "no_close_beyond_tbs_extreme"}],
            "sizing_candidates": [{"symbol": "XAUTUSD", "paper_position_created": False}],
            "summary": {
                "crt_setup_count": 1, "tbs_candidate_count": 1,
                "model1_candidate_count": 1, "sizing_candidate_count": 1,
                "pending_count": 1, "open_count": 1, "closed_count": 1,
                "manual_review_count": 1, "pnl_by_currency": {
                    "USD": {"trades": 1, "net_pnl": 1.25}
                }
            },
        }


def test_dashboard_data_exposes_all_paper_sections():
    payload = dashboard_data(FakeStore())
    assert len(payload["pending_orders"]) == 1
    assert payload["open_positions"][0]["symbol"] == "LINKUSD"
    assert payload["closed_trades"][0]["net_pnl"] == 1.25
    assert payload["manual_review"][0]["status"] == "manual_review"
    assert payload["crt_setups"][0]["direction"] == "short"
    assert payload["tbs_candidates"][0]["timeframe"] == "15m"
    assert payload["model1_candidates"][0]["rr"] == 2.5
    assert payload["model1_diagnostics"][0]["reason"] == "no_close_beyond_tbs_extreme"
    assert payload["sizing_candidates"][0]["paper_position_created"] is False
    assert payload["summary"]["crt_setup_count"] == 1
    assert payload["summary"]["tbs_candidate_count"] == 1
    assert payload["summary"]["model1_candidate_count"] == 1
    assert payload["summary"]["sizing_candidate_count"] == 1
    assert payload["summary"]["pnl_by_currency"]["USD"]["net_pnl"] == 1.25


def test_json_safe_converts_bson_friendly_values_and_hides_ids():
    payload = _json_safe({
        "_id": "internal",
        "created": datetime(2026, 12, 31, tzinfo=timezone.utc),
        "amount": Decimal("12.50"),
        "nested": [{"value": Decimal("0.25")}],
    })
    assert "_id" not in payload
    assert payload["created"].startswith("2026-12-31")
    assert payload["amount"] == 12.5
    assert payload["nested"][0]["value"] == 0.25



def test_koyeb_health_check_is_public_and_reports_paper_mode():
    assert health_check() == {
        "status": "healthy",
        "service": "paper-dashboard",
        "mode": "paper",
        "live_trading_enabled": False,
    }



def test_fetch_public_ticker_uses_delta_india_public_endpoint(monkeypatch):
    import dashboard

    class FakeResponse:
        def raise_for_status(self):
            return None

        def json(self):
            return {
                "success": True,
                "result": {
                    "symbol": "XRPUSD",
                    "close": 0.7425,
                    "mark_price": "0.7424",
                    "quotes": {"best_bid": "0.7423", "best_ask": "0.7426"},
                    "timestamp": 1798891000,
                },
            }

    calls = {}

    def fake_get(url, headers, timeout):
        calls.update(url=url, headers=headers, timeout=timeout)
        return FakeResponse()

    monkeypatch.setattr(dashboard.requests, "get", fake_get)
    ticker = dashboard.fetch_public_ticker("XRPUSD")

    assert calls["url"] == "https://api.india.delta.exchange/v2/tickers/XRPUSD"
    assert calls["timeout"] == 8
    assert ticker["last_price"] == 0.7425
    assert ticker["mark_price"] == "0.7424"
    assert ticker["best_bid"] == "0.7423"
    assert ticker["best_ask"] == "0.7426"
    assert ticker["read_only"] is True
