# Unstare

A lightweight, privacy-first Ubuntu desktop assistant that helps you break screen stare and prevent dry eyes — using local CPU-only webcam blink detection, a calm animated vector eye overlay, and optional 20-20-20 eye breaks.

> **Scope & Compatibility:** Built primarily for **Ubuntu 24.04 (X11 / GNOME)** and forward-compatible with **Ubuntu 26.04 (GNOME Wayland)** via a bundled companion GNOME Shell extension. Shared as-is under the MIT License — PRs and issues welcome!

## Why Unstare?

- **100% local & privacy-first:** Camera frames are processed strictly in RAM and immediately discarded. Nothing is ever saved to disk or sent over the network. By default, Unstare prompts for permission before opening the camera on every launch.
- **Zero dedicated GPU impact:** MediaPipe Face Landmarker runs strictly on **CPU** (capped threads, `nice +10`, adaptive `15 FPS` → `2 FPS` → `0 FPS`), leaving NVIDIA/AMD dGPUs at **0 MiB VRAM** for games, rendering, or ML workloads.
- **Side-angle dual-monitor friendly:** Yaw-weighted eye scoring + adaptive low-light open baseline + a 5-second live calibration wizard work reliably even when a laptop webcam sees you from ~35–45° while looking at an external display.
- **Respects your webcam (PipeWire multi-app sharing + auto-release):** Streams through **PipeWire** (`pipewiresrc`) when available so modern PipeWire/Portal apps (Firefox, Chrome with PipeWire camera, OBS, GNOME Camera, Flatpaks) can share the camera simultaneously, with automatic V4L2 fallback. Also automatically releases the camera whenever paused, snoozed, screen-locked, idle, or when an active microphone/call is detected (for legacy direct-V4L2 apps).
- **Calm animated vector eye overlay:** Configurable screen monitor (`Active`, `Primary`, `Secondary`, `All`), 9-point position, size, opacity, theme, and dismissal friction (`Blink to dismiss`, `Passive`, `Manual`, `Escalating`) — never steals keyboard focus.
- **Fullscreen-safe gaming mode:** Keeps blink reminders active during fullscreen games by forcing click-through corner placement, deferring 20-20-20 breaks until fullscreen exits, and offering an optional soft audio chime.
- **Optional 20-20-20 breaks & local stats:** Independent distant-gaze break timer plus a tiny local SQLite table of hourly/daily blink-rate aggregates (counters only).

## Requirements

- Ubuntu 24.04 LTS (X11 / GNOME) or Ubuntu 26.04 LTS (GNOME Wayland)
- [`uv`](https://docs.astral.sh/uv/) (manages an isolated Python 3.12 runtime automatically, even on Ubuntu 26.04's Python 3.14)
- A V4L2 webcam (`/dev/video*`)

## Install as an Ubuntu Desktop App

```bash
git clone https://github.com/serhii-maksymenko/unstare.git
cd unstare
make install
```

This installs `~/.local/bin/unstare` into an isolated Python 3.12 `uv` tool environment along with an Ubuntu App Launcher entry and vector icon. Press **Super** and search for **Unstare** to launch it.

### Updating & Uninstalling

```bash
git pull
make update      # Reinstalls binary and refreshes desktop entry/icon
```

```bash
make uninstall   # Removes binary, launcher, icon, and autostart (keeps ~/.config/unstare & stats)
```

### Ubuntu 26.04 (GNOME Wayland) Companion Extension

Ubuntu 24.04 (X11) works out of the box with no extensions. On Ubuntu 26.04 (GNOME Wayland), link the tiny bundled GNOME Shell extension for native compositor positioning and fullscreen detection:

```bash
make install-gnome-ext
# Log out and back in, then:
gnome-extensions enable unstare@local
```

## Development

```bash
uv sync --python 3.12
uv run unstare   # Run directly from source
make check       # ruff check + ruff format --check + mypy src + pytest
make fmt         # Auto-format with ruff
make diag        # 10-second in-memory side-angle camera diagnostic
```

See [docs/architecture.md](docs/architecture.md) and [docs/decisions.md](docs/decisions.md) for architecture and design rationale.

## License

[MIT](LICENSE)
