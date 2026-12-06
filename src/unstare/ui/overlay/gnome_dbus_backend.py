"""Ubuntu 26.04 GNOME Wayland D-Bus overlay bridge with automatic fallback."""

from __future__ import annotations

import logging
import subprocess
import time
from collections.abc import Callable

from unstare.config.schema import OverlayConfig
from unstare.domain.models import OverlayCommand, OverlayKind
from unstare.system.desktop_state import is_wayland_session
from unstare.ui.overlay.base import OverlayBackend
from unstare.ui.overlay.x11_backend import X11OverlayBackend

logger = logging.getLogger(__name__)

DBUS_DEST = "org.gnome.Shell"
DBUS_PATH = "/org/unstare/Overlay"
DBUS_IFACE = "org.unstare.Overlay"


def is_gnome_extension_available() -> bool:
    try:
        out = subprocess.check_output(
            [
                "gdbus",
                "call",
                "--session",
                "--dest",
                DBUS_DEST,
                "--object-path",
                DBUS_PATH,
                "--method",
                f"{DBUS_IFACE}.Ping",
            ],
            text=True,
            stderr=subprocess.DEVNULL,
            timeout=0.4,
        )
        return "pong" in out.lower()
    except (FileNotFoundError, subprocess.SubprocessError):
        return False


class GnomeDbusOverlayBackend:
    """Controls the companion GNOME Shell extension on Wayland; falls back to X11/XWayland."""

    def __init__(self, fallback: X11OverlayBackend | None = None) -> None:
        self._fallback = fallback or X11OverlayBackend()
        self._preview_until = 0.0
        self._extension_ready = is_wayland_session() and is_gnome_extension_available()
        if is_wayland_session():
            if self._extension_ready:
                logger.info("Using GNOME Shell extension overlay backend on Wayland")
            else:
                logger.info(
                    "GNOME Shell extension unstare@local not active; falling back to Qt overlay"
                )

    def set_dismiss_callback(self, cb: Callable[[OverlayKind], None] | None) -> None:
        self._fallback.set_dismiss_callback(cb)

    def _call_ext(self, method: str, *args: str) -> bool:
        try:
            subprocess.run(
                [
                    "gdbus",
                    "call",
                    "--session",
                    "--dest",
                    DBUS_DEST,
                    "--object-path",
                    DBUS_PATH,
                    "--method",
                    f"{DBUS_IFACE}.{method}",
                    *args,
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=0.4,
                check=True,
            )
            return True
        except (FileNotFoundError, subprocess.SubprocessError):
            self._extension_ready = False
            return False

    def apply(self, command: OverlayCommand, style: OverlayConfig) -> None:
        if not self._extension_ready:
            self._fallback.apply(command, style)
            return

        if time.monotonic() < self._preview_until:
            return

        if command.confirm_blink:
            if not self._call_ext("ConfirmBlink"):
                self._fallback.apply(command, style)
            return

        if not command.visible:
            if not self._call_ext("Hide"):
                self._fallback.apply(command, style)
            return

        ok = self._call_ext(
            "Show",
            str(command.kind),
            str(style.position),
            str(style.monitor),
            str(style.size_px),
            str(style.margin_px),
            f"{style.opacity:.2f}",
            f"{command.intensity:.2f}",
            "true" if command.click_through else "false",
            command.message,
            str(command.remaining_seconds),
            str(command.total_seconds),
        )
        if not ok:
            self._fallback.apply(command, style)

    def preview_once(
        self,
        style: OverlayConfig,
        kind: OverlayKind = OverlayKind.BLINK,
        break_seconds: int = 20,
    ) -> None:
        if not self._extension_ready:
            self._fallback.preview_once(style, kind, break_seconds=break_seconds)
            return
        self._preview_until = time.monotonic() + 5.0
        self._call_ext(
            "PreviewOnce",
            str(kind),
            str(style.position),
            str(style.monitor),
            str(style.size_px),
            str(style.margin_px),
            f"{style.opacity:.2f}",
            str(break_seconds),
        )

    def close(self) -> None:
        if self._extension_ready:
            self._call_ext("Hide")
        self._fallback.close()


def create_overlay_backend() -> OverlayBackend:
    if is_wayland_session():
        return GnomeDbusOverlayBackend()
    return X11OverlayBackend()
