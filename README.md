# Blink More

A lightweight, local-first Ubuntu desktop assistant that monitors your blink rate using your webcam and reminds you to blink (and take optional 20-20-20 eye breaks) with a calm animated eye overlay.

## Design Goals

- **Privacy-first:** All vision inference runs locally in memory. Frames are never saved or uploaded, and the camera is only opened after explicit permission.
- **Minimal resource footprint:** CPU-only MediaPipe inference (`640x360`, adaptive `15 FPS` / `1-2 FPS` / `0 FPS`), capped to 1–2 threads at `nice +10`, keeping dedicated GPUs (e.g., NVIDIA RTX) completely untouched (`0 MiB` VRAM).
- **Side-angle friendly:** Designed for dual-monitor setups where the laptop webcam sees your face from an angle while you look at an external display.
- **Configurable animated eye overlay:** Choose monitor, 9-point screen position, size, opacity, and dismissal friction (passive, blink-to-dismiss, manual, or escalating) without stealing focus.
- **Ubuntu 24.04 & 26.04 ready:** Python 3.12 managed via `uv`, with interchangeable X11 and GNOME Wayland overlay backends.

## Features (Planned v1)

- System tray icon with quick Pause / Release Camera, Snooze, and live status.
- Animated vector eye overlay with configurable position, monitor target, and friction.
- Side-angle-aware blink detection (blendshapes + EAR) with a 5-second personal calibration wizard.
- Smart auto-pause (screen lock, idle, active video/audio call, fullscreen apps, quiet hours).
- Optional 20-20-20 distant-gaze micro-break reminders.
- Lightweight local SQLite stats (hourly/daily blink-rate aggregates only).
- XDG autostart toggle (`~/.config/autostart/blink-more.desktop`).

## Development

```bash
uv sync
uv run ruff check .
uv run mypy src
uv run pytest
```

See [docs/architecture.md](docs/architecture.md) and [docs/decisions.md](docs/decisions.md) for architecture and design rationale.
