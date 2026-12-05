# Architecture Decisions

Concise log of key technical choices for `blink-more` so future changes stay consistent.

---

## 2026-12-06 — Python 3.12 (via `uv`) + PySide6 + MediaPipe CPU-only

- **Context:** Need low CPU usage, zero NVIDIA RTX 2060 VRAM usage, Python preference, and compatibility across Ubuntu 24.04 (Python 3.12) and Ubuntu 26.04 (Python 3.14).
- **Decision:** Use Python 3.12 managed by `uv`, PySide6 for desktop UI, and MediaPipe Face Landmarker (Tasks API) strictly on CPU with 1–2 threads and `nice +10`.
- **Trade-offs:** Slightly larger RAM (~80–120 MB) than a pure Rust binary, but far lighter than Electron (~300+ MB + GPU process), much faster to iterate on, and provides accurate blendshape + 3D landmark blink signals out of the box. Pinning Python 3.12 in `uv` avoids MediaPipe wheel gaps on Ubuntu 26.04's Python 3.14.

## 2026-12-06 — Pure-Python `domain/` Layer With Injected Timestamps

- **Context:** Blink state machines, friction escalation, 20-20-20 breaks, and auto-pause rules have subtle timing edge cases that are painful to test through a live webcam or GUI.
- **Decision:** Keep all business logic in `src/blink_more/domain/` with zero UI/OpenCV/MediaPipe/OS imports and explicit timestamp parameters.
- **Trade-offs:** Minor extra plumbing in `app.py`, huge payoff in deterministic sub-second `pytest` suites and clean maintainability.

## 2026-12-06 — Pluggable `OverlayBackend` (X11 Now, GNOME Extension on 26.04 Wayland)

- **Context:** Ubuntu 24.04 runs GNOME on X11, while Ubuntu 26.04 removes the GNOME X11 session (Wayland-only) and Mutter does not support `wlr-layer-shell`.
- **Decision:** Hide overlay rendering behind `ui/overlay/base.py`. Ship a direct PySide6 X11 backend first, and pair it with a tiny D-Bus-controlled GNOME Shell extension for native positioned overlays on GNOME Wayland.
- **Trade-offs:** Maintains two small renderer implementations (PySide6 `QPainter` + GNOME Cairo), both drawing the same simple vector eye, avoiding fragile Wayland positioning hacks.

## 2026-12-06 — Adaptive `640x360` YUYV Capture + Explicit Camera Release

- **Context:** Holding `/dev/video0` at 720p/30 FPS wastes CPU and blocks video calls on Linux V4L2.
- **Decision:** Capture at `640x360` YUYV, infer at 15 FPS when tracking, drop to 1–2 FPS when no face is seen, and fully release the camera device on pause, lock, idle, or detected call activity. Require explicit user permission before first camera access.
- **Trade-offs:** 15 FPS (~67 ms frame spacing) is the lower safe bound for 150–250 ms human blinks; we will validate this empirically in the side-angle camera diagnostic and bump to 20 FPS if needed.

## 2026-12-06 — Local SQLite Aggregates Only (No Raw Events or Media)

- **Context:** Stats help verify whether blink habits improve, without turning the app into a surveillance log.
- **Decision:** Store only hourly/daily aggregate counters (blink count, active tracking minutes, reminder count, break count) in `~/.local/share/blink-more/stats.db`. Never persist video frames or raw facial coordinates.
