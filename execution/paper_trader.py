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
