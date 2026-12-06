"""A process restart must not imply that the trading loop is running."""
import pytest

from app.database import SessionLocal
from app.services.settings import get_bot_state


@pytest.mark.parametrize("emergency", [False, True])
async def test_startup_resets_stale_running_state_preserving_emergency(monkeypatch, emergency):
    from app import main
    from app.bot import runner as runner_module
    from app.services import runtime

    market = object()
    monkeypatch.setattr(runtime, "_market_data", market)
    created = []
    captured = []
    def idle_runner(md):
        assert md is market
        created.append(md)
        return object()
    monkeypatch.setattr(runner_module, "BotRunner", idle_runner)
    monkeypatch.setattr(runner_module, "set_runner", captured.append)
    async with SessionLocal() as db:
        state = await get_bot_state(db)
        state.status = "running"
        state.emergency_stop = emergency
        await db.commit()
    await main._init_bot_runner()
    async with SessionLocal() as db:
        state = await get_bot_state(db)
        assert state.status == ("emergency_stopped" if emergency else "stopped")
        assert state.emergency_stop is emergency
        assert state.stopped_at is not None
    assert created == [market]
    assert len(captured) == 1
