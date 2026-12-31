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
            "summary": {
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
