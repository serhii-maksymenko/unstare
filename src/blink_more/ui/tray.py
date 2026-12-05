"""System tray icon (StatusNotifierItem/AppIndicator compatible) with vector eye icon."""

from __future__ import annotations

from enum import StrEnum

from PySide6.QtCore import QObject, QPointF, Qt, Signal
from PySide6.QtGui import QAction, QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QMenu, QSystemTrayIcon


class TrayVisualState(StrEnum):
    TRACKING = "tracking"
    NO_FACE = "no_face"
    PAUSED = "paused"
    BREAK = "break"


def render_tray_icon(state: TrayVisualState) -> QIcon:
    """Draw a crisp 64x64 vector eye icon with a color-coded status dot."""
    size = 64
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)

    p = QPainter(pixmap)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    cx, cy = size * 0.5, size * 0.5
    rx, ry = 23.0, 14.5

    if state == TrayVisualState.TRACKING:
        stroke = QColor(236, 244, 252)
        iris = QColor(56, 189, 248)
        dot = QColor(52, 211, 153)
    elif state == TrayVisualState.NO_FACE:
        stroke = QColor(236, 244, 252)
        iris = QColor(251, 191, 36)
        dot = QColor(245, 158, 11)
    elif state == TrayVisualState.BREAK:
        stroke = QColor(236, 244, 252)
        iris = QColor(96, 165, 250)
        dot = QColor(59, 130, 246)
    else:
        stroke = QColor(156, 163, 175)
        iris = QColor(107, 114, 128)
        dot = QColor(107, 114, 128)

    eye = QPainterPath()
    eye.moveTo(QPointF(cx - rx, cy))
    eye.cubicTo(
        QPointF(cx - rx * 0.45, cy - ry * 1.4),
        QPointF(cx + rx * 0.45, cy - ry * 1.4),
        QPointF(cx + rx, cy),
    )
    eye.cubicTo(
        QPointF(cx + rx * 0.45, cy + ry * 1.4),
        QPointF(cx - rx * 0.45, cy + ry * 1.4),
        QPointF(cx - rx, cy),
    )

    p.setPen(QPen(stroke, 4.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPath(eye)

    if state == TrayVisualState.PAUSED:
        # Subtle slash across paused eye.
        p.setPen(QPen(stroke, 4.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(QPointF(cx - 17, cy + 15), QPointF(cx + 17, cy - 15))
    else:
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(iris)
        p.drawEllipse(QPointF(cx, cy), 8.5, 8.5)
        p.setBrush(QColor(15, 23, 34))
        p.drawEllipse(QPointF(cx, cy), 3.6, 3.6)

    # Corner status dot.
    p.setPen(QPen(QColor(15, 23, 34), 2.2))
    p.setBrush(dot)
    p.drawEllipse(QPointF(size - 11.0, size - 11.0), 7.0, 7.0)
    p.end()
    return QIcon(pixmap)


class BlinkTray(QObject):
    """Thin tray controller emitting high-level user actions."""

    toggle_pause_requested = Signal()
    grant_consent_requested = Signal()
    snooze_requested = Signal(int)
    preview_blink_requested = Signal()
    break_now_requested = Signal()
    calibrate_requested = Signal()
    settings_requested = Signal()
    quit_requested = Signal()

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._icons = {state: render_tray_icon(state) for state in TrayVisualState}
        self._tray = QSystemTrayIcon(self._icons[TrayVisualState.PAUSED], self)
        self._menu = QMenu()

        self._status_action = QAction("Blink More — Initializing...", self._menu)
        self._status_action.setEnabled(False)
        self._menu.addAction(self._status_action)
        self._menu.addSeparator()

        self._toggle_action = QAction("Resume Tracking", self._menu)
        self._toggle_action.triggered.connect(self._on_toggle_clicked)
        self._menu.addAction(self._toggle_action)
        self._needs_consent = True

        snooze_menu = QMenu("Snooze", self._menu)
        for mins in (5, 15, 30, 60):
            act = QAction(f"{mins} minutes", snooze_menu)
            act.triggered.connect(lambda _checked=False, m=mins: self.snooze_requested.emit(m))
            snooze_menu.addAction(act)
        self._menu.addMenu(snooze_menu)
        self._menu.addSeparator()

        preview_action = QAction("Preview Animated Eye", self._menu)
        preview_action.triggered.connect(self.preview_blink_requested.emit)
        self._menu.addAction(preview_action)

        break_action = QAction("Take 20-20-20 Break Now", self._menu)
        break_action.triggered.connect(self.break_now_requested.emit)
        self._menu.addAction(break_action)

        calibrate_action = QAction("Calibrate Eyes...", self._menu)
        calibrate_action.triggered.connect(self.calibrate_requested.emit)
        self._menu.addAction(calibrate_action)

        settings_action = QAction("Settings && Stats...", self._menu)
        settings_action.triggered.connect(self.settings_requested.emit)
        self._menu.addAction(settings_action)
        self._menu.addSeparator()

        quit_action = QAction("Quit", self._menu)
        quit_action.triggered.connect(self.quit_requested.emit)
        self._menu.addAction(quit_action)

        self._tray.setContextMenu(self._menu)
        self._tray.activated.connect(self._on_activated)

    def show(self) -> None:
        self._tray.show()

    def hide(self) -> None:
        self._tray.hide()

    def update_status(
        self,
        *,
        visual_state: TrayVisualState,
        status_text: str,
        consent_granted: bool,
        manual_paused: bool,
    ) -> None:
        self._needs_consent = not consent_granted
        self._tray.setIcon(self._icons[visual_state])
        self._tray.setToolTip(f"Blink More — {status_text}")
        self._status_action.setText(status_text)
        if not consent_granted:
            self._toggle_action.setText("Allow Camera Permission...")
        elif manual_paused:
            self._toggle_action.setText("Resume Tracking")
        else:
            self._toggle_action.setText("Pause Tracking (Release Camera)")

    def _on_toggle_clicked(self) -> None:
        if self._needs_consent:
            self.grant_consent_requested.emit()
        else:
            self.toggle_pause_requested.emit()

    def _on_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self.settings_requested.emit()
