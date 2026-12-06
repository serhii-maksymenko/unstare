"""Pure-Python blink reminder & friction state machine."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass

from blink_more.config.schema import ReminderConfig
from blink_more.domain.models import (
    BlinkEvent,
    FrictionMode,
    NoFaceBehavior,
    OverlayCommand,
    OverlayKind,
)


@dataclass(frozen=True)
class ReminderUpdate:
    command: OverlayCommand
    reminder_started: bool = False
    dismissed_by_blink: bool = False
    dismissed_manually: bool = False
    blinks_per_minute: float = 0.0
    seconds_since_blink: float = 0.0


class ReminderEngine:
    """Decides when to show, escalate, confirm, and hide the blink overlay."""

    def __init__(
        self,
        config: ReminderConfig,
        face_loss_grace_sec: float = 2.5,
    ) -> None:
        self._cfg = config
        self._face_loss_grace = face_loss_grace_sec
        self._recent_blinks: deque[float] = deque()
        self._last_ts: float | None = None
        self._last_blink_ts: float | None = None
        self._face_lost_since: float | None = None
        self._active_tracking_sec = 0.0
        self._overlay_active = False
        self._overlay_started_ts: float | None = None
        self._blinks_during_overlay = 0
        self._cooldown_until = -1e9

    def update_config(self, config: ReminderConfig, face_loss_grace_sec: float = 2.5) -> None:
        self._cfg = config
        self._face_loss_grace = face_loss_grace_sec

    def reset(self, now: float) -> None:
        self._last_ts = now
        self._last_blink_ts = now
        self._face_lost_since = None
        self._active_tracking_sec = 0.0
        self._overlay_active = False
        self._overlay_started_ts = None
        self._blinks_during_overlay = 0
        self._recent_blinks.clear()

    def _prune_blinks(self, now: float) -> None:
        cutoff = now - 60.0
        while self._recent_blinks and self._recent_blinks[0] < cutoff:
            self._recent_blinks.popleft()

    def _blinks_per_min(self) -> float:
        if self._active_tracking_sec < 10.0:
            return float(len(self._recent_blinks))
        window_min = min(60.0, self._active_tracking_sec) / 60.0
        return len(self._recent_blinks) / max(window_min, 1e-6)

    def dismiss_manual(self, now: float) -> ReminderUpdate:
        was_active = self._overlay_active
        self._overlay_active = False
        self._overlay_started_ts = None
        self._blinks_during_overlay = 0
        self._last_blink_ts = now
        self._cooldown_until = now + self._cfg.cooldown_seconds
        self._prune_blinks(now)
        return ReminderUpdate(
            command=OverlayCommand(visible=False),
            dismissed_manually=was_active,
            blinks_per_minute=self._blinks_per_min(),
            seconds_since_blink=0.0,
        )

    def update(
        self,
        now: float,
        tracking_active: bool,
        face_detected: bool,
        blink: BlinkEvent | None = None,
        *,
        safe_fullscreen: bool = False,
    ) -> ReminderUpdate:
        if self._last_ts is None:
            self._last_ts = now
            self._last_blink_ts = now

        dt = max(0.0, min(2.0, now - self._last_ts))
        self._last_ts = now
        self._prune_blinks(now)

        if not tracking_active or not self._cfg.enabled:
            self._overlay_active = False
            self._overlay_started_ts = None
            self._blinks_during_overlay = 0
            self._last_blink_ts = now
            self._face_lost_since = None
            return ReminderUpdate(
                command=OverlayCommand(visible=False),
                blinks_per_minute=self._blinks_per_min(),
                seconds_since_blink=0.0,
            )

        # Smooth brief face dropouts.
        effective_face_present = face_detected
        if face_detected:
            self._face_lost_since = None
        else:
            if self._face_lost_since is None:
                self._face_lost_since = now
            if (now - self._face_lost_since) <= self._face_loss_grace:
                effective_face_present = True

        if not effective_face_present and self._cfg.no_face_behavior == NoFaceBehavior.PAUSE:
            self._overlay_active = False
            self._overlay_started_ts = None
            self._blinks_during_overlay = 0
            self._last_blink_ts = now
            return ReminderUpdate(
                command=OverlayCommand(visible=False),
                blinks_per_minute=self._blinks_per_min(),
                seconds_since_blink=0.0,
            )

        self._active_tracking_sec += dt
        if self._last_blink_ts is None:
            self._last_blink_ts = now

        if blink is not None:
            self._recent_blinks.append(blink.timestamp)
            self._last_blink_ts = blink.timestamp

        seconds_since_blink = max(0.0, now - self._last_blink_ts)
        bpm = self._blinks_per_min()

        # Handle currently active overlay.
        if self._overlay_active:
            assert self._overlay_started_ts is not None
            shown_for = max(0.0, now - self._overlay_started_ts)

            can_blink_dismiss = safe_fullscreen or self._cfg.friction_mode != FrictionMode.MANUAL
            if blink is not None and can_blink_dismiss:
                self._blinks_during_overlay += 1
                required = (
                    self._cfg.required_blinks_to_dismiss
                    if self._cfg.friction_mode
                    in (FrictionMode.BLINK_TO_DISMISS, FrictionMode.ESCALATING)
                    else 1
                )
                if self._blinks_during_overlay >= required:
                    self._overlay_active = False
                    self._overlay_started_ts = None
                    self._blinks_during_overlay = 0
                    self._cooldown_until = now + self._cfg.cooldown_seconds
                    return ReminderUpdate(
                        command=OverlayCommand(
                            visible=False,
                            kind=OverlayKind.BLINK,
                            confirm_blink=True,
                        ),
                        dismissed_by_blink=True,
                        blinks_per_minute=bpm,
                        seconds_since_blink=0.0,
                    )

            # Passive auto-hide or safety max duration timeout.
            if self._cfg.friction_mode == FrictionMode.PASSIVE and (
                shown_for >= self._cfg.passive_duration_sec
            ):
                self._overlay_active = False
                self._overlay_started_ts = None
                self._blinks_during_overlay = 0
                self._last_blink_ts = now
                self._cooldown_until = now + self._cfg.cooldown_seconds
                return ReminderUpdate(
                    command=OverlayCommand(visible=False),
                    blinks_per_minute=bpm,
                    seconds_since_blink=0.0,
                )

            if (
                (safe_fullscreen or self._cfg.friction_mode != FrictionMode.MANUAL)
                and self._cfg.max_overlay_seconds > 0
                and shown_for >= self._cfg.max_overlay_seconds
            ):
                self._overlay_active = False
                self._overlay_started_ts = None
                self._blinks_during_overlay = 0
                self._last_blink_ts = now
                self._cooldown_until = now + self._cfg.cooldown_seconds
                return ReminderUpdate(
                    command=OverlayCommand(visible=False),
                    blinks_per_minute=bpm,
                    seconds_since_blink=0.0,
                )

            return ReminderUpdate(
                command=self._build_active_command(
                    shown_for,
                    effective_face_present,
                    safe_fullscreen=safe_fullscreen,
                ),
                blinks_per_minute=bpm,
                seconds_since_blink=seconds_since_blink,
            )

        # Check trigger conditions if not in cooldown.
        if now >= self._cooldown_until:
            stare_triggered = seconds_since_blink >= self._cfg.max_stare_seconds
            rate_triggered = (
                self._cfg.enable_rate_floor
                and effective_face_present
                and self._active_tracking_sec >= 45.0
                and len(self._recent_blinks) < self._cfg.min_blinks_per_minute
                and seconds_since_blink >= max(3.0, self._cfg.max_stare_seconds * 0.5)
            )
            if stare_triggered or rate_triggered:
                self._overlay_active = True
                self._overlay_started_ts = now
                self._blinks_during_overlay = 0
                return ReminderUpdate(
                    command=self._build_active_command(
                        0.0,
                        effective_face_present,
                        safe_fullscreen=safe_fullscreen,
                    ),
                    reminder_started=True,
                    blinks_per_minute=bpm,
                    seconds_since_blink=seconds_since_blink,
                )

        return ReminderUpdate(
            command=OverlayCommand(visible=False),
            blinks_per_minute=bpm,
            seconds_since_blink=seconds_since_blink,
        )

    def _build_active_command(
        self,
        shown_for: float,
        face_present: bool,
        *,
        safe_fullscreen: bool = False,
    ) -> OverlayCommand:
        if safe_fullscreen:
            return OverlayCommand(
                visible=True,
                kind=OverlayKind.BLINK,
                intensity=0.80,
                click_through=True,
                message="Blink",
            )
        mode = self._cfg.friction_mode
        if mode == FrictionMode.PASSIVE:
            return OverlayCommand(
                visible=True,
                kind=OverlayKind.BLINK,
                intensity=0.75,
                click_through=True,
                message="Blink",
            )
        if mode == FrictionMode.MANUAL:
            return OverlayCommand(
                visible=True,
                kind=OverlayKind.BLINK,
                intensity=1.0,
                click_through=False,
                message="Click or press Esc after blinking",
            )
        if mode == FrictionMode.ESCALATING:
            progress = min(1.0, shown_for / max(self._cfg.escalate_after_sec, 1.0))
            intensity = 0.45 + 0.55 * progress
            escalated = progress >= 1.0
            return OverlayCommand(
                visible=True,
                kind=OverlayKind.BLINK,
                intensity=intensity,
                click_through=not escalated,
                message="Blink to dismiss" if not escalated else "Blink or click to dismiss",
            )
        # Default: BLINK_TO_DISMISS (if face is absent under timer fallback, allow clicking).
        return OverlayCommand(
            visible=True,
            kind=OverlayKind.BLINK,
            intensity=0.90,
            click_through=face_present,
            message="Blink to dismiss" if face_present else "Blink or click to dismiss",
        )
