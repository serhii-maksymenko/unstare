"""Deterministic tests for 20-20-20 BreakTimer."""

from __future__ import annotations

from unstare.config.schema import BreakConfig
from unstare.domain.break_timer import BreakTimer


def test_break_triggers_and_completes() -> None:
    timer = BreakTimer(
        BreakConfig(enabled=True, work_interval_minutes=5, break_duration_seconds=20)
    )
    # 5 minutes = 300s of active screen time (in 5s steps).
    t = 0.0
    for _ in range(60):
        upd = timer.tick(t, tracking_active=True, user_present=True)
        t += 5.0
    upd = timer.tick(t, tracking_active=True, user_present=True)
    assert upd.active is True
    assert upd.command.visible is True
    assert upd.command.remaining_seconds == 20
    assert upd.command.total_seconds == 20
    assert upd.command.message == "Look 20 ft away"

    # Tick through 20s countdown.
    for _ in range(3):
        t += 5.0
        upd = timer.tick(t, tracking_active=True, user_present=True)
        assert upd.active is True

    t += 5.0
    upd = timer.tick(t, tracking_active=True, user_present=True)
    assert upd.active is False
    assert upd.completed is True


def test_break_skip_and_away_reset() -> None:
    timer = BreakTimer(
        BreakConfig(enabled=True, work_interval_minutes=5, break_duration_seconds=10)
    )
    upd = timer.trigger_now(100.0)
    assert upd.active is True

    skipped = timer.skip(102.0)
    assert skipped.active is False
    assert skipped.skipped is True

    # Accumulate 100s of work, then step away for 15s (>= 10s break_duration) -> resets to 300s.
    t = 102.0
    for _ in range(20):
        t += 5.0
        timer.tick(t, tracking_active=True, user_present=True)
    for _ in range(3):
        t += 5.0
        upd = timer.tick(t, tracking_active=True, user_present=False)
    assert upd.seconds_until_break == 300


def test_break_deferred_during_fullscreen_then_triggers_on_exit() -> None:
    timer = BreakTimer(
        BreakConfig(enabled=True, work_interval_minutes=5, break_duration_seconds=20)
    )
    t = 0.0
    for _ in range(62):
        upd = timer.tick(t, tracking_active=True, user_present=True, defer_break=True)
        assert upd.active is False
        assert upd.command.visible is False
        t += 5.0

    # Once fullscreen ends, the deferred break starts immediately.
    upd = timer.tick(t, tracking_active=True, user_present=True, defer_break=False)
    assert upd.active is True
    assert upd.command.visible is True
