"""Shared pure-Python domain models for unstare."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class FrictionMode(StrEnum):
    PASSIVE = "passive"
    BLINK_TO_DISMISS = "blink_to_dismiss"
    MANUAL = "manual"
    ESCALATING = "escalating"


class OverlayPosition(StrEnum):
    TOP_LEFT = "top_left"
    TOP_CENTER = "top_center"
    TOP_RIGHT = "top_right"
    CENTER_LEFT = "center_left"
    CENTER = "center"
    CENTER_RIGHT = "center_right"
    BOTTOM_LEFT = "bottom_left"
    BOTTOM_CENTER = "bottom_center"
    BOTTOM_RIGHT = "bottom_right"


class MonitorTarget(StrEnum):
    ACTIVE = "active"
    PRIMARY = "primary"
    SECONDARY = "secondary"
    ALL = "all"


class OverlayKind(StrEnum):
    BLINK = "blink"
    BREAK_20_20_20 = "break_20_20_20"


class OverlayTheme(StrEnum):
    AUTO = "auto"
    DARK = "dark"
    LIGHT = "light"


class NoFaceBehavior(StrEnum):
    PAUSE = "pause"
    TIMER_FALLBACK = "timer_fallback"


class StartupCameraMode(StrEnum):
    PROMPT = "prompt"
    PAUSED = "paused"
    AUTO_START = "auto_start"


class FullscreenBehavior(StrEnum):
    SAFE_OVERLAY = "safe_overlay"
    PAUSE = "pause"
    NORMAL = "normal"


class PauseReason(StrEnum):
    NONE = "none"
    NO_CONSENT = "no_consent"
    MANUAL_PAUSE = "manual_pause"
    SNOOZED = "snoozed"
    SCREEN_LOCKED = "screen_locked"
    USER_IDLE = "user_idle"
    CALL_ACTIVE = "call_active"
    FULLSCREEN_APP = "fullscreen_app"
    QUIET_HOURS = "quiet_hours"
    CAMERA_UNAVAILABLE = "camera_unavailable"


@dataclass(frozen=True)
class EyeSample:
    """Single processed frame output from the vision worker."""

    timestamp: float
    face_detected: bool
    yaw_deg: float = 0.0
    pitch_deg: float = 0.0
    blink_left: float | None = None
    blink_right: float | None = None
    ear_left: float | None = None
    ear_right: float | None = None


@dataclass(frozen=True)
class CalibrationProfile:
    """Per-user open-eye baselines and blink peak jump."""

    baseline_left: float = 0.15
    baseline_right: float = 0.15
    ear_open_left: float = 0.28
    ear_open_right: float = 0.25
    peak_delta: float = 0.35
    calibrated: bool = False


@dataclass(frozen=True)
class BlinkEvent:
    """Confirmed full human blink."""

    timestamp: float
    duration_ms: float
    peak_score: float
    confidence: float


@dataclass(frozen=True)
class DetectorSnapshot:
    """Per-sample output of the blink detector state machine."""

    timestamp: float
    face_detected: bool
    blink_event: BlinkEvent | None
    weighted_delta: float
    weighted_raw: float
    baseline_left: float
    baseline_right: float
    yaw_deg: float
    is_closed: bool


@dataclass(frozen=True)
class OverlayCommand:
    """Abstract command consumed by X11 or GNOME Wayland OverlayBackend."""

    visible: bool
    kind: OverlayKind = OverlayKind.BLINK
    intensity: float = 1.0
    click_through: bool = True
    confirm_blink: bool = False
    remaining_seconds: int = 0
    total_seconds: int = 0
    message: str = ""


@dataclass(frozen=True)
class DesktopState:
    """Snapshot of desktop/system conditions for policy evaluation."""

    timestamp: float
    local_hour: int
    local_minute: int
    screen_locked: bool = False
    idle_seconds: float = 0.0
    call_active: bool = False
    fullscreen_active: bool = False
    camera_available: bool = True


@dataclass(frozen=True)
class HourlyStat:
    """Aggregate metrics for a single UTC hour bucket."""

    hour_epoch: int
    blinks: int = 0
    active_seconds: int = 0
    reminders_shown: int = 0
    reminders_blink_dismissed: int = 0
    breaks_completed: int = 0
    breaks_skipped: int = 0


@dataclass(frozen=True)
class DailySummary:
    """Aggregate metrics rolled up by local/UTC day string (YYYY-MM-DD)."""

    day: str
    blinks: int
    active_seconds: int
    reminders_shown: int
    reminders_blink_dismissed: int
    breaks_completed: int
    breaks_skipped: int

    @property
    def avg_blinks_per_min(self) -> float:
        if self.active_seconds < 30:
            return 0.0
        return self.blinks / (self.active_seconds / 60.0)
