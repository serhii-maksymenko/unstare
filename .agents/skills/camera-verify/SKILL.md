---
name: camera-verify
description: >-
  Use this skill when verifying webcam blink detection accuracy (including
  side-angle head pose), measuring CPU/RAM/dGPU resource impact, or manually
  testing the animated eye overlay on Ubuntu X11 or GNOME Wayland.
---

# Camera, Resource & Overlay Verification Runbook

## 1. Explicit Consent First

Never open `/dev/video*` silently. Always ask the user before running any
command that accesses the webcam, and state clearly how long it will run and
that frames remain in memory only.

## 2. Verify Side-Angle Blink Detection & Resource Budget

Run the diagnostic tool (e.g., `uv run python scripts/camera_diagnostic.py --seconds 10`)
while the user looks at their primary monitor and blinks normally 3–4 times.

Check the reported metrics against project targets:

- **Face detection rate:** >= 90% while seated at normal desk posture.
- **Side-angle signal clarity:** Camera-facing eye blendshape/EAR shows clear
  peaks on blinks even at 25°–50° head yaw.
- **CPU usage:** <= 5% total system CPU (~40–60% of 1 thread on a 12-thread CPU)
  at `640x360` captured / `15 FPS` processed.
- **RAM usage:** <= 150 MB RSS for the full app.
- **dGPU usage:** Verify with `nvidia-smi --query-compute-apps=pid,process_name,used_memory --format=csv`
  that `blink-more` uses **0 MiB** on the NVIDIA GPU.
- **Camera release:** Confirm via `fuser /dev/video0` (or camera LED) that the
  device is completely released immediately after stopping or pausing.

## 3. Verify Overlay Behavior

Test the animated eye overlay across the target display session:

- **X11 (Ubuntu 24.04):** Confirm overlay renders cleanly at chosen corner and
  monitor, stays above active windows, never steals keyboard focus while typing,
  and is click-through in passive / blink-to-dismiss modes.
- **GNOME Wayland (Ubuntu 26.04):** Verify D-Bus communication with the
  companion GNOME Shell extension (`blink-more@local`), monitor targeting,
  click-through state, and graceful fallback when the extension is disabled.
