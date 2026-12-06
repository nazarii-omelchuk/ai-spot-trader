"""Pure stop advancement shared by the runtime and historical simulator."""
from __future__ import annotations


def advance_stop(*, entry_price: float, stop_loss: float | None, initial_risk: float | None,
                 price: float, quantity: float, cost_basis: float, fee_bps: float = 10,
                 slippage_bps: float = 5, strategy_state: dict | None = None,
                 trailing_active: bool = False) -> tuple[float | None, bool, dict]:
    state = dict(strategy_state or {})
    if stop_loss is None or not initial_risk or initial_risk <= 0:
        return stop_loss, trailing_active, state
    if "trailing_start_rr" not in state:
        trailing_active = trailing_active or price >= entry_price + initial_risk
        return (max(stop_loss, price - 2 * initial_risk) if trailing_active else stop_loss), trailing_active, state
    state["high_watermark"] = max(float(state.get("high_watermark", entry_price)), price)
    denominator = quantity * (1 - fee_bps / 10000) * (1 - slippage_bps / 10000)
    breakeven = cost_basis / denominator if denominator > 0 else float("inf")
    if price >= entry_price + initial_risk * float(state.get("break_even_trigger_rr", 1)) and price >= breakeven:
        stop_loss = max(stop_loss, breakeven)
        state["break_even_active"] = True
    trailing_active = trailing_active or price >= entry_price + initial_risk * float(state["trailing_start_rr"])
    atr = float(state.get("atr", 0))
    if trailing_active and atr > 0:
        stop_loss = max(stop_loss, state["high_watermark"] - atr * float(state.get("trailing_distance_atr", 1)))
    return stop_loss, trailing_active, state
