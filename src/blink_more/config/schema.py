"""Typed configuration dataclasses with defaults and safe serialization."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

from blink_more.domain.models import (
    CalibrationProfile,
    FrictionMode,
    FullscreenBehavior,
    MonitorTarget,
    NoFaceBehavior,
    OverlayPosition,
    OverlayTheme,
    StartupCameraMode,
)

FULLSCREEN_CORNERS = (
    OverlayPosition.TOP_LEFT,
    OverlayPosition.TOP_RIGHT,
    OverlayPosition.BOTTOM_LEFT,
    OverlayPosition.BOTTOM_RIGHT,
)


def _clamp_float(val: Any, default: float, lo: float, hi: float) -> float:
    try:
        num = float(val)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, num))


def _clamp_int(val: Any, default: int, lo: int, hi: int) -> int:
    try:
        num = int(val)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, num))


def _bool(val: Any, default: bool) -> bool:
    return val if isinstance(val, bool) else default


def _section(raw: dict[str, Any], key: str) -> dict[str, Any]:
    val = raw.get(key)
    return val if isinstance(val, dict) else {}


def _enum[E](enum_cls: type[E], val: Any, default: E) -> E:
    try:
        return enum_cls(val)  # type: ignore[call-arg]
    except (ValueError, TypeError):
        return default


@dataclass
class CameraConfig:
    device_index: int = 0
    width: int = 640
    height: int = 360
    active_fps: float = 15.0
    searching_fps: float = 2.0
    consent_granted: bool = False
    startup_mode: StartupCameraMode = StartupCameraMode.PROMPT


@dataclass
class DetectionConfig:
    sensitivity: float = 0.5  # 0.0 (less sensitive) .. 1.0 (more sensitive)
    min_blink_ms: float = 40.0
    max_blink_ms: float = 700.0
    min_inter_blink_ms: float = 180.0
    face_loss_grace_sec: float = 2.5
    calibration: CalibrationProfile = field(default_factory=CalibrationProfile)


@dataclass
class ReminderConfig:
    enabled: bool = True
    max_stare_seconds: float = 10.0
    min_blinks_per_minute: int = 10
    enable_rate_floor: bool = True
    friction_mode: FrictionMode = FrictionMode.BLINK_TO_DISMISS
    required_blinks_to_dismiss: int = 1
    passive_duration_sec: float = 3.5
    escalate_after_sec: float = 8.0
    max_overlay_seconds: float = 30.0
    cooldown_seconds: float = 4.0
    no_face_behavior: NoFaceBehavior = NoFaceBehavior.PAUSE


@dataclass
class OverlayConfig:
    position: OverlayPosition = OverlayPosition.TOP_RIGHT
    monitor: MonitorTarget = MonitorTarget.ACTIVE
    margin_px: int = 32
    size_px: int = 96
    opacity: float = 0.85
    theme: OverlayTheme = OverlayTheme.AUTO


@dataclass
class BreakConfig:
    enabled: bool = True
    work_interval_minutes: int = 20
    break_duration_seconds: int = 20
    allow_skip: bool = True


@dataclass
class PolicyConfig:
    pause_on_lock: bool = True
    pause_on_idle: bool = True
    idle_timeout_seconds: int = 120
    pause_on_call: bool = True
    fullscreen_behavior: FullscreenBehavior = FullscreenBehavior.SAFE_OVERLAY
    fullscreen_corner: OverlayPosition = OverlayPosition.TOP_RIGHT
    fullscreen_defer_breaks: bool = True
    fullscreen_audio_cue: bool = False
    active_hours_enabled: bool = False
    active_start_hour: int = 9
    active_end_hour: int = 22


@dataclass
class AppConfig:
    schema_version: int = 1
    launch_on_startup: bool = False
    stats_retention_days: int = 90
    camera: CameraConfig = field(default_factory=CameraConfig)
    detection: DetectionConfig = field(default_factory=DetectionConfig)
    reminder: ReminderConfig = field(default_factory=ReminderConfig)
    overlay: OverlayConfig = field(default_factory=OverlayConfig)
    breaks: BreakConfig = field(default_factory=BreakConfig)
    policy: PolicyConfig = field(default_factory=PolicyConfig)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> AppConfig:
        cam = _section(raw, "camera")
        det = _section(raw, "detection")
        cal = _section(det, "calibration")
        rem = _section(raw, "reminder")
        ovl = _section(raw, "overlay")
        brk = _section(raw, "breaks")
        pol = _section(raw, "policy")

        # Migrate legacy pause_on_fullscreen boolean when fullscreen_behavior is absent.
        if "fullscreen_behavior" in pol:
            fs_behavior = _enum(
                FullscreenBehavior,
                pol.get("fullscreen_behavior"),
                FullscreenBehavior.SAFE_OVERLAY,
            )
        elif "pause_on_fullscreen" in pol:
            fs_behavior = (
                FullscreenBehavior.PAUSE
                if _bool(pol.get("pause_on_fullscreen"), True)
                else FullscreenBehavior.NORMAL
            )
        else:
            fs_behavior = FullscreenBehavior.SAFE_OVERLAY

        fs_corner = _enum(
            OverlayPosition,
            pol.get("fullscreen_corner"),
            OverlayPosition.TOP_RIGHT,
        )
        if fs_corner not in FULLSCREEN_CORNERS:
            fs_corner = OverlayPosition.TOP_RIGHT

        return cls(
            schema_version=1,
            launch_on_startup=_bool(raw.get("launch_on_startup"), False),
            stats_retention_days=_clamp_int(raw.get("stats_retention_days"), 90, 7, 3650),
            camera=CameraConfig(
                device_index=_clamp_int(cam.get("device_index"), 0, 0, 16),
                width=_clamp_int(cam.get("width"), 640, 320, 1920),
                height=_clamp_int(cam.get("height"), 360, 240, 1080),
                active_fps=_clamp_float(cam.get("active_fps"), 15.0, 8.0, 30.0),
                searching_fps=_clamp_float(cam.get("searching_fps"), 2.0, 0.5, 10.0),
                consent_granted=_bool(cam.get("consent_granted"), False),
                startup_mode=_enum(
                    StartupCameraMode,
                    cam.get("startup_mode"),
                    StartupCameraMode.PROMPT,
                ),
            ),
            detection=DetectionConfig(
                sensitivity=_clamp_float(det.get("sensitivity"), 0.5, 0.0, 1.0),
                min_blink_ms=_clamp_float(det.get("min_blink_ms"), 40.0, 20.0, 200.0),
                max_blink_ms=_clamp_float(det.get("max_blink_ms"), 700.0, 300.0, 1500.0),
                min_inter_blink_ms=_clamp_float(det.get("min_inter_blink_ms"), 180.0, 80.0, 600.0),
                face_loss_grace_sec=_clamp_float(det.get("face_loss_grace_sec"), 2.5, 0.5, 10.0),
                calibration=CalibrationProfile(
                    baseline_left=_clamp_float(cal.get("baseline_left"), 0.15, 0.0, 0.7),
                    baseline_right=_clamp_float(cal.get("baseline_right"), 0.15, 0.0, 0.7),
                    ear_open_left=_clamp_float(cal.get("ear_open_left"), 0.28, 0.08, 0.8),
                    ear_open_right=_clamp_float(cal.get("ear_open_right"), 0.25, 0.08, 0.8),
                    peak_delta=_clamp_float(cal.get("peak_delta"), 0.35, 0.12, 0.9),
                    calibrated=_bool(cal.get("calibrated"), False),
                ),
            ),
            reminder=ReminderConfig(
                enabled=_bool(rem.get("enabled"), True),
                max_stare_seconds=_clamp_float(rem.get("max_stare_seconds"), 10.0, 3.0, 60.0),
                min_blinks_per_minute=_clamp_int(rem.get("min_blinks_per_minute"), 10, 3, 30),
                enable_rate_floor=_bool(rem.get("enable_rate_floor"), True),
                friction_mode=_enum(
                    FrictionMode, rem.get("friction_mode"), FrictionMode.BLINK_TO_DISMISS
                ),
                required_blinks_to_dismiss=_clamp_int(
                    rem.get("required_blinks_to_dismiss"), 1, 1, 5
                ),
                passive_duration_sec=_clamp_float(rem.get("passive_duration_sec"), 3.5, 1.0, 15.0),
                escalate_after_sec=_clamp_float(rem.get("escalate_after_sec"), 8.0, 2.0, 30.0),
                max_overlay_seconds=_clamp_float(rem.get("max_overlay_seconds"), 30.0, 0.0, 120.0),
                cooldown_seconds=_clamp_float(rem.get("cooldown_seconds"), 4.0, 1.0, 30.0),
                no_face_behavior=_enum(
                    NoFaceBehavior, rem.get("no_face_behavior"), NoFaceBehavior.PAUSE
                ),
            ),
            overlay=OverlayConfig(
                position=_enum(OverlayPosition, ovl.get("position"), OverlayPosition.TOP_RIGHT),
                monitor=_enum(MonitorTarget, ovl.get("monitor"), MonitorTarget.ACTIVE),
                margin_px=_clamp_int(ovl.get("margin_px"), 32, 0, 200),
                size_px=_clamp_int(ovl.get("size_px"), 96, 48, 220),
                opacity=_clamp_float(ovl.get("opacity"), 0.85, 0.2, 1.0),
                theme=_enum(OverlayTheme, ovl.get("theme"), OverlayTheme.AUTO),
            ),
            breaks=BreakConfig(
                enabled=_bool(brk.get("enabled"), True),
                work_interval_minutes=_clamp_int(brk.get("work_interval_minutes"), 20, 5, 120),
                break_duration_seconds=_clamp_int(brk.get("break_duration_seconds"), 20, 5, 120),
                allow_skip=_bool(brk.get("allow_skip"), True),
            ),
            policy=PolicyConfig(
                pause_on_lock=_bool(pol.get("pause_on_lock"), True),
                pause_on_idle=_bool(pol.get("pause_on_idle"), True),
                idle_timeout_seconds=_clamp_int(pol.get("idle_timeout_seconds"), 120, 15, 1800),
                pause_on_call=_bool(pol.get("pause_on_call"), True),
                fullscreen_behavior=fs_behavior,
                fullscreen_corner=fs_corner,
                fullscreen_defer_breaks=_bool(pol.get("fullscreen_defer_breaks"), True),
                fullscreen_audio_cue=_bool(pol.get("fullscreen_audio_cue"), False),
                active_hours_enabled=_bool(pol.get("active_hours_enabled"), False),
                active_start_hour=_clamp_int(pol.get("active_start_hour"), 9, 0, 23),
                active_end_hour=_clamp_int(pol.get("active_end_hour"), 22, 0, 23),
            ),
        )
