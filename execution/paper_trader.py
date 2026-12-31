"""Paper-only trade validation and journal record construction."""
from datetime import datetime,timezone

def validate_trade(entry,stop,target,side,risk_usd):
    entry,stop,target=map(float,(entry,stop,target))
    if entry<=0 or risk_usd<=0: return False
    if side=="long" and not stop<entry<target: return False
    if side=="short" and not target<entry<stop: return False
    risk=abs(entry-stop)
    return risk>0 and abs(target-entry)/risk>=2.0

def make_trade(symbol,setup_id,side,entry,stop,target,quantity,risk_usd,timeframe,metadata=None):
    if not validate_trade(entry,stop,target,side,risk_usd):
        raise ValueError("Trade rejected: invalid geometry or reward/risk below 2R")
    return {"symbol":symbol,"setup_id":setup_id,"side":side,"entry":float(entry),
            "stop":float(stop),"target":float(target),"quantity":float(quantity),
            "risk_usd":float(risk_usd),"timeframe":timeframe,"status":"open",
            "metadata":metadata or {},"created_at":datetime.now(timezone.utc).isoformat()}


from decimal import Decimal, InvalidOperation, ROUND_CEILING, ROUND_FLOOR


def _decimal(value, field):
    try:
        result = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError(f"Invalid {field}") from None
    if not result.is_finite():
        raise ValueError(f"Invalid {field}")
    return result


def _snap_price(value, tick, rounding):
    units = (value / tick).to_integral_value(rounding=rounding)
    return units * tick


def size_paper_trade(signal, product, risk_budget, leverage, risk_currency="USD", size_step="1", min_size="1"):
    """Create a paper sizing preview for supported linear vanilla perpetuals.

    Risk includes gross stop loss plus estimated taker fees on entry and stop
    exit. Unsupported or incomplete product metadata fails closed.
    """
    from decimal import localcontext

    required = ("tick_size", "contract_value", "taker_commission_rate",
                "position_size_limit", "contract_type", "notional_type", "settling_asset")
    missing = [name for name in required if product.get(name) in (None, "")]
    if missing:
        raise ValueError("Missing product metadata: " + ", ".join(missing))
    if product.get("contract_type") != "perpetual_futures":
        raise ValueError("Only perpetual futures are supported for sizing")
    if product.get("notional_type") != "vanilla" or product.get("is_quanto") is True:
        raise ValueError("Only non-quanto vanilla contracts are supported")
    settlement = product.get("settling_asset")
    if not isinstance(settlement, dict) or not settlement.get("symbol"):
        raise ValueError("Missing product settlement currency metadata")
    if str(settlement["symbol"]).upper() != str(risk_currency).upper():
        raise ValueError(
            f"Risk currency {risk_currency} does not match product settlement currency {settlement['symbol']}"
        )
    if product.get("state") not in (None, "live"):
        raise ValueError("Product is not live")
    if product.get("trading_status") not in (None, "operational"):
        raise ValueError("Product is not operational")

    with localcontext() as ctx:
        ctx.prec = 36
        tick = _decimal(product["tick_size"], "tick_size")
        contract_value = _decimal(product["contract_value"], "contract_value")
        fee_rate = _decimal(product["taker_commission_rate"], "taker_commission_rate")
        risk_cap = _decimal(risk_budget, "risk_budget")
        leverage_value = _decimal(leverage, "leverage")
        step = _decimal(size_step, "size_step")
        minimum = _decimal(min_size, "min_size")
        max_size = _decimal(product["position_size_limit"], "position_size_limit")

        if min(tick, contract_value, risk_cap, leverage_value, step, minimum, max_size) <= 0:
            raise ValueError("Product sizing values, risk and leverage must be positive")
        if fee_rate < 0 or fee_rate >= 1:
            raise ValueError("Invalid taker commission rate")

        side = signal["direction"]
        entry_raw = _decimal(signal["entry"], "entry")
        stop_raw = _decimal(signal["stop"], "stop")
        target_raw = _decimal(signal["target"], "target")
        if side == "long":
            entry = _snap_price(entry_raw, tick, ROUND_CEILING)
            stop = _snap_price(stop_raw, tick, ROUND_FLOOR)
            target = _snap_price(target_raw, tick, ROUND_FLOOR)
            if not stop < entry < target:
                raise ValueError("Invalid long geometry after tick rounding")
        elif side == "short":
            entry = _snap_price(entry_raw, tick, ROUND_FLOOR)
            stop = _snap_price(stop_raw, tick, ROUND_CEILING)
            target = _snap_price(target_raw, tick, ROUND_CEILING)
            if not target < entry < stop:
                raise ValueError("Invalid short geometry after tick rounding")
        else:
            raise ValueError("direction must be long or short")

        unit_stop_loss = abs(entry - stop) * contract_value
        unit_fees = (entry + stop) * contract_value * fee_rate
        unit_risk = unit_stop_loss + unit_fees
        reward = abs(target - entry) * contract_value
        if unit_stop_loss <= 0 or reward <= 0 or reward / unit_stop_loss < Decimal("2"):
            raise ValueError("Tick-rounded target geometry is below 2R")
        if unit_risk <= 0:
            raise ValueError("Per-contract risk must be positive")

        raw_size = (risk_cap / unit_risk / step).to_integral_value(rounding=ROUND_FLOOR) * step
        size = min(raw_size, (max_size / step).to_integral_value(rounding=ROUND_FLOOR) * step)
        if size < minimum:
            raise ValueError("Minimum contract size would exceed the configured risk cap")

        gross_stop_loss = size * unit_stop_loss
        estimated_fees = size * unit_fees
        total_risk = gross_stop_loss + estimated_fees
        if total_risk > risk_cap:
            raise ValueError("Calculated size exceeds the configured risk cap")
        notional = entry * contract_value * size
        estimated_margin = notional / leverage_value

        return {
            "status": "sizing_candidate_only",
            "direction": side,
            "entry": str(entry),
            "stop": str(stop),
            "target": str(target),
            "quantity": str(size),
            "contract_value": str(contract_value),
            "tick_size": str(tick),
            "notional_type": product["notional_type"],
            "contract_type": product["contract_type"],
            "estimated_notional": str(notional),
            "estimated_margin": str(estimated_margin),
            "leverage_assumption": str(leverage_value),
            "risk_cap": str(risk_cap),
            "risk_currency": str(risk_currency).upper(),
            "estimated_gross_stop_loss": str(gross_stop_loss),
            "estimated_round_trip_taker_fees": str(estimated_fees),
            "estimated_total_risk": str(total_risk),
            "estimated_reward": str(size * reward),
            "taker_fee_rate": str(fee_rate),
            "position_size_limit": str(max_size),
            "size_step": str(step),
            "min_size": str(minimum),
        }


def make_pending_limit_order(signal_candidate, sizing, active_until, timeframe_seconds=900):
    """Build a simulated limit order that can fill only on a later closed candle."""
    if sizing.get("status") != "sizing_candidate_only":
        raise ValueError("A valid sizing preview is required before creating a paper order")
    direction = signal_candidate["direction"]
    if direction not in ("long", "short"):
        raise ValueError("Invalid order direction")
    return {
        "order_id": signal_candidate["signal_candidate_id"] + ":paper-limit",
        "setup_id": signal_candidate["setup_id"],
        "signal_candidate_id": signal_candidate["signal_candidate_id"],
        "symbol": signal_candidate["symbol"],
        "timeframe": signal_candidate.get("source_timeframe", "15m"),
        "direction": direction,
        "order_type": "limit_touch",
        "entry_price": str(sizing["entry"]),
        "stop_price": str(sizing["stop"]),
        "target_price": str(sizing["target"]),
        "quantity": str(sizing["quantity"]),
        "risk_cap": str(sizing["risk_cap"]),
        "risk_currency": sizing["risk_currency"],
        "estimated_total_risk": str(sizing["estimated_total_risk"]),
        "estimated_margin": str(sizing["estimated_margin"]),
        "contract_value": str(sizing["contract_value"]),
        "taker_fee_rate": str(sizing["taker_fee_rate"]),
        "confirmation_time": int(signal_candidate["confirmation_time"]),
        "active_until": int(active_until),
        "timeframe_seconds": int(timeframe_seconds),
        "last_evaluated_candle_time": int(signal_candidate["confirmation_time"]),
        "status": "pending",
        "fill_price": None,
        "fill_time": None,
        "resolution_reason": None,
        "paper_only": True,
        "live_order_placed": False,
    }


def evaluate_pending_limit_order(order, candle):
    """Advance a pending limit order using one fully closed candle.

    A later candle must touch the limit. If the same candle also touches the
    stop or target, intrabar ordering is unknowable, so the result is marked
    ambiguous and is not counted as a fill. A gap through the stop invalidates
    the order rather than inventing a fill.
    """
    if order.get("status") != "pending":
        return dict(order)
    result = dict(order)
    candle_time = int(candle["time"])
    if candle_time <= int(order["last_evaluated_candle_time"]):
        return result
    if candle_time >= int(order["active_until"]):
        result.update(
            status="expired",
            resolution_reason="crt_window_closed",
            last_evaluated_candle_time=candle_time,
        )
        return result

    entry = _decimal(order["entry_price"], "entry_price")
    stop = _decimal(order["stop_price"], "stop_price")
    target = _decimal(order["target_price"], "target_price")
    open_price = _decimal(candle["open"], "candle_open")
    high = _decimal(candle["high"], "candle_high")
    low = _decimal(candle["low"], "candle_low")
    if high < low or not low <= open_price <= high:
        raise ValueError("Invalid candle OHLC geometry")

    result["last_evaluated_candle_time"] = candle_time
    direction = order["direction"]
    if direction == "long":
        if open_price <= stop:
            result.update(status="invalidated", resolution_reason="gap_through_stop")
        elif low <= entry:
            fill_price = min(open_price, entry)
            if low <= stop or high >= target:
                result.update(
                    status="ambiguous_same_candle",
                    resolution_reason="entry_and_exit_level_touched_in_same_candle",
                    observed_fill_price=str(fill_price),
                    observed_fill_time=candle_time,
                )
            else:
                result.update(
                    status="open",
                    fill_price=str(fill_price),
                    fill_time=candle_time,
                    resolution_reason="later_candle_touched_limit",
                )
    elif direction == "short":
        if open_price >= stop:
            result.update(status="invalidated", resolution_reason="gap_through_stop")
        elif high >= entry:
            fill_price = max(open_price, entry)
            if high >= stop or low <= target:
                result.update(
                    status="ambiguous_same_candle",
                    resolution_reason="entry_and_exit_level_touched_in_same_candle",
                    observed_fill_price=str(fill_price),
                    observed_fill_time=candle_time,
                )
            else:
                result.update(
                    status="filled",
                    fill_price=str(fill_price),
                    fill_time=candle_time,
                    resolution_reason="later_candle_touched_limit",
                )
    else:
        raise ValueError("Invalid pending order direction")

    # The final candle in the active window is eligible for a touch before expiry.
    if result["status"] == "pending" and (
        candle_time + int(order["timeframe_seconds"]) >= int(order["active_until"])
    ):
        result.update(status="expired", resolution_reason="crt_window_closed")
    return result


def evaluate_open_paper_position(position, candle):
    """Evaluate one later closed candle for a paper position's stop or target.

    If both exit levels occur in one candle, ordering is unknowable and the
    position is moved to manual_review rather than fabricating an outcome.
    Fees use the verified linear contract value and taker rate snapshot.
    """
    if position.get("status") != "open":
        return dict(position)
    result = dict(position)
    candle_time = int(candle["time"])
    if candle_time <= int(position["fill_time"]):
        return result
    if candle_time <= int(position["last_evaluated_candle_time"]):
        return result

    entry = _decimal(position["fill_price"], "fill_price")
    stop = _decimal(position["stop_price"], "stop_price")
    target = _decimal(position["target_price"], "target_price")
    quantity = _decimal(position["quantity"], "quantity")
    contract_value = _decimal(position["contract_value"], "contract_value")
    fee_rate = _decimal(position["taker_fee_rate"], "taker_fee_rate")
    open_price = _decimal(candle["open"], "candle_open")
    high = _decimal(candle["high"], "candle_high")
    low = _decimal(candle["low"], "candle_low")
    if high < low or not low <= open_price <= high:
        raise ValueError("Invalid candle OHLC geometry")
    if min(entry, quantity, contract_value) <= 0 or fee_rate < 0 or fee_rate >= 1:
        raise ValueError("Invalid paper position accounting metadata")

    result["last_evaluated_candle_time"] = candle_time
    direction = position["direction"]
    exit_price = None
    exit_reason = None

    if direction == "long":
        stop_touched = low <= stop
        target_touched = high >= target
        if open_price <= stop:
            exit_price, exit_reason = open_price, "stop_gap"
        elif open_price >= target:
            exit_price, exit_reason = open_price, "target_gap"
        elif stop_touched and target_touched:
            result.update(
                status="manual_review",
                resolution_reason="stop_and_target_touched_same_candle",
            )
            return result
        elif stop_touched:
            exit_price, exit_reason = stop, "stop_loss"
        elif target_touched:
            exit_price, exit_reason = target, "take_profit"
        gross = (exit_price - entry) * quantity * contract_value if exit_price is not None else None
    elif direction == "short":
        stop_touched = high >= stop
        target_touched = low <= target
        if open_price >= stop:
            exit_price, exit_reason = open_price, "stop_gap"
        elif open_price <= target:
            exit_price, exit_reason = open_price, "target_gap"
        elif stop_touched and target_touched:
            result.update(
                status="manual_review",
                resolution_reason="stop_and_target_touched_same_candle",
            )
            return result
        elif stop_touched:
            exit_price, exit_reason = stop, "stop_loss"
        elif target_touched:
            exit_price, exit_reason = target, "take_profit"
        gross = (entry - exit_price) * quantity * contract_value if exit_price is not None else None
    else:
        raise ValueError("Invalid paper position direction")

    if exit_price is None:
        return result

    entry_fee = entry * quantity * contract_value * fee_rate
    exit_fee = exit_price * quantity * contract_value * fee_rate
    total_fees = entry_fee + exit_fee
    net = gross - total_fees
    result.update(
        status="closed",
        exit_price=str(exit_price),
        exit_time=candle_time,
        exit_reason=exit_reason,
        gross_pnl=str(gross),
        entry_fee=str(entry_fee),
        exit_fee=str(exit_fee),
        total_fees=str(total_fees),
        net_pnl=str(net),
        pnl_currency=position["risk_currency"],
        resolution_reason=exit_reason,
        paper_only=True,
        live_order_placed=False,
    )
    return result
