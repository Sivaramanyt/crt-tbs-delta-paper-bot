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


from execution.paper_trader import (
    make_pending_limit_order, evaluate_pending_limit_order,
)


def pending_long_order():
    candidate = {
        "signal_candidate_id": "setup-a:signal-a",
        "setup_id": "setup-a",
        "symbol": "XRPUSD",
        "source_timeframe": "15m",
        "direction": "long",
        "confirmation_time": 900,
    }
    sizing = {
        "status": "sizing_candidate_only",
        "entry": "100",
        "stop": "98",
        "target": "104",
        "quantity": "2",
        "risk_cap": "5",
        "risk_currency": "USD",
        "estimated_total_risk": "4",
        "estimated_margin": "20",
        "contract_value": "1",
        "taker_fee_rate": "0.001",
    }
    return make_pending_limit_order(candidate, sizing, active_until=4500)


def test_option_b_order_stays_pending_until_a_later_candle_touches_entry():
    order = pending_long_order()
    untouched = evaluate_pending_limit_order(
        order, {"time": 1800, "open": 101, "high": 103, "low": 100.5, "close": 102}
    )
    assert untouched["status"] == "pending"
    assert untouched["last_evaluated_candle_time"] == 1800
    touched = evaluate_pending_limit_order(
        untouched, {"time": 2700, "open": 101, "high": 103, "low": 99.5, "close": 102}
    )
    assert touched["status"] == "open"
    assert touched["fill_price"] == "100"
    assert touched["fill_time"] == 2700
    assert touched["live_order_placed"] is False


def test_pending_order_does_not_fill_on_confirmation_candle():
    order = pending_long_order()
    unchanged = evaluate_pending_limit_order(
        order, {"time": 900, "open": 100, "high": 101, "low": 99, "close": 100}
    )
    assert unchanged["status"] == "pending"
    assert unchanged["last_evaluated_candle_time"] == 900


def test_pending_order_rejects_gap_through_stop_before_entry():
    order = pending_long_order()
    result = evaluate_pending_limit_order(
        order, {"time": 1800, "open": 97, "high": 99, "low": 96, "close": 98}
    )
    assert result["status"] == "invalidated"
    assert result["resolution_reason"] == "gap_through_stop"


def test_same_candle_entry_and_exit_touch_is_ambiguous_not_a_fill():
    order = pending_long_order()
    result = evaluate_pending_limit_order(
        order, {"time": 1800, "open": 101, "high": 105, "low": 97, "close": 102}
    )
    assert result["status"] == "ambiguous_same_candle"
    assert result["fill_price"] is None
    assert result["observed_fill_price"] == "100"


def test_pending_order_expires_at_end_of_crt_window():
    order = pending_long_order()
    result = evaluate_pending_limit_order(
        order, {"time": 3600, "open": 101, "high": 103, "low": 100.5, "close": 102}
    )
    assert result["status"] == "expired"
    assert result["resolution_reason"] == "crt_window_closed"


def test_gap_favorable_to_limit_fills_at_open_if_not_through_stop():
    order = pending_long_order()
    result = evaluate_pending_limit_order(
        order, {"time": 1800, "open": 99, "high": 100, "low": 98.5, "close": 99.5}
    )
    assert result["status"] == "filled"
    assert result["fill_price"] == "99"


from execution.paper_trader import evaluate_open_paper_position


def open_long_position():
    order = pending_long_order()
    order.update({
        "status": "open",
        "fill_price": "100",
        "fill_time": 1800,
        "last_evaluated_candle_time": 1800,
        "contract_value": "1",
        "taker_fee_rate": "0.001",
    })
    return order


def test_open_long_position_closes_at_target_and_calculates_net_pnl():
    position = open_long_position()
    result = evaluate_open_paper_position(
        position,
        {"time": 2700, "open": 101, "high": 105, "low": 100.5, "close": 104},
    )
    assert result["status"] == "closed"
    assert result["exit_price"] == "104"
    assert result["exit_reason"] == "take_profit"
    assert Decimal(result["gross_pnl"]) == Decimal("8")
    assert Decimal(result["entry_fee"]) == Decimal("0.2")
    assert Decimal(result["exit_fee"]) == Decimal("0.208")
    assert Decimal(result["net_pnl"]) == Decimal("7.592")
    assert result["live_order_placed"] is False


def test_open_long_position_closes_at_stop():
    result = evaluate_open_paper_position(
        open_long_position(),
        {"time": 2700, "open": 99, "high": 100, "low": 97, "close": 98},
    )
    assert result["status"] == "closed"
    assert result["exit_price"] == "98"
    assert result["exit_reason"] == "stop_loss"
    assert Decimal(result["net_pnl"]) < 0


def test_open_short_position_closes_at_target():
    position = open_long_position()
    position.update({
        "direction": "short",
        "fill_price": "100",
        "stop_price": "102",
        "target_price": "96",
    })
    result = evaluate_open_paper_position(
        position,
        {"time": 2700, "open": 99, "high": 100, "low": 95, "close": 97},
    )
    assert result["status"] == "closed"
    assert result["exit_price"] == "96"
    assert result["exit_reason"] == "take_profit"
    assert Decimal(result["net_pnl"]) > 0


def test_gap_through_long_stop_uses_adverse_open_price():
    result = evaluate_open_paper_position(
        open_long_position(),
        {"time": 2700, "open": 95, "high": 97, "low": 94, "close": 96},
    )
    assert result["status"] == "closed"
    assert result["exit_price"] == "95"
    assert result["exit_reason"] == "stop_gap"


def test_same_candle_stop_and_target_requires_manual_review():
    result = evaluate_open_paper_position(
        open_long_position(),
        {"time": 2700, "open": 100, "high": 105, "low": 97, "close": 101},
    )
    assert result["status"] == "manual_review"
    assert result["resolution_reason"] == "stop_and_target_touched_same_candle"
    assert "net_pnl" not in result


def test_open_position_ignores_fill_candle_and_duplicate_candles():
    position = open_long_position()
    same_candle = evaluate_open_paper_position(
        position,
        {"time": 1800, "open": 100, "high": 105, "low": 97, "close": 100},
    )
    assert same_candle["status"] == "open"
    assert same_candle["last_evaluated_candle_time"] == 1800
    duplicate = evaluate_open_paper_position(
        position,
        {"time": 1800, "open": 100, "high": 105, "low": 97, "close": 100},
    )
    assert duplicate["status"] == "open"


def test_short_pending_limit_fill_creates_open_position():
    candidate = {
        "signal_candidate_id": "setup-short:signal",
        "setup_id": "setup-short",
        "symbol": "XRPUSD",
        "source_timeframe": "15m",
        "direction": "short",
        "confirmation_time": 900,
    }
    sizing = {
        "status": "sizing_candidate_only",
        "entry": "100",
        "stop": "102",
        "target": "96",
        "quantity": "2",
        "risk_cap": "5",
        "risk_currency": "USD",
        "estimated_total_risk": "4",
        "estimated_margin": "20",
        "contract_value": "1",
        "taker_fee_rate": "0.001",
    }
    order = make_pending_limit_order(candidate, sizing, active_until=4500)
    result = evaluate_pending_limit_order(
        order, {"time": 1800, "open": 99, "high": 101, "low": 98, "close": 100}
    )
    assert result["status"] == "open"
    assert result["fill_price"] == "100"
