"""OverlayBackend protocol decoupling domain reminders from X11 / GNOME Wayland."""

from __future__ import annotations

from collections.abc import Callable
from typing import Protocol

from blink_more.config.schema import OverlayConfig
from blink_more.domain.models import OverlayCommand, OverlayKind


class OverlayBackend(Protocol):
    """Abstract overlay renderer consumed by app.py."""

    def set_dismiss_callback(self, cb: Callable[[OverlayKind], None] | None) -> None: ...

    def apply(self, command: OverlayCommand, style: OverlayConfig) -> None: ...

    def preview_once(
        self,
        style: OverlayConfig,
        kind: OverlayKind = OverlayKind.BLINK,
        break_seconds: int = 20,
    ) -> None: ...

    def close(self) -> None: ...
