"""Composition root wiring domain engines, vision worker, desktop adapters, and PySide6 UI."""

from __future__ import annotations

import logging
import signal
import sys
import time

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox

from unstare.config.schema import AppConfig, OverlayConfig
from unstare.config.store import ConfigStore
from unstare.domain.blink_detector import BlinkDetector, BlinkDetectorParams
from unstare.domain.break_timer import BreakTimer
from unstare.domain.models import (
    CalibrationProfile,
    EyeSample,
    FullscreenBehavior,
    MonitorTarget,
    OverlayCommand,
    OverlayKind,
    PauseReason,
    StartupCameraMode,
)
from unstare.domain.policy import PolicyEvaluator
from unstare.domain.reminder_engine import ReminderEngine
from unstare.storage.stats_db import StatsRepository
from unstare.system.autostart import AutostartManager
from unstare.system.desktop_state import DesktopStateMonitor
from unstare.system.logging_setup import configure_logging
from unstare.system.single_instance import SingleInstanceLock
from unstare.system.sound_cue import play_soft_blink_cue
from unstare.ui.calibration_dialog import CalibrationDialog
from unstare.ui.overlay.gnome_dbus_backend import create_overlay_backend
from unstare.ui.permission_dialog import CameraPermissionDialog
from unstare.ui.settings_window import SettingsWindow
from unstare.ui.tray import BlinkTray, TrayVisualState
from unstare.vision.camera import list_cameras
from unstare.vision.worker import VisionWorker

logger = logging.getLogger(__name__)

_PAUSE_LABELS: dict[PauseReason, str] = {
    PauseReason.NO_CONSENT: "Camera permission required",
    PauseReason.MANUAL_PAUSE: "Paused (camera released)",
    PauseReason.SNOOZED: "Snoozed (camera released)",
    PauseReason.SCREEN_LOCKED: "Paused (screen locked)",
    PauseReason.USER_IDLE: "Paused (idle)",
    PauseReason.CALL_ACTIVE: "Paused (call / mic active)",
    PauseReason.FULLSCREEN_APP: "Paused (fullscreen app)",
    PauseReason.QUIET_HOURS: "Paused (outside active hours)",
    PauseReason.CAMERA_UNAVAILABLE: "Paused (camera busy / missing)",
}


class UnstareController(QObject):
    """Coordinates domain engines, background vision worker, and UI on the Qt event loop."""

    _sample_received = Signal(object)
    _camera_error_received = Signal(str)

    def __init__(self, app: QApplication) -> None:
        super().__init__()
        self._app = app
        self._config_store = ConfigStore()
        self._config = self._config_store.load()
        self._autostart = AutostartManager()
        self._config.launch_on_startup = self._autostart.is_enabled()

        self._stats = StatsRepository()
        self._stats.prune_older_than(time.time(), self._config.stats_retention_days)

        self._detector = BlinkDetector(
            params=self._detector_params(self._config),
            calibration=self._config.detection.calibration,
        )
        self._reminder = ReminderEngine(
            self._config.reminder,
            face_loss_grace_sec=self._config.detection.face_loss_grace_sec,
        )
        self._break_timer = BreakTimer(self._config.breaks)
        self._policy = PolicyEvaluator(self._config.policy)
        self._desktop = DesktopStateMonitor(check_interval_sec=2.0)

        self._overlay = create_overlay_backend()
        self._overlay.set_dismiss_callback(self._on_overlay_dismissed)

        self._worker = VisionWorker(
            config=self._config.camera,
            on_sample=self._sample_received.emit,
            on_camera_error=self._camera_error_received.emit,
        )

        self._tray = BlinkTray(self)
        self._tray.toggle_pause_requested.connect(self._toggle_pause)
        self._tray.grant_consent_requested.connect(self._prompt_camera_consent)
        self._tray.snooze_requested.connect(self._snooze)
        self._tray.preview_blink_requested.connect(
            lambda: self._overlay.preview_once(self._config.overlay, OverlayKind.BLINK)
        )
        self._tray.break_now_requested.connect(self._trigger_break_now)
        self._tray.calibrate_requested.connect(self._open_calibration)
        self._tray.settings_requested.connect(self._open_settings)
        self._tray.quit_requested.connect(self.shutdown)

        self._sample_received.connect(self._on_eye_sample)
        self._camera_error_received.connect(self._on_camera_error)

        startup_mode = self._config.camera.startup_mode
        if startup_mode == StartupCameraMode.AUTO_START and self._config.camera.consent_granted:
            self._session_consent_granted = True
            self._manual_paused = False
        elif startup_mode == StartupCameraMode.PAUSED:
            self._session_consent_granted = self._config.camera.consent_granted
            self._manual_paused = True
        else:
            # StartupCameraMode.PROMPT (default): always ask before opening camera.
            self._session_consent_granted = False
            self._manual_paused = False

        self._snooze_until: float | None = None
        self._camera_retry_after = 0.0
        self._pause_reason = PauseReason.NO_CONSENT
        self._last_face_detected = False
        self._last_face_seen_ts = -1e9
        self._last_bpm = 0.0
        self._break_active = False
        self._safe_fullscreen = False

        # Buffered stats counters flushed every 10s.
        self._pending_blinks = 0
        self._pending_active_sec = 0
        self._pending_reminders_shown = 0
        self._pending_blink_dismissed = 0
        self._pending_breaks_completed = 0
        self._pending_breaks_skipped = 0
        self._last_stats_flush = time.monotonic()

        self._settings_win: SettingsWindow | None = None
        self._calibration_dlg: CalibrationDialog | None = None

        self._tick_timer = QTimer(self)
        self._tick_timer.setInterval(1000)
        self._tick_timer.timeout.connect(self._on_second_tick)

    @staticmethod
    def _detector_params(cfg: AppConfig) -> BlinkDetectorParams:
        return BlinkDetectorParams(
            sensitivity=cfg.detection.sensitivity,
            min_blink_ms=cfg.detection.min_blink_ms,
            max_blink_ms=cfg.detection.max_blink_ms,
            min_inter_blink_ms=cfg.detection.min_inter_blink_ms,
        )

    def start(self) -> None:
        self._tray.show()
        self._tick_timer.start()
        self._on_second_tick()
        should_prompt = self._config.camera.startup_mode == StartupCameraMode.PROMPT or (
            self._config.camera.startup_mode == StartupCameraMode.AUTO_START
            and not self._config.camera.consent_granted
        )
        if should_prompt and not self._session_consent_granted:
            QTimer.singleShot(350, self._prompt_camera_consent)

    def shutdown(self) -> None:
        logger.info("Shutting down Unstare")
        self._tick_timer.stop()
        self._worker.set_preview_callback(None)
        self._worker.stop()
        self._overlay.close()
        self._flush_stats(force=True)
        self._stats.close()
        self._tray.hide()
        self._app.quit()

    def _prompt_camera_consent(self) -> None:
        cams = list_cameras()
        cam_label = f"{cams[0].name} ({cams[0].path})" if cams else "/dev/video0"
        dlg = CameraPermissionDialog(cam_label)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._session_consent_granted = True
            self._config.camera.consent_granted = True
            self._manual_paused = False
            self._config_store.save(self._config)
            logger.info("Camera consent granted by user for this session")
            if self._settings_win is not None:
                self._settings_win.refresh_from_config(self._config, list_cameras())
            self._on_second_tick()

    def _toggle_pause(self) -> None:
        self._snooze_until = None
        self._manual_paused = not self._manual_paused
        if self._manual_paused:
            self._worker.stop()
            self._overlay.apply(OverlayCommand(visible=False), self._config.overlay)
        self._on_second_tick()

    def _snooze(self, minutes: int) -> None:
        self._snooze_until = time.monotonic() + minutes * 60.0
        self._worker.stop()
        self._overlay.apply(OverlayCommand(visible=False), self._config.overlay)
        self._on_second_tick()

    def _trigger_break_now(self) -> None:
        upd = self._break_timer.trigger_now(time.monotonic())
        self._break_active = upd.active
        self._overlay.apply(upd.command, self._config.overlay)
        self._update_tray()

    def _on_overlay_dismissed(self, kind: OverlayKind) -> None:
        now = time.monotonic()
        if kind == OverlayKind.BREAK_20_20_20:
            upd = self._break_timer.skip(now)
            self._break_active = upd.active
            if upd.skipped:
                self._pending_breaks_skipped += 1
            self._overlay.apply(upd.command, self._config.overlay)
        else:
            rem_upd = self._reminder.dismiss_manual(now)
            self._overlay.apply(rem_upd.command, self._config.overlay)
        self._update_tray()

    def _on_camera_error(self, message: str) -> None:
        logger.warning("Camera error: %s", message)
        self._worker.stop()
        self._camera_retry_after = time.monotonic() + 15.0
        self._last_face_detected = False
        self._on_second_tick()

    def _effective_overlay_style(self) -> OverlayConfig:
        base = self._config.overlay
        if not self._safe_fullscreen:
            return base
        return OverlayConfig(
            position=self._config.policy.fullscreen_corner,
            monitor=MonitorTarget.ACTIVE,
            margin_px=base.margin_px,
            size_px=base.size_px,
            opacity=base.opacity,
            theme=base.theme,
        )

    def _on_eye_sample(self, sample_obj: object) -> None:
        if not isinstance(sample_obj, EyeSample):
            return
        sample = sample_obj
        snap = self._detector.process(sample)
        self._last_face_detected = snap.face_detected
        if snap.face_detected:
            self._last_face_seen_ts = sample.timestamp

        if snap.blink_event is not None:
            self._pending_blinks += 1

        tracking_active = self._pause_reason == PauseReason.NONE
        rem = self._reminder.update(
            sample.timestamp,
            tracking_active=tracking_active,
            face_detected=snap.face_detected,
            blink=snap.blink_event,
            safe_fullscreen=self._safe_fullscreen,
        )
        self._last_bpm = rem.blinks_per_minute
        if rem.reminder_started:
            self._pending_reminders_shown += 1
            if self._safe_fullscreen and self._config.policy.fullscreen_audio_cue:
                play_soft_blink_cue()
        if rem.dismissed_by_blink:
            self._pending_blink_dismissed += 1

        if not self._break_active:
            self._overlay.apply(rem.command, self._effective_overlay_style())

    def _on_second_tick(self) -> None:
        now = time.monotonic()
        if self._snooze_until is not None and now >= self._snooze_until:
            self._snooze_until = None

        camera_ok = now >= self._camera_retry_after
        desktop_state = self._desktop.sample(now, camera_available=camera_ok)
        face_recently_present = self._worker.is_running and (now - self._last_face_seen_ts) <= 10.0
        reason = self._policy.evaluate(
            desktop_state,
            consent_granted=self._session_consent_granted,
            manual_paused=self._manual_paused,
            snooze_until=self._snooze_until,
            face_present=face_recently_present,
        )
        self._pause_reason = reason
        tracking_active = reason == PauseReason.NONE
        self._safe_fullscreen = (
            tracking_active
            and desktop_state.fullscreen_active
            and self._config.policy.fullscreen_behavior == FullscreenBehavior.SAFE_OVERLAY
        )

        # Start or release /dev/video* based on policy (unless calibration preview is open).
        calibration_open = self._calibration_dlg is not None and self._calibration_dlg.isVisible()
        if tracking_active or (calibration_open and self._session_consent_granted):
            if not self._worker.is_running:
                self._worker.start()
        else:
            if self._worker.is_running:
                self._worker.stop()
            self._last_face_detected = False
            self._last_face_seen_ts = -1e9

        if tracking_active and self._last_face_detected:
            self._pending_active_sec += 1

        # Update 20-20-20 break timer (defer break overlays during fullscreen-safe gaming mode).
        brk = self._break_timer.tick(
            now,
            tracking_active=tracking_active,
            user_present=self._last_face_detected or not desktop_state.screen_locked,
            defer_break=self._safe_fullscreen and self._config.policy.fullscreen_defer_breaks,
        )
        was_break = self._break_active
        self._break_active = brk.active
        if brk.completed:
            self._pending_breaks_completed += 1
        if brk.active:
            self._overlay.apply(brk.command, self._effective_overlay_style())
        elif was_break:
            self._overlay.apply(OverlayCommand(visible=False), self._effective_overlay_style())
        elif not tracking_active:
            # Ensure reminder overlay hides cleanly when entering a paused state.
            rem = self._reminder.update(now, tracking_active=False, face_detected=False)
            self._overlay.apply(rem.command, self._effective_overlay_style())

        self._flush_stats(force=False)
        self._update_tray()

    def _flush_stats(self, *, force: bool) -> None:
        now_mono = time.monotonic()
        if not force and (now_mono - self._last_stats_flush) < 30.0:
            return
        self._last_stats_flush = now_mono
        self._stats.record_delta(
            time.time(),
            blinks=self._pending_blinks,
            active_seconds=self._pending_active_sec,
            reminders_shown=self._pending_reminders_shown,
            reminders_blink_dismissed=self._pending_blink_dismissed,
            breaks_completed=self._pending_breaks_completed,
            breaks_skipped=self._pending_breaks_skipped,
        )
        self._pending_blinks = 0
        self._pending_active_sec = 0
        self._pending_reminders_shown = 0
        self._pending_blink_dismissed = 0
        self._pending_breaks_completed = 0
        self._pending_breaks_skipped = 0

    def _update_tray(self) -> None:
        if self._break_active:
            state = TrayVisualState.BREAK
            text = "20-20-20 Eye Break"
        elif self._pause_reason != PauseReason.NONE:
            state = TrayVisualState.PAUSED
            text = _PAUSE_LABELS.get(self._pause_reason, "Paused")
        elif self._last_face_detected:
            state = TrayVisualState.TRACKING
            mode_tag = " (Fullscreen safe)" if self._safe_fullscreen else ""
            text = f"Tracking{mode_tag} • {self._last_bpm:.0f} blinks/min"
        else:
            state = TrayVisualState.NO_FACE
            text = "Tracking • Face not detected"

        self._tray.update_status(
            visual_state=state,
            status_text=text,
            consent_granted=self._session_consent_granted,
            manual_paused=self._manual_paused,
        )

    def _open_settings(self) -> None:
        cams = list_cameras()
        if self._settings_win is None:
            self._settings_win = SettingsWindow(
                self._config,
                cams,
                self._stats,
                on_save=self._apply_new_config,
                on_preview_overlay=lambda cfg, kind: self._overlay.preview_once(
                    cfg.overlay,
                    kind,
                    break_seconds=cfg.breaks.break_duration_seconds,
                ),
                on_open_calibration=self._open_calibration,
                on_request_consent=self._prompt_camera_consent,
            )
        else:
            self._settings_win.refresh_from_config(self._config, cams)
        self._settings_win.show()
        self._settings_win.raise_()
        self._settings_win.activateWindow()

    def _open_calibration(self) -> None:
        if not self._session_consent_granted:
            self._prompt_camera_consent()
            if not self._session_consent_granted:
                return

        if self._calibration_dlg is None:
            self._calibration_dlg = CalibrationDialog(on_profile_ready=self._on_calibrated)
            self._calibration_dlg.finished.connect(self._on_calibration_closed)

        self._worker.set_preview_callback(self._calibration_dlg.push_frame)
        if not self._worker.is_running:
            self._worker.start()
        self._calibration_dlg.show()
        self._calibration_dlg.raise_()
        self._calibration_dlg.activateWindow()

    def _on_calibration_closed(self) -> None:
        self._worker.set_preview_callback(None)
        self._on_second_tick()

    def _on_calibrated(self, profile: CalibrationProfile) -> None:
        self._config.detection.calibration = profile
        self._detector.update_config(calibration=profile)
        self._config_store.save(self._config)
        logger.info("Saved personal calibration profile: %s", profile)
        if self._settings_win is not None:
            self._settings_win.refresh_from_config(self._config, list_cameras())

    def _apply_new_config(self, updated: AppConfig) -> None:
        # Preserve runtime-managed consent & calibration fields if edited concurrently.
        updated.camera.consent_granted = self._config.camera.consent_granted
        updated.detection.calibration = self._config.detection.calibration
        self._config = updated
        self._config_store.save(updated)
        self._autostart.set_enabled(updated.launch_on_startup)

        self._detector.update_config(params=self._detector_params(updated))
        self._reminder.update_config(
            updated.reminder,
            face_loss_grace_sec=updated.detection.face_loss_grace_sec,
        )
        self._break_timer.update_config(updated.breaks)
        self._policy.update_config(updated.policy)
        self._worker.update_config(updated.camera)
        self._on_second_tick()


def main() -> int:
    configure_logging()
    lock = SingleInstanceLock()
    if not lock.acquire():
        logger.warning("Another Unstare instance is already running.")
        print("Unstare is already running.", file=sys.stderr)
        return 1

    app = QApplication(sys.argv)
    app.setApplicationName("Unstare")
    app.setDesktopFileName("unstare")
    app.setQuitOnLastWindowClosed(False)

    if not QSystemTrayIcon_available():
        QMessageBox.warning(
            None,
            "Unstare",
            "System tray is unavailable in this desktop session; settings will remain usable.",
        )

    controller = UnstareController(app)

    def _handle_signal(_sig: int, _frame: object) -> None:
        controller.shutdown()

    signal.signal(signal.SIGINT, _handle_signal)
    signal.signal(signal.SIGTERM, _handle_signal)

    # Allow Python signal handlers to fire while Qt event loop runs.
    sig_pump = QTimer()
    sig_pump.setInterval(250)
    sig_pump.timeout.connect(lambda: None)
    sig_pump.start()

    controller.start()
    try:
        return app.exec()
    finally:
        lock.release()


def QSystemTrayIcon_available() -> bool:
    from PySide6.QtWidgets import QSystemTrayIcon

    return QSystemTrayIcon.isSystemTrayAvailable()


if __name__ == "__main__":
    raise SystemExit(main())
