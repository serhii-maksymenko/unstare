# Architecture Decisions

Concise log of key technical choices for `unstare` so future changes stay consistent.

---

## 2026-12-06 — Python 3.12 (via `uv`) + PySide6-Essentials + MediaPipe CPU-only

- **Context:** Need low CPU usage, zero dedicated GPU VRAM usage, Python maintainability, and compatibility across Ubuntu 24.04 (Python 3.12) and Ubuntu 26.04 (Python 3.14).
- **Decision:** Use Python 3.12 managed by `uv`, `PySide6-Essentials` (avoiding ~170 MB of unused WebEngine/Addons), and MediaPipe Face Landmarker (Tasks API) strictly on CPU with capped threads (`cv2.setNumThreads(2)`) and `nice +10`.
- **Trade-offs:** Slightly larger RAM than a pure Rust binary, but far lighter than Electron (no Chromium GPU process), much faster to iterate on, and provides accurate blendshape + 3D landmark blink signals out of the box. Pinning Python 3.12 in `uv` avoids MediaPipe wheel gaps on Ubuntu 26.04's Python 3.14.

## 2026-12-06 — Pure-Python `domain/` Layer With Injected Timestamps

- **Context:** Blink state machines, friction escalation, 20-20-20 breaks, and auto-pause rules have subtle timing edge cases that are painful to test through a live webcam or GUI.
- **Decision:** Keep all business logic in `src/unstare/domain/` with zero UI/OpenCV/MediaPipe/OS imports and explicit timestamp parameters.
- **Trade-offs:** Minor extra plumbing in `app.py`, huge payoff in deterministic sub-second `pytest` suites and clean maintainability.

## 2026-12-06 — Pluggable `OverlayBackend` (X11 Now, GNOME Extension on 26.04 Wayland)

- **Context:** Ubuntu 24.04 runs GNOME on X11, while Ubuntu 26.04 removes the GNOME X11 session (Wayland-only) and Mutter does not support `wlr-layer-shell`.
- **Decision:** Hide overlay rendering behind `ui/overlay/base.py`. Ship a direct PySide6 X11 backend (`Qt.WindowType.ToolTip` so overlays stack above dialogs without stealing focus), and pair it with a tiny D-Bus-controlled GNOME Shell extension (`unstare@local`) for native positioned overlays on GNOME Wayland.
- **Trade-offs:** Maintains two small renderer implementations (PySide6 `QPainter` + GNOME Cairo), both drawing the same simple vector eye, avoiding fragile Wayland positioning hacks.

## 2026-12-06 — Adaptive `640x360` YUYV Capture + Per-Session Camera Consent

- **Context:** Holding `/dev/video0` at 720p/30 FPS wastes CPU and blocks video calls on Linux V4L2.
- **Decision:** Capture at `640x360` YUYV, infer at 15 FPS when tracking, drop to 2 FPS when no face is seen, and fully release the camera device on pause, lock, idle, or detected PipeWire call activity. Default to prompting for camera consent on every launch (`StartupCameraMode.PROMPT`), configurable in Settings.
- **Trade-offs:** Slight extra click on startup in exchange for explicit, transparent privacy control.

## 2026-12-06 — Local SQLite Aggregates Only (No Raw Events or Media)

- **Context:** Stats help verify whether blink habits improve, without turning the app into a surveillance log.
- **Decision:** Store only hourly/daily aggregate counters (blink count, active tracking minutes, reminder count, break count) in `~/.local/share/unstare/stats.db` with `wal_autocheckpoint=100` and 30s batched flushes. Never persist video frames or raw facial coordinates.

## 2026-12-06 — Empirical Side-Angle Camera Baseline (Diagnostic Findings)

- **Context:** Tested `/dev/video0` (`640x360` YUYV) on a laptop with an external monitor (`~+39°` head yaw, Intel i7-10750H + dedicated NVIDIA GPU) in dim evening lighting.
- **Findings:**
  - `100%` face lock at `+39°` median yaw in steady posture; camera-facing eye blendshape had a crisp open baseline and sharp blink peaks (`~0.73–0.81`) with deep aspect-corrected pixel EAR drops (`~0.20 -> 0.025`).
  - Open-eye baseline shifts with lighting and gaze angle, while prolonged downward glances elevate blendshapes for 1–2s.
  - Low-light auto-exposure naturally reduced camera delivery to `10–14 FPS`; pacing uses a `0.85x` tolerance so frames aren't dropped unnecessarily.
  - Resource footprint: `~3–4%` total CPU (at `nice +10`), **`0 MiB` dedicated GPU VRAM**, and `/dev/video0` released cleanly immediately on stop.
- **Decision:** Weight the camera-facing eye higher based on head yaw, adapt per-eye open baselines slowly on open frames, compute EAR in pixel coordinates, and filter pulses to `40–700 ms`.

## 2026-12-06 — PipeWire Camera Backend (`pipewiresrc`) With V4L2 Fallback

- **Context:** Direct V4L2 (`/dev/video0`) is single-consumer on Linux, blocking other apps from sharing the webcam while Unstare is tracking.
- **Decision:** Introduce a small `FrameSource` protocol in `src/unstare/vision/sources.py`. Prefer `PipeWireFrameSource` (`gst-launch-1.0 pipewiresrc` with `videorate max-rate` + fast `videoscale` -> `640x360` RGB) when PipeWire and GStreamer `pipewiresrc` are available, falling back automatically to `V4L2FrameSource` (OpenCV).
- **Trade-offs:** Enables true multi-app sharing with modern PipeWire/Portal apps (Firefox, OBS, Flatpaks, GNOME Camera, Chrome PipeWire) with zero kernel modules (`v4l2loopback` avoided) and no extra Python deps. Legacy direct-V4L2 apps still require pausing or auto-pause-on-call, which remains built in.
