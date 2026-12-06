"""Tests for typed AppConfig schema and atomic JSON ConfigStore."""

from __future__ import annotations

from pathlib import Path

from blink_more.config.schema import AppConfig
from blink_more.config.store import ConfigStore
from blink_more.domain.models import (
    FrictionMode,
    FullscreenBehavior,
    MonitorTarget,
    OverlayPosition,
    StartupCameraMode,
)


def test_store_returns_defaults_for_missing_or_corrupt_file(tmp_path: Path) -> None:
    store = ConfigStore(tmp_path / "config.json")
    cfg = store.load()
    assert cfg.camera.consent_granted is False
    assert cfg.camera.startup_mode == StartupCameraMode.PROMPT
    assert cfg.overlay.position == OverlayPosition.TOP_RIGHT

    store.path.write_text("{not valid json", encoding="utf-8")
    assert store.load() == AppConfig()


def test_store_roundtrip_and_clamping(tmp_path: Path) -> None:
    store = ConfigStore(tmp_path / "nested" / "config.json")
    cfg = AppConfig()
    cfg.camera.consent_granted = True
    cfg.camera.startup_mode = StartupCameraMode.PAUSED
    cfg.reminder.friction_mode = FrictionMode.ESCALATING
    cfg.overlay.monitor = MonitorTarget.PRIMARY
    store.save(cfg)

    loaded = store.load()
    assert loaded.camera.consent_granted is True
    assert loaded.camera.startup_mode == StartupCameraMode.PAUSED
    assert loaded.reminder.friction_mode == FrictionMode.ESCALATING
    assert loaded.overlay.monitor == MonitorTarget.PRIMARY

    # Verify clamping on out-of-range / invalid raw values.
    clamped = AppConfig.from_dict(
        {
            "overlay": {"opacity": 5.0, "position": "invalid_pos"},
            "reminder": {"max_stare_seconds": -10, "friction_mode": "bad"},
        }
    )
    assert clamped.overlay.opacity == 1.0
    assert clamped.overlay.position == OverlayPosition.TOP_RIGHT
    assert clamped.reminder.max_stare_seconds == 3.0
    assert clamped.reminder.friction_mode == FrictionMode.BLINK_TO_DISMISS

    # Verify legacy pause_on_fullscreen migration and corner validation.
    legacy_pause = AppConfig.from_dict({"policy": {"pause_on_fullscreen": True}})
    assert legacy_pause.policy.fullscreen_behavior == FullscreenBehavior.PAUSE
    legacy_normal = AppConfig.from_dict(
        {"policy": {"pause_on_fullscreen": False, "fullscreen_corner": "center"}}
    )
    assert legacy_normal.policy.fullscreen_behavior == FullscreenBehavior.NORMAL
    assert legacy_normal.policy.fullscreen_corner == OverlayPosition.TOP_RIGHT
