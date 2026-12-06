"""Pure-Python 20-20-20 distant-gaze break timer state machine."""

from __future__ import annotations

from dataclasses import dataclass

from unstare.config.schema import BreakConfig
from unstare.domain.models import OverlayCommand, OverlayKind


@dataclass(frozen=True)
class BreakUpdate:
    command: OverlayCommand
    active: bool
    seconds_until_break: int
    completed: bool = False
    skipped: bool = False


class BreakTimer:
    """Tracks continuous active screen time and schedules 20-20-20 breaks."""

    def __init__(self, config: BreakConfig) -> None:
        self._cfg = config
        self._last_ts: float | None = None
        self._work_elapsed = 0.0
        self._away_elapsed = 0.0
        self._break_active = False
        self._break_remaining = 0.0
        self._snooze_until = -1e9

    def update_config(self, config: BreakConfig) -> None:
        self._cfg = config
        if not config.enabled:
            self._break_active = False
            self._break_remaining = 0.0

    def _work_target_sec(self) -> float:
        return float(self._cfg.work_interval_minutes * 60)

    def trigger_now(self, now: float) -> BreakUpdate:
        self._last_ts = now
        self._break_active = True
        self._break_remaining = float(self._cfg.break_duration_seconds)
        return self._active_update()

    def skip(self, now: float) -> BreakUpdate:
        was_active = self._break_active
        self._last_ts = now
        self._break_active = False
        self._break_remaining = 0.0
        self._work_elapsed = 0.0
        return BreakUpdate(
            command=OverlayCommand(visible=False),
            active=False,
            seconds_until_break=int(self._work_target_sec()),
            skipped=was_active,
        )

    def snooze(self, now: float, minutes: int = 5) -> BreakUpdate:
        self._last_ts = now
        self._break_active = False
        self._break_remaining = 0.0
        self._snooze_until = now + max(1, minutes) * 60.0
        remaining = max(0, int(self._snooze_until - now))
        return BreakUpdate(
            command=OverlayCommand(visible=False),
            active=False,
            seconds_until_break=remaining,
        )

    def tick(
        self,
        now: float,
        tracking_active: bool,
        user_present: bool,
        *,
        defer_break: bool = False,
    ) -> BreakUpdate:
        if self._last_ts is None:
            self._last_ts = now

        dt = max(0.0, min(5.0, now - self._last_ts))
        self._last_ts = now

        if not self._cfg.enabled:
            self._break_active = False
            return BreakUpdate(
                command=OverlayCommand(visible=False),
                active=False,
                seconds_until_break=int(self._work_target_sec()),
            )

        if self._break_active:
            self._break_remaining = max(0.0, self._break_remaining - dt)
            if self._break_remaining <= 0.0:
                self._break_active = False
                self._work_elapsed = 0.0
                return BreakUpdate(
                    command=OverlayCommand(visible=False),
                    active=False,
                    seconds_until_break=int(self._work_target_sec()),
                    completed=True,
                )
            return self._active_update()

        if not tracking_active or not user_present:
            self._away_elapsed += dt
            if self._away_elapsed >= float(self._cfg.break_duration_seconds):
                self._work_elapsed = 0.0
            return BreakUpdate(
                command=OverlayCommand(visible=False),
                active=False,
                seconds_until_break=max(0, int(self._work_target_sec() - self._work_elapsed)),
            )

        self._away_elapsed = 0.0
        if now < self._snooze_until:
            return BreakUpdate(
                command=OverlayCommand(visible=False),
                active=False,
                seconds_until_break=max(0, int(self._snooze_until - now)),
            )

        self._work_elapsed += dt
        if self._work_elapsed >= self._work_target_sec():
            if defer_break:
                self._work_elapsed = self._work_target_sec()
                return BreakUpdate(
                    command=OverlayCommand(visible=False),
                    active=False,
                    seconds_until_break=0,
                )
            self._break_active = True
            self._break_remaining = float(self._cfg.break_duration_seconds)
            return self._active_update()

        return BreakUpdate(
            command=OverlayCommand(visible=False),
            active=False,
            seconds_until_break=max(0, int(self._work_target_sec() - self._work_elapsed)),
        )

    def _active_update(self) -> BreakUpdate:
        rem_int = max(1, int(self._break_remaining + 0.999))
        return BreakUpdate(
            command=OverlayCommand(
                visible=True,
                kind=OverlayKind.BREAK_20_20_20,
                intensity=1.0,
                click_through=not self._cfg.allow_skip,
                remaining_seconds=rem_int,
                total_seconds=self._cfg.break_duration_seconds,
                message="Look 20 ft away",
            ),
            active=True,
            seconds_until_break=0,
        )
