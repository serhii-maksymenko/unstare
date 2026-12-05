"""In-memory live preview and 5-second personal eye calibration dialog."""

from __future__ import annotations

import time
from collections.abc import Callable

import numpy as np
from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from blink_more.domain.blink_detector import CalibrationSession
from blink_more.domain.models import CalibrationProfile, EyeSample


class CalibrationDialog(QDialog):
    """Shows live in-memory webcam preview and calibrates side-angle blink thresholds."""

    _frame_received = Signal(object, object)

    def __init__(
        self,
        on_profile_ready: Callable[[CalibrationProfile], None],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Blink More — Live Preview & Calibration")
        self.setMinimumSize(460, 420)
        self._on_profile_ready = on_profile_ready
        self._session: CalibrationSession | None = None
        self._phase: str = "idle"  # idle | open | blinks
        self._phase_start = 0.0

        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        self._preview = QLabel("Waiting for camera preview (in-memory only)...")
        self._preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._preview.setMinimumSize(400, 225)
        self._preview.setStyleSheet(
            "background-color: #141923; color: #94a3b8; border-radius: 8px;"
        )
        layout.addWidget(self._preview)

        self._metrics_label = QLabel("Face: —   |   Yaw: —   |   L/R blink: —")
        layout.addWidget(self._metrics_label)

        self._instruction = QLabel(
            "Look naturally at your main monitor to verify face lock, then click "
            "<b>Start 5-Second Calibration</b>."
        )
        self._instruction.setWordWrap(True)
        layout.addWidget(self._instruction)

        self._progress = QProgressBar()
        self._progress.setRange(0, 100)
        self._progress.setValue(0)
        layout.addWidget(self._progress)

        row = QHBoxLayout()
        self._start_btn = QPushButton("Start 5-Second Calibration")
        self._start_btn.clicked.connect(self._start_calibration)
        row.addWidget(self._start_btn)

        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.close)
        row.addWidget(close_btn)
        layout.addLayout(row)

        self._frame_received.connect(self._handle_frame_ui)
        self._tick_timer = QTimer(self)
        self._tick_timer.setInterval(100)
        self._tick_timer.timeout.connect(self._on_calibration_tick)

    def push_frame(self, rgb_frame: np.ndarray, sample: EyeSample) -> None:
        """Called from the vision worker thread; marshals safely onto the Qt UI thread."""
        self._frame_received.emit(rgb_frame.copy(), sample)

    def _start_calibration(self) -> None:
        self._session = CalibrationSession()
        self._phase = "open"
        self._phase_start = time.monotonic()
        self._progress.setValue(0)
        self._start_btn.setEnabled(False)
        self._instruction.setText(
            "<b>Step 1/2 (2s):</b> Look normally at your main monitor without blinking..."
        )
        self._tick_timer.start()

    def _on_calibration_tick(self) -> None:
        if self._session is None:
            self._tick_timer.stop()
            return
        elapsed = time.monotonic() - self._phase_start
        if self._phase == "open":
            self._progress.setValue(min(40, int(40 * elapsed / 2.0)))
            if elapsed >= 2.0:
                self._phase = "blinks"
                self._phase_start = time.monotonic()
                self._instruction.setText(
                    "<b>Step 2/2 (3.5s):</b> Blink naturally 3-4 times while looking at "
                    "your main monitor..."
                )
        elif self._phase == "blinks":
            self._progress.setValue(min(100, 40 + int(60 * elapsed / 3.5)))
            if elapsed >= 3.5:
                self._tick_timer.stop()
                profile = self._session.finalize()
                self._phase = "idle"
                self._start_btn.setEnabled(True)
                if profile is None:
                    self._instruction.setText(
                        "Not enough face frames captured. Adjust laptop angle or lighting "
                        "and try again."
                    )
                    self._progress.setValue(0)
                else:
                    self._on_profile_ready(profile)
                    self._progress.setValue(100)
                    self._instruction.setText(
                        f"<b>Calibrated!</b> Open baseline L={profile.baseline_left:.2f} / "
                        f"R={profile.baseline_right:.2f}, peak jump={profile.peak_delta:.2f}."
                    )

    def _handle_frame_ui(self, rgb_obj: object, sample_obj: object) -> None:
        rgb = rgb_obj
        sample = sample_obj
        if not isinstance(rgb, np.ndarray) or not isinstance(sample, EyeSample):
            return

        h, w, ch = rgb.shape
        qimg = QImage(rgb.data, w, h, ch * w, QImage.Format.Format_RGB888)
        pixmap = QPixmap.fromImage(qimg).scaled(
            self._preview.size(),
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.FastTransformation,
        )
        self._preview.setPixmap(pixmap)

        if sample.face_detected:
            bl = f"{sample.blink_left:.2f}" if sample.blink_left is not None else "—"
            br = f"{sample.blink_right:.2f}" if sample.blink_right is not None else "—"
            self._metrics_label.setText(
                f"Face: LOCKED   |   Yaw: {sample.yaw_deg:+.1f}°   |   L/R blink: {bl} / {br}"
            )
            if self._session is not None:
                if self._phase == "open":
                    self._session.add_open_sample(sample)
                elif self._phase == "blinks":
                    self._session.add_blink_sample(sample)
        else:
            self._metrics_label.setText("Face: NOT DETECTED   |   Check lighting / camera angle")
