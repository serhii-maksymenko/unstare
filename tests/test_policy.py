"""Deterministic tests for auto-pause PolicyEvaluator."""

from __future__ import annotations

from unstare.config.schema import PolicyConfig
from unstare.domain.models import DesktopState, FullscreenBehavior, PauseReason
from unstare.domain.policy import PolicyEvaluator, is_within_active_hours


def _state(**overrides: object) -> DesktopState:
    base = DesktopState(timestamp=100.0, local_hour=14, local_minute=0)
    return DesktopState(**{**base.__dict__, **overrides})  # type: ignore[arg-type]


def test_policy_priority_order() -> None:
    ev = PolicyEvaluator(
        PolicyConfig(
            idle_timeout_seconds=60,
            fullscreen_behavior=FullscreenBehavior.PAUSE,
        )
    )
    assert (
        ev.evaluate(_state(), consent_granted=False, manual_paused=False) == PauseReason.NO_CONSENT
    )
    assert (
        ev.evaluate(_state(), consent_granted=True, manual_paused=True) == PauseReason.MANUAL_PAUSE
    )
    assert (
        ev.evaluate(_state(), consent_granted=True, manual_paused=False, snooze_until=200.0)
        == PauseReason.SNOOZED
    )
    assert (
        ev.evaluate(_state(screen_locked=True), consent_granted=True, manual_paused=False)
        == PauseReason.SCREEN_LOCKED
    )
    assert (
        ev.evaluate(_state(idle_seconds=90.0), consent_granted=True, manual_paused=False)
        == PauseReason.USER_IDLE
    )
    assert (
        ev.evaluate(_state(call_active=True), consent_granted=True, manual_paused=False)
        == PauseReason.CALL_ACTIVE
    )
    assert (
        ev.evaluate(_state(fullscreen_active=True), consent_granted=True, manual_paused=False)
        == PauseReason.FULLSCREEN_APP
    )
    assert (
        ev.evaluate(_state(camera_available=False), consent_granted=True, manual_paused=False)
        == PauseReason.CAMERA_UNAVAILABLE
    )
    assert ev.evaluate(_state(), consent_granted=True, manual_paused=False) == PauseReason.NONE


def test_fullscreen_safe_and_normal_keep_tracking_active() -> None:
    for behavior in (FullscreenBehavior.SAFE_OVERLAY, FullscreenBehavior.NORMAL):
        ev = PolicyEvaluator(PolicyConfig(fullscreen_behavior=behavior))
        assert (
            ev.evaluate(
                _state(fullscreen_active=True),
                consent_granted=True,
                manual_paused=False,
            )
            == PauseReason.NONE
        )


def test_idle_does_not_pause_while_face_is_present_but_lock_always_pauses() -> None:
    ev = PolicyEvaluator(PolicyConfig(idle_timeout_seconds=60))
    # Watching video / reading / controller gaming: idle > 60s, face still visible -> stay active.
    assert (
        ev.evaluate(
            _state(idle_seconds=300.0),
            consent_granted=True,
            manual_paused=False,
            face_present=True,
        )
        == PauseReason.NONE
    )
    # User walked away: idle > 60s and no face -> pause & release camera.
    assert (
        ev.evaluate(
            _state(idle_seconds=300.0),
            consent_granted=True,
            manual_paused=False,
            face_present=False,
        )
        == PauseReason.USER_IDLE
    )
    # Screen lock always releases camera immediately even if face was just visible.
    assert (
        ev.evaluate(
            _state(screen_locked=True, idle_seconds=300.0),
            consent_granted=True,
            manual_paused=False,
            face_present=True,
        )
        == PauseReason.SCREEN_LOCKED
    )


def test_active_hours_normal_and_overnight() -> None:
    assert is_within_active_hours(10, 9, 22) is True
    assert is_within_active_hours(23, 9, 22) is False
    # Overnight window: 22:00 -> 06:00
    assert is_within_active_hours(23, 22, 6) is True
    assert is_within_active_hours(2, 22, 6) is True
    assert is_within_active_hours(12, 22, 6) is False
