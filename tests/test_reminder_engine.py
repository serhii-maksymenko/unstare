"""Deterministic tests for ReminderEngine and all 4 friction modes."""

from __future__ import annotations

from blink_more.config.schema import ReminderConfig
from blink_more.domain.models import BlinkEvent, FrictionMode, NoFaceBehavior
from blink_more.domain.reminder_engine import ReminderEngine


def _blink(ts: float) -> BlinkEvent:
    return BlinkEvent(timestamp=ts, duration_ms=140.0, peak_score=0.75, confidence=0.95)


def test_stare_triggers_and_blink_dismisses() -> None:
    cfg = ReminderConfig(
        max_stare_seconds=8.0,
        friction_mode=FrictionMode.BLINK_TO_DISMISS,
        required_blinks_to_dismiss=1,
    )
    engine = ReminderEngine(cfg)

    for sec in range(8):
        upd = engine.update(float(sec), tracking_active=True, face_detected=True)
        assert not upd.command.visible

    upd = engine.update(8.0, tracking_active=True, face_detected=True)
    assert upd.command.visible
    assert upd.reminder_started
    assert upd.command.click_through is True

    # Blink confirms and hides overlay.
    upd = engine.update(9.0, tracking_active=True, face_detected=True, blink=_blink(9.0))
    assert not upd.command.visible
    assert upd.dismissed_by_blink
    assert upd.command.confirm_blink is True


def test_passive_mode_auto_hides() -> None:
    cfg = ReminderConfig(
        max_stare_seconds=5.0,
        friction_mode=FrictionMode.PASSIVE,
        passive_duration_sec=3.0,
    )
    engine = ReminderEngine(cfg)
    engine.update(0.0, True, True)
    upd = engine.update(5.0, True, True)
    assert upd.command.visible
    assert upd.command.click_through is True

    upd = engine.update(7.0, True, True)
    assert upd.command.visible

    upd = engine.update(8.1, True, True)
    assert not upd.command.visible


def test_manual_mode_requires_explicit_dismiss() -> None:
    cfg = ReminderConfig(
        max_stare_seconds=5.0,
        friction_mode=FrictionMode.MANUAL,
    )
    engine = ReminderEngine(cfg)
    engine.update(0.0, True, True)
    upd = engine.update(5.0, True, True)
    assert upd.command.visible
    assert upd.command.click_through is False

    # Even blinking does not hide manual mode.
    upd = engine.update(6.0, True, True, blink=_blink(6.0))
    assert upd.command.visible

    upd = engine.dismiss_manual(7.0)
    assert not upd.command.visible
    assert upd.dismissed_manually


def test_escalating_mode_ramps_intensity_and_disables_click_through() -> None:
    cfg = ReminderConfig(
        max_stare_seconds=5.0,
        friction_mode=FrictionMode.ESCALATING,
        escalate_after_sec=6.0,
    )
    engine = ReminderEngine(cfg)
    engine.update(0.0, True, True)
    start = engine.update(5.0, True, True)
    assert start.command.visible
    assert start.command.click_through is True
    assert start.command.intensity < 0.5

    mid = engine.update(8.0, True, True)
    assert mid.command.intensity > start.command.intensity
    assert mid.command.click_through is True

    escalated = engine.update(11.5, True, True)
    assert escalated.command.intensity == 1.0
    assert escalated.command.click_through is False


def test_brief_face_loss_grace_vs_extended_absence() -> None:
    cfg = ReminderConfig(max_stare_seconds=6.0, no_face_behavior=NoFaceBehavior.PAUSE)
    engine = ReminderEngine(cfg, face_loss_grace_sec=2.0)
    engine.update(0.0, True, True)
    engine.update(3.0, True, True)
    # 1.5s dropout is within grace — stare timer continues.
    engine.update(4.5, True, False)
    upd = engine.update(6.0, True, True)
    assert upd.command.visible

    # Extended absence (>2.0s) pauses and hides reminder.
    engine.update(7.0, True, False)
    upd = engine.update(9.5, True, False)
    assert not upd.command.visible


def test_safe_fullscreen_forces_click_through_and_blink_dismiss() -> None:
    cfg = ReminderConfig(
        max_stare_seconds=5.0,
        friction_mode=FrictionMode.MANUAL,
    )
    engine = ReminderEngine(cfg)
    engine.update(0.0, True, True, safe_fullscreen=True)
    upd = engine.update(5.0, True, True, safe_fullscreen=True)
    assert upd.command.visible is True
    assert upd.command.click_through is True

    # Even though configured mode is MANUAL, safe_fullscreen allows blink-to-dismiss.
    dismissed = engine.update(6.0, True, True, blink=_blink(6.0), safe_fullscreen=True)
    assert dismissed.command.visible is False
    assert dismissed.dismissed_by_blink is True
