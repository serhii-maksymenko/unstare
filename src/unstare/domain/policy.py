"""Pure-Python auto-pause policy evaluator."""

from __future__ import annotations

from unstare.config.schema import PolicyConfig
from unstare.domain.models import DesktopState, FullscreenBehavior, PauseReason


def is_within_active_hours(local_hour: int, start_hour: int, end_hour: int) -> bool:
    """Return True when local_hour falls inside [start_hour, end_hour), supporting wrap-around."""
    if start_hour == end_hour:
        return True
    if start_hour < end_hour:
        return start_hour <= local_hour < end_hour
    return local_hour >= start_hour or local_hour < end_hour


class PolicyEvaluator:
    """Determines whether camera tracking should be active or paused, and why."""

    def __init__(self, config: PolicyConfig) -> None:
        self._cfg = config

    def update_config(self, config: PolicyConfig) -> None:
        self._cfg = config

    def evaluate(
        self,
        state: DesktopState,
        *,
        consent_granted: bool,
        manual_paused: bool,
        snooze_until: float | None = None,
        face_present: bool = False,
    ) -> PauseReason:
        if not consent_granted:
            return PauseReason.NO_CONSENT
        if manual_paused:
            return PauseReason.MANUAL_PAUSE
        if snooze_until is not None and state.timestamp < snooze_until:
            return PauseReason.SNOOZED
        if self._cfg.pause_on_lock and state.screen_locked:
            return PauseReason.SCREEN_LOCKED
        if (
            self._cfg.pause_on_idle
            and state.idle_seconds >= float(self._cfg.idle_timeout_seconds)
            and not face_present
        ):
            return PauseReason.USER_IDLE
        if self._cfg.pause_on_call and state.call_active:
            return PauseReason.CALL_ACTIVE
        if self._cfg.fullscreen_behavior == FullscreenBehavior.PAUSE and state.fullscreen_active:
            return PauseReason.FULLSCREEN_APP
        if self._cfg.active_hours_enabled and not is_within_active_hours(
            state.local_hour,
            self._cfg.active_start_hour,
            self._cfg.active_end_hour,
        ):
            return PauseReason.QUIET_HOURS
        if not state.camera_available:
            return PauseReason.CAMERA_UNAVAILABLE
        return PauseReason.NONE
