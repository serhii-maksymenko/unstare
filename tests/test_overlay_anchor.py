"""Tests for 9-point overlay anchor placement math."""

from __future__ import annotations

from blink_more.domain.models import OverlayPosition
from blink_more.ui.overlay.x11_backend import compute_anchor_point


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
