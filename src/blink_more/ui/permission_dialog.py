"""Explicit camera permission prompt shown before opening /dev/video*."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)


class CameraPermissionDialog(QDialog):
    """Requests explicit user consent before Blink More ever opens a webcam."""

    def __init__(self, camera_name: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Blink More — Camera Permission")
        self.setMinimumWidth(440)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)

        layout = QVBoxLayout(self)
        layout.setSpacing(12)

        title = QLabel("Allow local webcam access for blink detection?")
        title.setStyleSheet("font-size: 15px; font-weight: 600;")
        layout.addWidget(title)

        body = QLabel(
            f"Blink More will open <b>{camera_name}</b> only when you enable tracking.<br><br>"
            "• <b>100% local &amp; in-memory:</b> frames are never saved to disk or uploaded.<br>"
            "• <b>Low CPU, 0 MiB dGPU:</b> runs MediaPipe on CPU (1-2 threads, nice +10).<br>"
            "• <b>Auto-released:</b> camera is completely closed when paused, locked, idle, "
            "or during calls."
        )
        body.setWordWrap(True)
        layout.addWidget(body)

        buttons = QHBoxLayout()
        buttons.addStretch(1)

        keep_paused = QPushButton("Keep Paused for Now")
        keep_paused.clicked.connect(self.reject)
        buttons.addWidget(keep_paused)

        allow_btn = QPushButton("Allow Camera Tracking")
        allow_btn.setDefault(True)
        allow_btn.clicked.connect(self.accept)
        buttons.addWidget(allow_btn)

        layout.addLayout(buttons)
