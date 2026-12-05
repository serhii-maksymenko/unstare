"""Ubuntu GNOME desktop state polling (screen lock, idle time, calls, fullscreen).

Uses D-Bus (org.gnome.ScreenSaver, org.gnome.Mutter.IdleMonitor) and PipeWire/Pulse
(pactl) so the same adapter works across Ubuntu 24.04 (X11) and 26.04 (Wayland).
"""

from __future__ import annotations

import os
import re
import subprocess
import time
from datetime import datetime

from blink_more.domain.models import DesktopState

_UINT64_RE = re.compile(r"uint64\s+(\d+)")
_WIN_ID_RE = re.compile(r"(0x[0-9a-fA-F]+)")


def _run_cmd(args: list[str], timeout: float = 0.4) -> str | None:
    try:
        out = subprocess.check_output(
            args,
            text=True,
            stderr=subprocess.DEVNULL,
            timeout=timeout,
        )
        return out.strip()
    except (FileNotFoundError, subprocess.SubprocessError):
        return None


def is_wayland_session() -> bool:
    return os.environ.get("XDG_SESSION_TYPE", "").lower() == "wayland"


def parse_screensaver_active(output: str | None) -> bool:
    return output is not None and "true" in output.lower()


def parse_idle_ms(output: str | None) -> float:
    if not output:
        return 0.0
    m = _UINT64_RE.search(output)
    return int(m.group(1)) / 1000.0 if m else 0.0


def parse_pactl_call_active(output: str | None) -> bool:
    """Return True if any non-corked audio capture stream is active."""
    if not output:
        return False
    blocks = output.split("Source Output #")
    for block in blocks[1:]:
        lower = block.lower()
        if "corked: yes" in lower:
            continue
        if 'application.name = "gnome settings"' in lower:
            continue
        if 'media.name = "peak detect"' in lower:
            continue
        return True
    return False


class DesktopStateMonitor:
    """Polls GNOME desktop state cleanly without blocking the UI thread."""

    def __init__(self, check_interval_sec: float = 2.0) -> None:
        self._interval = check_interval_sec
        self._last_poll = -1e9
        self._cached_locked = False
        self._cached_idle = 0.0
        self._cached_call = False
        self._cached_fullscreen = False
        self._wayland = is_wayland_session()

    def sample(
        self, now_mono: float | None = None, *, camera_available: bool = True
    ) -> DesktopState:
        now = time.monotonic() if now_mono is None else now_mono
        if (now - self._last_poll) >= self._interval:
            self._last_poll = now
            self._poll()
        local_dt = datetime.now()
        return DesktopState(
            timestamp=now,
            local_hour=local_dt.hour,
            local_minute=local_dt.minute,
            screen_locked=self._cached_locked,
            idle_seconds=self._cached_idle,
            call_active=self._cached_call,
            fullscreen_active=self._cached_fullscreen,
            camera_available=camera_available,
        )

    def _poll(self) -> None:
        ss = _run_cmd(
            [
                "gdbus",
                "call",
                "--session",
                "--dest",
                "org.gnome.ScreenSaver",
                "--object-path",
                "/org/gnome/ScreenSaver",
                "--method",
                "org.gnome.ScreenSaver.GetActive",
            ]
        )
        self._cached_locked = parse_screensaver_active(ss)

        idle = _run_cmd(
            [
                "gdbus",
                "call",
                "--session",
                "--dest",
                "org.gnome.Mutter.IdleMonitor",
                "--object-path",
                "/org/gnome/Mutter/IdleMonitor/Core",
                "--method",
                "org.gnome.Mutter.IdleMonitor.GetIdletime",
            ]
        )
        self._cached_idle = parse_idle_ms(idle)

        short_sources = _run_cmd(["pactl", "list", "short", "source-outputs"])
        if short_sources:
            full_sources = _run_cmd(["pactl", "list", "source-outputs"])
            self._cached_call = parse_pactl_call_active(full_sources)
        else:
            self._cached_call = False

        self._cached_fullscreen = self._check_fullscreen()

    def _check_fullscreen(self) -> bool:
        if self._wayland:
            # Query companion GNOME Shell extension if active on Ubuntu 26.04 Wayland.
            out = _run_cmd(
                [
                    "gdbus",
                    "call",
                    "--session",
                    "--dest",
                    "org.gnome.Shell",
                    "--object-path",
                    "/org/blinkmore/Overlay",
                    "--method",
                    "org.blinkmore.Overlay.IsFullscreenActive",
                ]
            )
            return out is not None and "true" in out.lower()

        active = _run_cmd(["xprop", "-root", "_NET_ACTIVE_WINDOW"])
        if not active:
            return False
        m = _WIN_ID_RE.search(active)
        if not m or m.group(1) == "0x0":
            return False
        state = _run_cmd(["xprop", "-id", m.group(1), "_NET_WM_STATE"])
        return state is not None and "_NET_WM_STATE_FULLSCREEN" in state
