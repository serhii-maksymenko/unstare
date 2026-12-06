# Architecture

`blink-more` uses a small, layered architecture: pure-Python domain logic in the center, thin OS/vision/UI adapters around the edges, and a single composition root (`app.py`).

## Layer Diagram

```text
+-------------------------------------------------------------------+
|                        app.py (Composition Root)                  |
+-------------------------------------------------------------------+
         |                 |                 |               |
         v                 v                 v               v
   +-----------+    +-------------+   +------------+   +-----------+
   |  vision/  |    |   system/   |   |  storage/  |   |    ui/    |
   | Camera +  |    | Idle, Lock, |   |  SQLite    |   | Tray,     |
   | MediaPipe |    | Call, Auto- |   |  Stats DB  |   | Settings, |
   | (Worker)  |    | start, D-Bus|   |            |   | Overlays  |
   +-----+-----+    +------+------+   +-----+------+   +-----+-----+
         |                 |                ^                ^
         | EyeSample       | DesktopState   | BlinkEvent     | OverlayCommand
         v                 v                |                |
   +---------------------------------------------------------------+
   |                    domain/ (Pure Python)                      |
   |  blink_detector | reminder_engine | break_timer | policy      |
   +---------------------------------------------------------------+
                                  ^
                                  | AppConfig
                            +-----+-----+
                            |  config/  |
                            +-----------+
```

## Module Ownership

| Package | Responsibility | Allowed Dependencies |
| --- | --- | --- |
| `domain/` | Blink state machine (side-angle weighted blendshapes + EAR), reminder/friction logic, 20-20-20 break timer, auto-pause policy, calibration math. | Python stdlib only. Timestamps injected as arguments. |
| `config/` | Typed dataclass configuration (`schema.py`) and atomic JSON store (`store.py`, `~/.config/blink-more/config.json`). | Python stdlib only. |
| `vision/` | V4L2 camera enumeration & capture (`640x360` YUYV), adaptive FPS throttling, CPU-only MediaPipe Face Landmarker worker producing `EyeSample`. | `cv2`, `mediapipe`, `numpy`, `domain.models`. |
| `system/` | XDG autostart file, GNOME D-Bus screen-lock & idle monitoring, fullscreen/active-call detection, optional PipeWire audio cue, single-instance lock. | Stdlib, D-Bus/subprocess helpers. |
| `storage/` | Local SQLite DB (`~/.local/share/blink-more/stats.db`) storing hourly/daily blink and break aggregates (never images/frames). | `sqlite3`, `domain.models`. |
| `ui/` | Thin PySide6 tray icon, settings tabs, permission & calibration dialogs, and `OverlayBackend` implementations. | `PySide6`, `domain.models`, `config`. |
| `gnome-extension/` | Tiny GNOME Shell extension (`blink-more@local`) controlled over D-Bus for native positioned overlays on Ubuntu 26.04 Wayland. | GJS / GNOME Shell APIs. |

## Threading & Resource Model

1. **UI / Main Thread (Qt Event Loop):** Runs tray icon, settings dialogs, overlay animation (~30 FPS *only while visible*; 0 draws when hidden), and lightweight timers (~1 Hz tick for `policy` + `break_timer`).
2. **Vision Worker Thread (`nice +10`, 1–2 CPU threads):**
   - **Active:** Captures `640x360` YUYV, runs MediaPipe Face Landmarker at **15 FPS** (skipping every 2nd frame before RGB conversion).
   - **No face (>10s):** Drops to **1–2 FPS** searching mode.
   - **Paused / Locked / Idle / Call Active:** Stops loop and **releases `/dev/video*`** completely so other apps can use the camera and the camera LED turns off.
3. **Zero dGPU policy:** MediaPipe is initialized strictly with the CPU delegate (`BaseOptions.Delegate.CPU`). No CUDA/Vulkan/OpenGL compute contexts are created.

## Overlay Abstraction (Ubuntu 24.04 X11 & Ubuntu 26.04 Wayland)

All reminder logic emits abstract commands (`show`, `update_intensity`, `confirm_blink`, `hide`) to an `OverlayBackend`:

- **`X11OverlayBackend` (Ubuntu 24.04 X11):** Renders the vector animated eye with `QPainter` in a transparent, frameless, non-focus-stealing (`WindowDoesNotAcceptFocus`), optionally click-through (`WindowTransparentForInput`) window positioned on the target monitor and 9-point anchor.
- **`GnomeDbusOverlayBackend` (Ubuntu 26.04 GNOME Wayland):** Sends D-Bus commands to the tiny companion GNOME Shell extension (`blink-more@local`), which draws the same vector animated eye via Cairo directly in GNOME's `uiGroup` — preserving exact monitor/corner positioning, click-through, always-on-top, and zero focus stealing without needing `wlr-layer-shell`. Falls back gracefully if the extension is not enabled.

## Side-Angle Blink Detection Strategy

When a laptop camera observes a user looking at an external monitor (25°–50° yaw), the far eye is foreshortened or partially occluded:

1. MediaPipe Face Landmarker outputs `eyeBlinkLeft`, `eyeBlinkRight`, 3D eye landmarks (for EAR), and the facial transformation matrix (head yaw).
2. `domain/blink_detector.py` computes a yaw-weighted combined blink score favoring the camera-facing eye, while requiring clean temporal rise-and-fall confirmation (filtering out winks, downward glances, and long eye closure).
3. A 5-second calibration routine establishes personal open-eye baseline and blink peak thresholds for the user's lighting, glasses, and camera angle.
