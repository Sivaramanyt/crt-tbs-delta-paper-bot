from execution.paper_trader import validate_trade

def test_valid_long_at_two_r():
    assert validate_trade(100,99,102,"long",2)

def test_less_than_two_r_rejected():
    assert not validate_trade(100,99,101.5,"long",2)

def test_valid_short_at_two_r():
    assert validate_trade(100,101,98,"short",2)



from execution.paper_trader import size_paper_trade
from decimal import Decimal


VANILLA_PRODUCT = {
    "symbol": "BTCUSD",
    "settling_asset": {"symbol": "USD"},
    "contract_type": "perpetual_futures",
    "notional_type": "vanilla",
    "contract_value": "0.001",
    "tick_size": "0.5",
    "taker_commission_rate": "0.0005",
    "position_size_limit": 1000,
    "state": "live",
    "trading_status": "operational",
    "is_quanto": False,
}


def test_contract_aware_sizing_includes_round_trip_taker_fees_and_margin():
    plan = size_paper_trade(
        {"direction": "long", "entry": "100", "stop": "99", "target": "102"},
        VANILLA_PRODUCT, risk_budget="0.01", leverage="10",
    )
    assert plan["status"] == "sizing_candidate_only"
    assert plan["quantity"] == "9"
    assert Decimal(plan["estimated_total_risk"]) <= Decimal("0.01")
    assert Decimal(plan["estimated_total_risk"]) == (
        Decimal(plan["estimated_gross_stop_loss"])
        + Decimal(plan["estimated_round_trip_taker_fees"])
    )
    assert Decimal(plan["estimated_margin"]) == Decimal("0.09")


def test_sizing_rounds_prices_adversely_to_product_tick():
    plan = size_paper_trade(
        {"direction": "long", "entry": "100.1", "stop": "99.9", "target": "102.9"},
        VANILLA_PRODUCT, risk_budget="0.01", leverage="10",
    )
    assert plan["entry"] == "100.5"
    assert plan["stop"] == "99.5"
    assert plan["target"] == "102.5"


def test_sizing_rejects_unsupported_inverse_and_quanto_products():
    inverse = {**VANILLA_PRODUCT, "notional_type": "inverse"}
    try:
        size_paper_trade(
            {"direction": "long", "entry": 100, "stop": 99, "target": 102},
            inverse, "1", "10",
        )
    except ValueError as exc:
        assert "vanilla" in str(exc)
    else:
        raise AssertionError("inverse product must fail closed")


def test_sizing_rejects_when_minimum_contract_exceeds_risk_cap():
    try:
        size_paper_trade(
            {"direction": "long", "entry": 100, "stop": 99, "target": 102},
            VANILLA_PRODUCT, "0.0001", "10",
        )
    except ValueError as exc:
        assert "Minimum contract size" in str(exc)
    else:
        raise AssertionError("oversized minimum contract must be rejected")


def test_sizing_requires_complete_product_metadata():
    product = {**VANILLA_PRODUCT}
    del product["contract_value"]
    try:
        size_paper_trade(
            {"direction": "long", "entry": 100, "stop": 99, "target": 102},
            product, "1", "10",
        )
    except ValueError as exc:
        assert "contract_value" in str(exc)
    else:
        raise AssertionError("missing contract value must fail closed")

def test_sizing_rejects_risk_currency_mismatch():
    try:
        size_paper_trade(
            {"direction": "long", "entry": 100, "stop": 99, "target": 102},
            VANILLA_PRODUCT, "100", "10", risk_currency="INR",
        )
    except ValueError as exc:
        assert "does not match" in str(exc)
    else:
        raise AssertionError("risk currency mismatch must fail closed")
