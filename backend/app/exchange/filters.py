"""Symbol exchange filters: LOT_SIZE, PRICE_FILTER, NOTIONAL + rounding."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal, InvalidOperation


class FilterError(ValueError):
    """Order value violates an exchange filter."""


@dataclass(slots=True, frozen=True)
class SymbolInfo:
    symbol: str
    status: str
    base_asset: str
    quote_asset: str
    tick_size: float
    step_size: float
    min_qty: float
    max_qty: float
    min_notional: float
    oco_allowed: bool = False
    order_types: tuple[str, ...] = ()

    @property
    def tradable(self) -> bool:
        return self.status == "TRADING"


def _extract_float(filters: list[dict], filter_type: str, key: str, default: float = 0.0) -> float:
    for f in filters:
        if f.get("filterType") == filter_type:
            try:
                return float(f[key])
            except (KeyError, TypeError, ValueError):
                return default
    return default


def parse_symbol_info(raw: dict) -> SymbolInfo:
    """Parse one entry of GET /api/v3/exchangeInfo."""
    filters = raw.get("filters", [])
    return SymbolInfo(
        symbol=raw["symbol"],
        status=raw.get("status", ""),
        base_asset=raw.get("baseAsset", ""),
        quote_asset=raw.get("quoteAsset", ""),
        tick_size=_extract_float(filters, "PRICE_FILTER", "tickSize", 0.01),
        step_size=_extract_float(filters, "LOT_SIZE", "stepSize", 0.00001),
        min_qty=_extract_float(filters, "LOT_SIZE", "minQty", 0.0),
        max_qty=_extract_float(filters, "LOT_SIZE", "maxQty", 0.0),
        min_notional=max(
            _extract_float(filters, "NOTIONAL", "minNotional", 0.0),
            _extract_float(filters, "MIN_NOTIONAL", "minNotional", 0.0),
        ),
        oco_allowed=bool(raw.get("ocoAllowed", False)),
        order_types=tuple(raw.get("orderTypes", [])),
    )


def round_step(value: float, step: float, mode: str = "floor") -> float:
    """Quantize a value to the exchange step size (avoid float repr noise)."""
    if step <= 0:
        return value
    try:
        d_value = Decimal(str(value))
        d_step = Decimal(str(step))
        quantized = (d_value / d_step).to_integral_value(
            rounding=ROUND_DOWN if mode == "floor" else ROUND_HALF_UP
        )
        return float(quantized * d_step)
    except (InvalidOperation, ValueError):
        return value


def validate_and_round_quantity(info: SymbolInfo, quantity: float) -> float:
    """Round quantity down to step and validate LOT_SIZE."""
    if quantity <= 0:
        raise FilterError("Quantity must be positive")
    rounded = round_step(quantity, info.step_size, "floor")
    if rounded < info.min_qty:
        raise FilterError(
            f"Quantity {rounded} < minQty {info.min_qty} for {info.symbol}"
        )
    if info.max_qty > 0 and rounded > info.max_qty:
        raise FilterError(
            f"Quantity {rounded} > maxQty {info.max_qty} for {info.symbol}"
        )
    return rounded


def validate_price(info: SymbolInfo, price: float) -> float:
    """Round price to tick (half-up) and validate positivity."""
    if price <= 0:
        raise FilterError("Price must be positive")
    return round_step(price, info.tick_size, "round")


def validate_notional(info: SymbolInfo, quantity: float, price: float) -> float:
    """Return rounded notional; raise if below the exchange minimum."""
    notional = round_step(quantity * price, 0.01, "floor")
    if info.min_notional > 0 and notional < info.min_notional:
        raise FilterError(
            f"Notional {notional} < minNotional {info.min_notional} for {info.symbol}"
        )
    return notional
