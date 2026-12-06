"""Tests for 9-point overlay anchor placement math and preview lifecycle."""

from __future__ import annotations

import os

from PySide6.QtWidgets import QApplication

from unstare.config.schema import OverlayConfig
from unstare.domain.models import OverlayCommand, OverlayKind, OverlayPosition
from unstare.ui.overlay.x11_backend import X11OverlayBackend, compute_anchor_point


def test_anchor_points_on_secondary_monitor() -> None:
    # Secondary monitor at x=1920, y=0, 1920x1080; overlay 200x120; margin 30
    assert compute_anchor_point(1920, 0, 1920, 1080, 200, 120, OverlayPosition.TOP_LEFT, 30) == (
        1950,
        30,
    )
    assert compute_anchor_point(1920, 0, 1920, 1080, 200, 120, OverlayPosition.TOP_RIGHT, 30) == (
        1920 + 1920 - 200 - 30,
        30,
    )
    assert compute_anchor_point(1920, 0, 1920, 1080, 200, 120, OverlayPosition.CENTER, 30) == (
        1920 + (1920 - 200) // 2,
        (1080 - 120) // 2,
    )
    assert compute_anchor_point(
        1920, 0, 1920, 1080, 200, 120, OverlayPosition.BOTTOM_CENTER, 30
    ) == (
        1920 + (1920 - 200) // 2,
        1080 - 120 - 30,
    )


def test_preview_not_killed_by_routine_hide_commands() -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    _app = QApplication.instance() or QApplication([])
    backend = X11OverlayBackend()
    style = OverlayConfig()
    try:
        backend.preview_once(style, OverlayKind.BLINK)
        assert backend._widgets and backend._widgets[0].isVisible()

        # Routine tracking frames (including blink confirmations) must not cancel an active preview.
        backend.preview_once(style, OverlayKind.BREAK_20_20_20, break_seconds=25)
        assert backend._widgets and backend._widgets[0].isVisible()
        backend.apply(OverlayCommand(visible=False), style)
        backend.apply(OverlayCommand(visible=False, confirm_blink=True), style)
        backend.apply(OverlayCommand(visible=True, kind=OverlayKind.BLINK), style)
        assert backend._widgets[0].isVisible()
        assert backend._widgets[0]._command.kind == OverlayKind.BREAK_20_20_20
        assert backend._widgets[0]._command.total_seconds == 25
        # Exercise warm-amber break card paintEvent without errors.
        assert not backend._widgets[0].grab().isNull()
    finally:
        backend.close()


def test_overlay_widens_for_long_caption() -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    _app = QApplication.instance() or QApplication([])
    backend = X11OverlayBackend()
    style = OverlayConfig(size_px=96)
    try:
        backend.apply(OverlayCommand(visible=True, message="Blink"), style)
        short_w = backend._widgets[0].width()

        backend.apply(
            OverlayCommand(visible=True, message="Blink preview (click to close)"),
            style,
        )
        long_w = backend._widgets[0].width()
        assert long_w > short_w
    finally:
        backend.close()
