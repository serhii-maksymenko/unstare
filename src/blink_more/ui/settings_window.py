"""Tabbed Settings & Local Stats window for Blink More."""

from __future__ import annotations

import time
from collections.abc import Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QSlider,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from blink_more.config.schema import FULLSCREEN_CORNERS, AppConfig
from blink_more.domain.models import (
    FrictionMode,
    FullscreenBehavior,
    MonitorTarget,
    NoFaceBehavior,
    OverlayKind,
    OverlayPosition,
    OverlayTheme,
    StartupCameraMode,
)
from blink_more.storage.stats_db import StatsRepository
from blink_more.vision.camera import CameraDevice


class SettingsWindow(QDialog):
    """Thin PySide6 settings dialog; emits updated AppConfig on Save/Apply."""

    def __init__(
        self,
        config: AppConfig,
        cameras: list[CameraDevice],
        stats_repo: StatsRepository,
        *,
        on_save: Callable[[AppConfig], None],
        on_preview_overlay: Callable[[AppConfig, OverlayKind], None],
        on_open_calibration: Callable[[], None],
        on_request_consent: Callable[[], None],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Blink More — Settings & Stats")
        self.setMinimumSize(640, 500)
        self._config = AppConfig.from_dict(config.to_dict())
        self._cameras = cameras
        self._stats = stats_repo
        self._on_save = on_save
        self._on_preview = on_preview_overlay
        self._on_calibrate = on_open_calibration
        self._on_request_consent = on_request_consent

        root = QVBoxLayout(self)
        self._tabs = QTabWidget()
        root.addWidget(self._tabs)

        self._tabs.addTab(self._build_general_tab(), "General & Camera")
        self._tabs.addTab(self._build_detection_tab(), "Blink & Friction")
        self._tabs.addTab(self._build_overlay_tab(), "Overlay")
        self._tabs.addTab(self._build_breaks_tab(), "20-20-20 Breaks")
        self._tabs.addTab(self._build_stats_tab(), "Stats")

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        cancel_btn = QPushButton("Close")
        cancel_btn.clicked.connect(self.close)
        btn_row.addWidget(cancel_btn)

        apply_btn = QPushButton("Apply")
        apply_btn.clicked.connect(self._apply)
        btn_row.addWidget(apply_btn)

        save_btn = QPushButton("Save")
        save_btn.setDefault(True)
        save_btn.clicked.connect(self._save_and_close)
        btn_row.addWidget(save_btn)
        root.addLayout(btn_row)

        self.refresh_from_config(config, cameras)

    def _build_general_tab(self) -> QWidget:
        page = QWidget()
        form = QFormLayout(page)

        self._autostart_cb = QCheckBox("Launch Blink More automatically on login")
        form.addRow("Startup:", self._autostart_cb)

        self._startup_mode_combo = QComboBox()
        self._startup_mode_combo.addItem(
            "Prompt before starting camera (Recommended)", StartupCameraMode.PROMPT
        )
        self._startup_mode_combo.addItem("Start paused in tray", StartupCameraMode.PAUSED)
        self._startup_mode_combo.addItem(
            "Start tracking automatically", StartupCameraMode.AUTO_START
        )
        form.addRow("On app startup:", self._startup_mode_combo)

        self._camera_combo = QComboBox()
        form.addRow("Camera device:", self._camera_combo)

        consent_row = QHBoxLayout()
        self._consent_label = QLabel()
        self._consent_btn = QPushButton("Manage Permission...")
        self._consent_btn.clicked.connect(self._on_request_consent)
        consent_row.addWidget(self._consent_label)
        consent_row.addWidget(self._consent_btn)
        form.addRow("Camera consent:", consent_row)

        self._active_fps_spin = QDoubleSpinBox()
        self._active_fps_spin.setRange(8.0, 25.0)
        self._active_fps_spin.setSingleStep(1.0)
        self._active_fps_spin.setSuffix(" FPS")
        form.addRow("Active tracking FPS:", self._active_fps_spin)

        self._pause_lock_cb = QCheckBox("Pause & release camera when screen is locked")
        self._pause_idle_cb = QCheckBox("Pause when idle")
        self._idle_spin = QSpinBox()
        self._idle_spin.setRange(15, 1800)
        self._idle_spin.setSuffix(" s")
        self._pause_call_cb = QCheckBox("Pause during audio/video calls (active microphone)")

        self._fullscreen_mode_combo = QComboBox()
        self._fullscreen_mode_combo.addItem(
            "Fullscreen-safe (corner, click-through, defer breaks)",
            FullscreenBehavior.SAFE_OVERLAY,
        )
        self._fullscreen_mode_combo.addItem(
            "Pause & release camera",
            FullscreenBehavior.PAUSE,
        )
        self._fullscreen_mode_combo.addItem(
            "Normal (keep regular overlay)",
            FullscreenBehavior.NORMAL,
        )
        self._fullscreen_mode_combo.currentIndexChanged.connect(self._sync_fullscreen_controls)

        self._fullscreen_corner_combo = QComboBox()
        for corner in FULLSCREEN_CORNERS:
            self._fullscreen_corner_combo.addItem(corner.value.replace("_", " ").title(), corner)

        self._fullscreen_defer_breaks_cb = QCheckBox("Defer 20-20-20 breaks while fullscreen")
        self._fullscreen_audio_cue_cb = QCheckBox(
            "Play subtle sound cue on fullscreen blink reminder"
        )
        self._active_hours_cb = QCheckBox("Only track during active hours")

        hours_row = QHBoxLayout()
        self._start_hour_spin = QSpinBox()
        self._start_hour_spin.setRange(0, 23)
        self._start_hour_spin.setSuffix(":00")
        self._end_hour_spin = QSpinBox()
        self._end_hour_spin.setRange(0, 23)
        self._end_hour_spin.setSuffix(":00")
        hours_row.addWidget(QLabel("From"))
        hours_row.addWidget(self._start_hour_spin)
        hours_row.addWidget(QLabel("to"))
        hours_row.addWidget(self._end_hour_spin)
        hours_row.addStretch(1)

        form.addRow("Auto-pause:", self._pause_lock_cb)
        form.addRow("", self._pause_idle_cb)
        form.addRow("Idle timeout:", self._idle_spin)
        form.addRow("", self._pause_call_cb)
        form.addRow("Fullscreen apps:", self._fullscreen_mode_combo)
        form.addRow("Fullscreen corner:", self._fullscreen_corner_combo)
        form.addRow("", self._fullscreen_defer_breaks_cb)
        form.addRow("", self._fullscreen_audio_cue_cb)
        form.addRow("Schedule:", self._active_hours_cb)
        form.addRow("Active hours:", hours_row)
        return page

    def _sync_fullscreen_controls(self) -> None:
        is_safe = self._fullscreen_mode_combo.currentData() == FullscreenBehavior.SAFE_OVERLAY
        self._fullscreen_corner_combo.setEnabled(is_safe)
        self._fullscreen_defer_breaks_cb.setEnabled(is_safe)
        self._fullscreen_audio_cue_cb.setEnabled(is_safe)

    def _build_detection_tab(self) -> QWidget:
        page = QWidget()
        form = QFormLayout(page)

        self._rem_enabled_cb = QCheckBox("Enable blink reminders")
        form.addRow("Reminders:", self._rem_enabled_cb)

        self._stare_spin = QDoubleSpinBox()
        self._stare_spin.setRange(3.0, 60.0)
        self._stare_spin.setSingleStep(1.0)
        self._stare_spin.setSuffix(" s")
        form.addRow("Remind after no blink for:", self._stare_spin)

        rate_row = QHBoxLayout()
        self._rate_floor_cb = QCheckBox("Remind below")
        self._min_bpm_spin = QSpinBox()
        self._min_bpm_spin.setRange(3, 30)
        self._min_bpm_spin.setSuffix(" blinks/min")
        rate_row.addWidget(self._rate_floor_cb)
        rate_row.addWidget(self._min_bpm_spin)
        rate_row.addStretch(1)
        form.addRow("Rolling blink-rate floor:", rate_row)

        self._friction_combo = QComboBox()
        self._friction_combo.addItem(
            "Blink to dismiss (click-through)", FrictionMode.BLINK_TO_DISMISS
        )
        self._friction_combo.addItem("Passive (auto-fade, click-through)", FrictionMode.PASSIVE)
        self._friction_combo.addItem("Manual (click or Esc to dismiss)", FrictionMode.MANUAL)
        self._friction_combo.addItem("Escalating (subtle -> click/blink)", FrictionMode.ESCALATING)
        form.addRow("Overlay friction:", self._friction_combo)

        self._req_blinks_spin = QSpinBox()
        self._req_blinks_spin.setRange(1, 5)
        form.addRow("Blinks required to dismiss:", self._req_blinks_spin)

        self._passive_dur_spin = QDoubleSpinBox()
        self._passive_dur_spin.setRange(1.0, 15.0)
        self._passive_dur_spin.setSuffix(" s")
        form.addRow("Passive auto-hide duration:", self._passive_dur_spin)

        self._escalate_spin = QDoubleSpinBox()
        self._escalate_spin.setRange(2.0, 30.0)
        self._escalate_spin.setSuffix(" s")
        form.addRow("Escalate after:", self._escalate_spin)

        self._no_face_combo = QComboBox()
        self._no_face_combo.addItem("Pause quietly when face not seen", NoFaceBehavior.PAUSE)
        self._no_face_combo.addItem(
            "Fall back to gentle timer when off-camera", NoFaceBehavior.TIMER_FALLBACK
        )
        form.addRow("When face not visible:", self._no_face_combo)

        sens_row = QHBoxLayout()
        self._sens_slider = QSlider(Qt.Orientation.Horizontal)
        self._sens_slider.setRange(0, 100)
        self._sens_value = QLabel("50%")
        self._sens_slider.valueChanged.connect(lambda v: self._sens_value.setText(f"{v}%"))
        sens_row.addWidget(self._sens_slider)
        sens_row.addWidget(self._sens_value)
        form.addRow("Blink sensitivity:", sens_row)

        cal_box = QVBoxLayout()
        cal_box.setSpacing(6)
        self._cal_status = QLabel()
        self._cal_status.setWordWrap(True)
        cal_btn = QPushButton("Open Live Preview && Calibration...")
        cal_btn.clicked.connect(self._on_calibrate)
        cal_box.addWidget(self._cal_status)
        cal_box.addWidget(cal_btn, alignment=Qt.AlignmentFlag.AlignLeft)
        form.addRow("Personal calibration:", cal_box)
        return page

    def _build_overlay_tab(self) -> QWidget:
        page = QWidget()
        form = QFormLayout(page)

        self._pos_combo = QComboBox()
        for pos in OverlayPosition:
            self._pos_combo.addItem(pos.value.replace("_", " ").title(), pos)
        form.addRow("Screen position:", self._pos_combo)

        self._monitor_combo = QComboBox()
        self._monitor_combo.addItem("Active monitor (follows cursor)", MonitorTarget.ACTIVE)
        self._monitor_combo.addItem("Primary monitor", MonitorTarget.PRIMARY)
        self._monitor_combo.addItem("Secondary monitor", MonitorTarget.SECONDARY)
        self._monitor_combo.addItem("All monitors", MonitorTarget.ALL)
        form.addRow("Target monitor:", self._monitor_combo)

        self._size_spin = QSpinBox()
        self._size_spin.setRange(48, 220)
        self._size_spin.setSingleStep(8)
        self._size_spin.setSuffix(" px")
        form.addRow("Eye size:", self._size_spin)

        self._margin_spin = QSpinBox()
        self._margin_spin.setRange(0, 200)
        self._margin_spin.setSingleStep(4)
        self._margin_spin.setSuffix(" px")
        form.addRow("Edge margin:", self._margin_spin)

        op_row = QHBoxLayout()
        self._opacity_slider = QSlider(Qt.Orientation.Horizontal)
        self._opacity_slider.setRange(20, 100)
        self._opacity_label = QLabel("85%")
        self._opacity_slider.valueChanged.connect(lambda v: self._opacity_label.setText(f"{v}%"))
        op_row.addWidget(self._opacity_slider)
        op_row.addWidget(self._opacity_label)
        form.addRow("Opacity:", op_row)

        self._theme_combo = QComboBox()
        self._theme_combo.addItem("Auto (Dark glass)", OverlayTheme.AUTO)
        self._theme_combo.addItem("Dark", OverlayTheme.DARK)
        self._theme_combo.addItem("Light", OverlayTheme.LIGHT)
        form.addRow("Theme:", self._theme_combo)

        preview_btn = QPushButton("Preview Animated Eye Overlay")
        preview_btn.clicked.connect(
            lambda: self._on_preview(self._collect_config(), OverlayKind.BLINK)
        )
        form.addRow("", preview_btn)
        return page

    def _build_breaks_tab(self) -> QWidget:
        page = QWidget()
        form = QFormLayout(page)

        self._breaks_enabled_cb = QCheckBox("Enable 20-20-20 distant-gaze break reminders")
        form.addRow("20-20-20 breaks:", self._breaks_enabled_cb)

        self._work_min_spin = QSpinBox()
        self._work_min_spin.setRange(5, 120)
        self._work_min_spin.setSuffix(" min")
        form.addRow("Remind after active screen time:", self._work_min_spin)

        self._break_sec_spin = QSpinBox()
        self._break_sec_spin.setRange(5, 120)
        self._break_sec_spin.setSuffix(" s")
        form.addRow("Break countdown duration:", self._break_sec_spin)

        self._allow_skip_cb = QCheckBox("Allow clicking overlay to skip break")
        form.addRow("Skip option:", self._allow_skip_cb)

        test_break_btn = QPushButton("Preview 20-20-20 Break Overlay")
        test_break_btn.clicked.connect(
            lambda: self._on_preview(self._collect_config(), OverlayKind.BREAK_20_20_20)
        )
        form.addRow("", test_break_btn)
        return page

    def _build_stats_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)

        self._stats_summary = QLabel("Local-only aggregate stats (zero images saved).")
        layout.addWidget(self._stats_summary)

        self._stats_table = QTableWidget(0, 6)
        self._stats_table.setHorizontalHeaderLabels(
            ["Date", "Blinks", "Avg / min", "Active Time", "Reminders", "Breaks"]
        )
        self._stats_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self._stats_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        layout.addWidget(self._stats_table)

        refresh_btn = QPushButton("Refresh Stats")
        refresh_btn.clicked.connect(self.refresh_stats)
        layout.addWidget(refresh_btn)
        return page

    def refresh_from_config(self, config: AppConfig, cameras: list[CameraDevice]) -> None:
        self._config = AppConfig.from_dict(config.to_dict())
        self._cameras = cameras

        self._autostart_cb.setChecked(config.launch_on_startup)
        self._select_combo_data(self._startup_mode_combo, config.camera.startup_mode)

        self._camera_combo.clear()
        if cameras:
            for cam in cameras:
                self._camera_combo.addItem(f"{cam.name} ({cam.path})", cam.index)
        else:
            self._camera_combo.addItem("Default (/dev/video0)", 0)
        idx = self._camera_combo.findData(config.camera.device_index)
        self._camera_combo.setCurrentIndex(max(0, idx))

        self._consent_label.setText("Granted" if config.camera.consent_granted else "Not granted")
        self._active_fps_spin.setValue(config.camera.active_fps)

        self._pause_lock_cb.setChecked(config.policy.pause_on_lock)
        self._pause_idle_cb.setChecked(config.policy.pause_on_idle)
        self._idle_spin.setValue(config.policy.idle_timeout_seconds)
        self._pause_call_cb.setChecked(config.policy.pause_on_call)
        self._select_combo_data(self._fullscreen_mode_combo, config.policy.fullscreen_behavior)
        self._select_combo_data(self._fullscreen_corner_combo, config.policy.fullscreen_corner)
        self._fullscreen_defer_breaks_cb.setChecked(config.policy.fullscreen_defer_breaks)
        self._fullscreen_audio_cue_cb.setChecked(config.policy.fullscreen_audio_cue)
        self._sync_fullscreen_controls()
        self._active_hours_cb.setChecked(config.policy.active_hours_enabled)
        self._start_hour_spin.setValue(config.policy.active_start_hour)
        self._end_hour_spin.setValue(config.policy.active_end_hour)

        self._rem_enabled_cb.setChecked(config.reminder.enabled)
        self._stare_spin.setValue(config.reminder.max_stare_seconds)
        self._rate_floor_cb.setChecked(config.reminder.enable_rate_floor)
        self._min_bpm_spin.setValue(config.reminder.min_blinks_per_minute)
        self._select_combo_data(self._friction_combo, config.reminder.friction_mode)
        self._req_blinks_spin.setValue(config.reminder.required_blinks_to_dismiss)
        self._passive_dur_spin.setValue(config.reminder.passive_duration_sec)
        self._escalate_spin.setValue(config.reminder.escalate_after_sec)
        self._select_combo_data(self._no_face_combo, config.reminder.no_face_behavior)
        self._sens_slider.setValue(int(config.detection.sensitivity * 100))

        cal = config.detection.calibration
        self._cal_status.setText(
            f"Calibrated (L={cal.baseline_left:.2f}, R={cal.baseline_right:.2f})"
            if cal.calibrated
            else "Using defaults"
        )

        self._select_combo_data(self._pos_combo, config.overlay.position)
        self._select_combo_data(self._monitor_combo, config.overlay.monitor)
        self._size_spin.setValue(config.overlay.size_px)
        self._margin_spin.setValue(config.overlay.margin_px)
        self._opacity_slider.setValue(int(config.overlay.opacity * 100))
        self._select_combo_data(self._theme_combo, config.overlay.theme)

        self._breaks_enabled_cb.setChecked(config.breaks.enabled)
        self._work_min_spin.setValue(config.breaks.work_interval_minutes)
        self._break_sec_spin.setValue(config.breaks.break_duration_seconds)
        self._allow_skip_cb.setChecked(config.breaks.allow_skip)

        self.refresh_stats()

    def refresh_stats(self) -> None:
        summaries = self._stats.get_daily_summaries(time.time(), days=14)
        self._stats_table.setRowCount(len(summaries))
        for row_idx, day in enumerate(summaries):
            mins = day.active_seconds // 60
            active_str = f"{mins // 60}h {mins % 60:02d}m" if mins >= 60 else f"{mins}m"
            vals = [
                day.day,
                str(day.blinks),
                f"{day.avg_blinks_per_min:.1f}",
                active_str,
                f"{day.reminders_shown} ({day.reminders_blink_dismissed} blinked)",
                f"{day.breaks_completed} done / {day.breaks_skipped} skipped",
            ]
            for col_idx, text in enumerate(vals):
                item = QTableWidgetItem(text)
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self._stats_table.setItem(row_idx, col_idx, item)

        if summaries:
            today = summaries[0]
            self._stats_summary.setText(
                f"Latest ({today.day}): <b>{today.blinks}</b> blinks "
                f"({today.avg_blinks_per_min:.1f}/min avg) • "
                f"<b>{today.breaks_completed}</b> breaks completed."
            )
        else:
            self._stats_summary.setText(
                "No blink metrics recorded yet — start tracking to collect local aggregates."
            )

    @staticmethod
    def _select_combo_data(combo: QComboBox, value: object) -> None:
        idx = combo.findData(value)
        if idx >= 0:
            combo.setCurrentIndex(idx)

    def _collect_config(self) -> AppConfig:
        cfg = AppConfig.from_dict(self._config.to_dict())
        cfg.launch_on_startup = self._autostart_cb.isChecked()
        cfg.camera.startup_mode = self._startup_mode_combo.currentData()
        cam_idx = self._camera_combo.currentData()
        if isinstance(cam_idx, int):
            cfg.camera.device_index = cam_idx
        cfg.camera.active_fps = float(self._active_fps_spin.value())

        cfg.policy.pause_on_lock = self._pause_lock_cb.isChecked()
        cfg.policy.pause_on_idle = self._pause_idle_cb.isChecked()
        cfg.policy.idle_timeout_seconds = int(self._idle_spin.value())
        cfg.policy.pause_on_call = self._pause_call_cb.isChecked()
        cfg.policy.fullscreen_behavior = self._fullscreen_mode_combo.currentData()
        cfg.policy.fullscreen_corner = self._fullscreen_corner_combo.currentData()
        cfg.policy.fullscreen_defer_breaks = self._fullscreen_defer_breaks_cb.isChecked()
        cfg.policy.fullscreen_audio_cue = self._fullscreen_audio_cue_cb.isChecked()
        cfg.policy.active_hours_enabled = self._active_hours_cb.isChecked()
        cfg.policy.active_start_hour = int(self._start_hour_spin.value())
        cfg.policy.active_end_hour = int(self._end_hour_spin.value())

        cfg.reminder.enabled = self._rem_enabled_cb.isChecked()
        cfg.reminder.max_stare_seconds = float(self._stare_spin.value())
        cfg.reminder.enable_rate_floor = self._rate_floor_cb.isChecked()
        cfg.reminder.min_blinks_per_minute = int(self._min_bpm_spin.value())
        cfg.reminder.friction_mode = self._friction_combo.currentData()
        cfg.reminder.required_blinks_to_dismiss = int(self._req_blinks_spin.value())
        cfg.reminder.passive_duration_sec = float(self._passive_dur_spin.value())
        cfg.reminder.escalate_after_sec = float(self._escalate_spin.value())
        cfg.reminder.no_face_behavior = self._no_face_combo.currentData()
        cfg.detection.sensitivity = self._sens_slider.value() / 100.0

        cfg.overlay.position = self._pos_combo.currentData()
        cfg.overlay.monitor = self._monitor_combo.currentData()
        cfg.overlay.size_px = int(self._size_spin.value())
        cfg.overlay.margin_px = int(self._margin_spin.value())
        cfg.overlay.opacity = self._opacity_slider.value() / 100.0
        cfg.overlay.theme = self._theme_combo.currentData()

        cfg.breaks.enabled = self._breaks_enabled_cb.isChecked()
        cfg.breaks.work_interval_minutes = int(self._work_min_spin.value())
        cfg.breaks.break_duration_seconds = int(self._break_sec_spin.value())
        cfg.breaks.allow_skip = self._allow_skip_cb.isChecked()
        return cfg

    def _apply(self) -> None:
        updated = self._collect_config()
        self._config = updated
        self._on_save(updated)

    def _save_and_close(self) -> None:
        self._apply()
        self.close()
