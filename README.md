# Blink More

A lightweight, local-first Ubuntu desktop assistant that monitors your blink rate using your webcam and reminds you to blink (and take optional 20-20-20 eye breaks) with a calm animated eye overlay.

## Design Goals

- **Privacy-first:** All vision inference runs locally in memory. Frames are never saved or uploaded, and the camera is only opened after explicit permission.
- **Minimal resource footprint:** CPU-only MediaPipe inference (`640x360`, adaptive `15 FPS` / `2 FPS` / `0 FPS`), capped to 1–2 threads at `nice +10`, keeping dedicated GPUs (e.g., NVIDIA RTX 2060) completely untouched (`0 MiB` VRAM).
- **Side-angle friendly:** Yaw-weighted, baseline-adaptive blink detection designed for dual-monitor setups where the laptop webcam sees your face from ~35–45°.
- **Configurable animated eye overlay:** Choose monitor (`Active`, `Primary`, `Secondary`, `All`), 9-point screen position, size, opacity, theme, and dismissal friction (`Blink to dismiss`, `Passive`, `Manual`, `Escalating`) without stealing keyboard focus.
- **Ubuntu 24.04 & 26.04 ready:** Python 3.12 managed via `uv`, with interchangeable X11 and GNOME Wayland overlay backends.

## Install as an Ubuntu Desktop App

Install Blink More into an isolated Python 3.12 `uv` tool environment with an Ubuntu App Launcher entry & icon (survives Ubuntu 26.04's Python 3.14 upgrade):

```bash
make install
```

After pulling updates or making changes:

```bash
git pull
make update
```

To uninstall (keeps your saved config & local stats):

```bash
make uninstall
```

## Run From Source (Development)

```bash
uv sync --python 3.12
uv run blink-more
```

On first run, Blink More stays paused until you explicitly approve camera tracking in the permission dialog.

### Ubuntu 26.04 (GNOME Wayland) Overlay Extension

Ubuntu 24.04 (X11) works out of the box with no extensions. On Ubuntu 26.04 (GNOME Wayland), install the tiny bundled companion extension for native compositor positioning and fullscreen detection:

```bash
make install-gnome-ext
# Log out and back in, then:
gnome-extensions enable blink-more@local
```

## Development & Quality Gate

```bash
make check    # ruff check + ruff format --check + mypy src + pytest
make fmt      # auto-format with ruff
make diag     # 10-second in-memory side-angle camera diagnostic
```

See [docs/architecture.md](docs/architecture.md) and [docs/decisions.md](docs/decisions.md) for architecture and design rationale.
