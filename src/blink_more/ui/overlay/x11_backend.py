"""Ubuntu 24.04 (X11) multi-monitor transparent animated eye overlay backend."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QPoint, QTimer
from PySide6.QtGui import QCursor, QGuiApplication, QScreen

from blink_more.config.schema import OverlayConfig
from blink_more.domain.models import (
    MonitorTarget,
    OverlayCommand,
    OverlayKind,
    OverlayPosition,
)
from blink_more.ui.overlay.eye_widget import AnimatedEyeOverlayWidget


def compute_anchor_point(
    avail_x: int,
    avail_y: int,
    avail_w: int,
    avail_h: int,
    win_w: int,
    win_h: int,
    position: OverlayPosition,
    margin: int,
) -> tuple[int, int]:
    """Compute top-left (x, y) coordinates on a monitor for any 9-point anchor."""
    if position in (
        OverlayPosition.TOP_LEFT,
        OverlayPosition.CENTER_LEFT,
        OverlayPosition.BOTTOM_LEFT,
    ):
        x = avail_x + margin
    elif position in (
        OverlayPosition.TOP_RIGHT,
        OverlayPosition.CENTER_RIGHT,
        OverlayPosition.BOTTOM_RIGHT,
    ):
        x = avail_x + avail_w - win_w - margin
    else:
        x = avail_x + (avail_w - win_w) // 2

    if position in (
        OverlayPosition.TOP_LEFT,
        OverlayPosition.TOP_CENTER,
        OverlayPosition.TOP_RIGHT,
    ):
        y = avail_y + margin
    elif position in (
        OverlayPosition.BOTTOM_LEFT,
        OverlayPosition.BOTTOM_CENTER,
        OverlayPosition.BOTTOM_RIGHT,
    ):
        y = avail_y + avail_h - win_h - margin
    else:
        y = avail_y + (avail_h - win_h) // 2

    return x, y


class X11OverlayBackend:
    """Renders the animated eye overlay across one or all monitors on X11 (or XWayland)."""

    def __init__(self) -> None:
        self._widgets: list[AnimatedEyeOverlayWidget] = []
        self._dismiss_cb: Callable[[OverlayKind], None] | None = None
        self._preview_timer = QTimer()
        self._preview_timer.setSingleShot(True)
        self._preview_timer.timeout.connect(self._hide_all)

    def set_dismiss_callback(self, cb: Callable[[OverlayKind], None] | None) -> None:
        self._dismiss_cb = cb
        for w in self._widgets:
            w.set_dismiss_callback(self._handle_widget_dismiss)

    def _handle_widget_dismiss(self, kind: OverlayKind) -> None:
        if self._preview_timer.isActive():
            self._preview_timer.stop()
            self._hide_all()
            return
        if self._dismiss_cb is not None:
            self._dismiss_cb(kind)

    def _target_screens(self, target: MonitorTarget) -> list[QScreen]:
        screens = QGuiApplication.screens()
        if not screens:
            return []
        primary = QGuiApplication.primaryScreen() or screens[0]
        if target == MonitorTarget.ALL:
            return list(screens)
        if target == MonitorTarget.PRIMARY:
            return [primary]
        if target == MonitorTarget.SECONDARY:
            others = [s for s in screens if s is not primary]
            return [others[0]] if others else [primary]
        # ACTIVE: monitor under the cursor.
        active = QGuiApplication.screenAt(QCursor.pos())
        return [active] if active is not None else [primary]

    def _ensure_widget_count(self, count: int) -> None:
        while len(self._widgets) < count:
            self._widgets.append(AnimatedEyeOverlayWidget(on_dismiss=self._handle_widget_dismiss))
        while len(self._widgets) > count:
            w = self._widgets.pop()
            w.hide()
            w.deleteLater()

    def _hide_all(self) -> None:
        hide_cmd = OverlayCommand(visible=False)
        for w in self._widgets:
            w.apply_state(hide_cmd, OverlayConfig())

    def apply(self, command: OverlayCommand, style: OverlayConfig) -> None:
        if command.visible or command.confirm_blink:
            self._preview_timer.stop()
        elif self._preview_timer.isActive():
            # Do not let routine visible=False tracking frames kill an active preview.
            return
        screens = self._target_screens(style.monitor)
        if not screens:
            return

        if not command.visible and not command.confirm_blink:
            for w in self._widgets:
                w.apply_state(command, style)
            return

        self._ensure_widget_count(len(screens))
        for widget, screen in zip(self._widgets, screens, strict=True):
            widget.apply_state(command, style)
            geom = screen.availableGeometry()
            x, y = compute_anchor_point(
                geom.x(),
                geom.y(),
                geom.width(),
                geom.height(),
                widget.width(),
                widget.height(),
                style.position,
                style.margin_px,
            )
            widget.move(QPoint(x, y))

    def preview_once(
        self,
        style: OverlayConfig,
        kind: OverlayKind = OverlayKind.BLINK,
    ) -> None:
        cmd = OverlayCommand(
            visible=True,
            kind=kind,
            intensity=1.0,
            click_through=False,
            remaining_seconds=20 if kind == OverlayKind.BREAK_20_20_20 else 0,
            message="Look 20 ft away (20s)"
            if kind == OverlayKind.BREAK_20_20_20
            else "Blink preview (click to close)",
        )
        self.apply(cmd, style)
        self._preview_timer.start(5000)

    def close(self) -> None:
        self._preview_timer.stop()
        for w in self._widgets:
            w.hide()
            w.close()
        self._widgets.clear()
