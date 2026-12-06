"""Shared execution accounting and single-process wallet serialization."""
from __future__ import annotations

import asyncio
import datetime as dt
import math
from weakref import WeakKeyDictionary

from app.models import Position, utcnow

_locks: WeakKeyDictionary = WeakKeyDictionary()


def execution_lock(mode: str) -> asyncio.Lock:
    loop = asyncio.get_running_loop()
    return _locks.setdefault(loop, {}).setdefault(mode, asyncio.Lock())


def initial_strategy_state(state: dict | None, opened_at: dt.datetime | None = None) -> dict:
    result = dict(state or {})
    bars = result.get("max_holding_bars")
    tf = str(result.get("confirm_timeframe", "5m"))
    if bars and tf[-1:] in {"m", "h", "d"}:
        seconds = int(tf[:-1]) * {"m": 60, "h": 3600, "d": 86400}[tf[-1]]
        result["max_hold_until"] = ((opened_at or utcnow()) + dt.timedelta(seconds=int(bars) * seconds)).isoformat()
    return result


def remaining_basis(position: Position) -> float:
    return position.remaining_cost_basis if position.remaining_cost_basis is not None else position.quote_spent


def entry_violation(*, price: float, quantity: float, cost_basis: float,
                    stop_loss: float, take_profit: float, fee_bps: float,
                    slippage_bps: float, min_net_rr: float | None = None,
                    max_risk_amount: float | None = None) -> str | None:
    """Recheck actual entry economics, including estimated exit friction."""
    values = (price, quantity, cost_basis, stop_loss, take_profit, fee_bps, slippage_bps)
    if not all(math.isfinite(value) for value in values) or quantity <= 0 or cost_basis <= 0:
        return "Invalid actual fill economics"
    if not 0 < stop_loss < price < take_profit:
        return "SL/TP do not bracket the actual fill"
    exit_factor = (1-fee_bps/10000)*(1-slippage_bps/10000)
    risk = cost_basis-quantity*stop_loss*exit_factor
    reward = quantity*take_profit*exit_factor-cost_basis
    if risk <= 0 or reward <= 0:
        return "Actual fill has no positive net reward/risk"
    if min_net_rr is not None and reward/risk + 1e-9 < min_net_rr:
        return "Actual fill net risk/reward is below the approved minimum"
    if max_risk_amount is not None and risk > max_risk_amount + 1e-8:
        return "Actual fill risk exceeds the approved amount"
    return None


def apply_exit(position: Position, consumed_qty: float, net_proceeds: float, reason: str) -> float:
    """Allocate the cost of the actually consumed base units, retaining dust."""
    if consumed_qty <= 0 or consumed_qty > position.quantity + 1e-8:
        raise ValueError("Executed quantity exceeds remaining position")
    before = position.quantity
    allocated = remaining_basis(position) * min(consumed_qty / before, 1)
    realized = net_proceeds - allocated
    position.quantity = max(0.0, round(before - consumed_qty, 12))
    position.remaining_cost_basis = max(0.0, remaining_basis(position) - allocated)
    position.realized_pnl = (position.realized_pnl or 0.0) + realized
    position.pnl = position.realized_pnl
    position.reason_close = reason
    position.updated_at = utcnow()
    if position.quantity <= 1e-12:
        position.quantity = 0.0
        position.remaining_cost_basis = 0.0
        position.status = "closed"
        position.closed_at = utcnow()
    return realized
