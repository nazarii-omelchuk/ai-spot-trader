"""Backtest API: run on live historical data, list and inspect results."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.api.deps import CurrentUser, DBSession
from app.backtest.service import run_and_save
from app.models import BacktestResult
from app.schemas import BotSettings
from app.services.runtime import try_get_market_data
from app.services.settings import get_bot_settings

router = APIRouter(prefix="/api/backtest", tags=["backtest"])


class BacktestRunRequest(BaseModel):
    symbol: str = Field("BTCUSDT", min_length=5, max_length=20, pattern=r"^[A-Z0-9]+USDT$")
    days: int = Field(30, ge=1, le=90)
    # 10 ≈ how often the live bot revisits one symbol (20 pairs / 30s cycle).
    # 1 = maximum fidelity (slow for long periods), up to 60 for quick scans.
    every_n_bars: int = Field(10, ge=1, le=60)
    initial_balance: float = Field(100.0, gt=0, le=1_000_000)
    name: str = Field("", max_length=128)


@router.post("/run")
async def run_backtest_endpoint(body: BacktestRunRequest, db: DBSession, _user: CurrentUser):
    md = try_get_market_data()
    if md is None:
        raise HTTPException(status_code=503, detail="Market data offline — cannot fetch history")

    settings = await get_bot_settings(db)
    try:
        row, report = await run_and_save(
            db,
            md,
            symbol=body.symbol,
            days=body.days,
            settings=settings,
            initial_balance=body.initial_balance,
            every_n_bars=body.every_n_bars,
            name=body.name,
        )
    except Exception as exc:  # noqa: BLE001 — surfaced as a clean 502
        raise HTTPException(status_code=502, detail=f"Backtest failed: {exc}") from exc

    return {
        "id": row.id,
        "name": row.name,
        "symbol": row.symbol,
        "created_at": row.created_at.isoformat(timespec="seconds"),
        **_report_dict(report),
    }


@router.get("/results")
async def list_results(db: DBSession, _user: CurrentUser, limit: int = 50):
    rows = (
        await db.scalars(select(BacktestResult).order_by(BacktestResult.id.desc()).limit(limit))
    ).all()
    return {
        "count": len(rows),
        "items": [
            {
                "id": r.id,
                "name": r.name,
                "symbol": r.symbol,
                "strategy": r.strategy,
                "start": r.start,
                "end": r.end,
                # Headline metrics only — trades/equity stay in the detail row.
                "metrics": {
                    k: v for k, v in r.metrics.items() if k not in ("trades", "equity_curve")
                },
                "created_at": r.created_at.isoformat(timespec="seconds"),
            }
            for r in rows
        ],
    }


@router.get("/results/{result_id}")
async def get_result(result_id: int, db: DBSession, _user: CurrentUser):
    row = await db.get(BacktestResult, result_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Backtest result not found")
    metrics = dict(row.metrics)
    trades = metrics.pop("trades", [])
    equity = metrics.pop("equity_curve", [])
    return {
        "id": row.id,
        "name": row.name,
        "symbol": row.symbol,
        "strategy": row.strategy,
        "start": row.start,
        "end": row.end,
        "params": row.params,
        "metrics": metrics,
        "trades": trades,
        "equity_curve": equity,
        "created_at": row.created_at.isoformat(timespec="seconds"),
    }


@router.delete("/results/{result_id}")
async def delete_result(result_id: int, db: DBSession, _user: CurrentUser):
    row = await db.get(BacktestResult, result_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Backtest result not found")
    await db.delete(row)
    await db.commit()
    return {"status": "ok", "deleted": result_id}


def _report_dict(report) -> dict:
    return {
        "metrics": {
            "period_start": report.period_start,
            "period_end": report.period_end,
            "initial_balance": report.initial_balance,
            "final_equity": report.final_equity,
            "total_return_pct": report.total_return_pct,
            "buy_hold_return_pct": report.buy_hold_return_pct,
            "total_trades": report.total_trades,
            "wins": report.wins,
            "losses": report.losses,
            "win_rate_pct": report.win_rate_pct,
            "profit_factor": report.profit_factor,
            "avg_rr": report.avg_rr,
            "max_drawdown_pct": report.max_drawdown_pct,
            "sharpe": report.sharpe,
            "bars_analyzed": report.bars_analyzed,
            "signals_generated": report.signals_generated,
        },
        "trades": report.trades,
        "equity_curve": report.equity_curve,
        "params": report.params,
    }
