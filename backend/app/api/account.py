"""Account endpoints (read-only, signed Binance requests)."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException

from app.api.deps import CurrentUser
from app.config import settings
from app.exchange.client import BinanceAPIError, BinanceUnavailable, RateLimitExceeded
from app.services.runtime import get_market_data

router = APIRouter(prefix="/api/account", tags=["account"])


@router.get("/balances")
async def balances(_user: CurrentUser):
    """Spot balances from Binance (requires Read permission on the API key)."""
    if not settings.binance_configured:
        raise HTTPException(
            status_code=400,
            detail="Binance API keys are not configured (backend/.env). Paper Trading does not need them.",
        )
    md = get_market_data()
    try:
        all_balances = await md.rest.account_balances()
    except BinanceAPIError as exc:
        raise HTTPException(status_code=502, detail=f"Binance: {exc.message}") from exc
    except (BinanceUnavailable, RateLimitExceeded) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    nonzero = [b for b in all_balances if b.free > 0 or b.locked > 0]
    return {
        "source": "binance",
        "count": len(nonzero),
        "balances": [
            {"asset": b.asset, "free": b.free, "locked": b.locked} for b in nonzero
        ],
    }
