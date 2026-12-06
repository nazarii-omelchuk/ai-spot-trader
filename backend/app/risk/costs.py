"""Shared spot cost model. Inputs are unadjusted market quotes, not fills."""
from __future__ import annotations

import math


def proceeds_per_quote(entry: float, exit_price: float, fee_bps: float, slippage_bps: float) -> float:
    """Net proceeds for one quote unit spent, with both fees and adverse fills."""
    if not all(math.isfinite(v) for v in (entry, exit_price, fee_bps, slippage_bps)) or entry <= 0:
        return float("nan")
    fee = fee_bps / 10_000.0
    slip = slippage_bps / 10_000.0
    return exit_price * (1 - slip) * (1 - fee) ** 2 / (entry * (1 + slip))


def net_risk_reward(entry: float, stop: float, target: float, fee_bps: float, slippage_bps: float) -> float | None:
    if not all(math.isfinite(v) for v in (entry, stop, target)) or not 0 < stop < entry < target:
        return None
    loss = 1 - proceeds_per_quote(entry, stop, fee_bps, slippage_bps)
    gain = proceeds_per_quote(entry, target, fee_bps, slippage_bps) - 1
    if not math.isfinite(loss + gain) or loss <= 0:
        return None
    return gain / loss


def target_for_net_rr(entry: float, stop: float, rr: float, fee_bps: float, slippage_bps: float) -> float:
    """Momentum target whose modeled net payoff matches the requested net RR."""
    coefficient = proceeds_per_quote(entry, 1.0, fee_bps, slippage_bps)
    if not math.isfinite(coefficient) or coefficient <= 0 or not 0 < stop < entry:
        raise ValueError("Invalid prices or costs")
    return (1 + rr * (1 - coefficient * stop)) / coefficient
