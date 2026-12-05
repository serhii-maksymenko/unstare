"""XDG autostart (.desktop) management for Ubuntu GNOME."""

from __future__ import annotations

import os
import shlex
import sys
from pathlib import Path

DESKTOP_FILENAME = "blink-more.desktop"


def default_autostart_dir() -> Path:
    xdg = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg) if xdg else Path.home() / ".config"
    return base / "autostart"


def default_exec_cmd(installed_bin: Path | None = None) -> list[str]:
    """Prefer installed ~/.local/bin/blink-more when present, else current Python module."""
    candidate = installed_bin or (Path.home() / ".local" / "bin" / "blink-more")
    if candidate.exists() and os.access(candidate, os.X_OK):
        return [str(candidate)]
    return [sys.executable, "-m", "blink_more"]


def build_desktop_entry(exec_cmd: list[str] | None = None) -> str:
    cmd = exec_cmd or default_exec_cmd()
    exec_line = " ".join(shlex.quote(part) for part in cmd)
    return (
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Name=Blink More\n"
        "Comment=Low-resource local blink and eye-care assistant\n"
        f"Exec={exec_line}\n"
        "Icon=blink-more\n"
        "Terminal=false\n"
        "X-GNOME-Autostart-enabled=true\n"
    )


class AutostartManager:
    """Enables or disables XDG login autostart via ~/.config/autostart/blink-more.desktop."""

    def __init__(self, autostart_dir: Path | None = None) -> None:
        self._dir = autostart_dir or default_autostart_dir()

    @property
    def desktop_file(self) -> Path:
        return self._dir / DESKTOP_FILENAME

    def is_enabled(self) -> bool:
        return self.desktop_file.exists()

    def set_enabled(self, enabled: bool, exec_cmd: list[str] | None = None) -> None:
        if enabled:
            self._dir.mkdir(parents=True, exist_ok=True)
            self.desktop_file.write_text(build_desktop_entry(exec_cmd), encoding="utf-8")
        elif self.desktop_file.exists():
            self.desktop_file.unlink()
