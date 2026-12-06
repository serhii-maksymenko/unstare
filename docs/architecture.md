# Architecture

`unstare` uses a small, layered architecture: pure-Python domain logic in the center, thin OS/vision/UI adapters around the edges, and a single composition root (`app.py`).

## Layer Diagram

```mermaid
flowchart TD
    App["app.py (Composition Root)"]

    subgraph Adapters["Thin Adapters"]
        Vision["vision/ (Camera + MediaPipe CPU)"]
        System["system/ (D-Bus Lock, Idle, PipeWire, Autostart)"]
        Storage["storage/ (SQLite Hourly Stats)"]
        UI["ui/ (PySide6 Tray, Settings, Overlays)"]
    end

    subgraph Core["Pure Python Core (Zero UI / CV / OS Imports)"]
        Domain["domain/ (blink_detector, reminder_engine, break_timer, policy)"]
        Config["config/ (Typed Schema + Atomic JSON)"]
    end

    App --> Vision
    App --> System
    App --> Storage
    App --> UI

    Vision -->|"EyeSample"| Domain
    System -->|"DesktopState"| Domain
    Config -->|"AppConfig"| Domain
    Domain -->|"BlinkEvent / Break Counts"| Storage
    Domain -->|"OverlayCommand"| UI
```

## Module Ownership

| Package | Responsibility | Allowed Dependencies |
| --- | --- | --- |
| `domain/` | Blink state machine (side-angle weighted blendshapes + EAR), reminder/friction logic, 20-20-20 break timer, auto-pause & fullscreen-safe policy, calibration math. | Python stdlib only. Timestamps injected as arguments. |
| `config/` | Typed dataclass configuration (`schema.py`) and atomic JSON store (`store.py`, `~/.config/unstare/config.json`). | Python stdlib only. |
| `vision/` | Zero-LED sysfs camera enumeration, pluggable `FrameSource` (PipeWire `pipewiresrc` for multi-app sharing with automatic V4L2 fallback), adaptive FPS throttling, CPU-only MediaPipe Face Landmarker worker producing `EyeSample`. | `cv2`, `mediapipe`, `numpy`, `domain.models`. |
| `system/` | XDG autostart file, GNOME D-Bus screen-lock & idle monitoring, fullscreen/active-call detection, optional PipeWire audio cue, rotating log, single-instance lock. | Stdlib, D-Bus/subprocess helpers. |
| `storage/` | Local SQLite DB (`~/.local/share/unstare/stats.db`) storing hourly/daily blink and break aggregates (never images/frames). | `sqlite3`, `domain.models`. |
| `ui/` | Thin PySide6 tray icon, settings tabs, permission & calibration dialogs, and `OverlayBackend` implementations. | `PySide6`, `domain.models`, `config`. |
| `gnome-extension/` | Tiny GNOME Shell extension (`unstare@local`) controlled over D-Bus for native positioned overlays & fullscreen detection on Ubuntu 26.04 Wayland. | GJS / GNOME Shell APIs. |

## Threading & Resource Model

```mermaid
stateDiagram-v2
    [*] --> Released: Startup (Prompt Consent)
    Released: Released (0 FPS, camera closed, LED off)
    ActiveTracking: Active Tracking (640x360, <= 15 FPS, CPU nice +10)
    Searching: Searching (2 FPS low-duty polling)

    Released --> ActiveTracking: Consent granted & policy active
    ActiveTracking --> Searching: No face for > 10s
    Searching --> ActiveTracking: Face detected
    ActiveTracking --> Released: Pause / Snooze / Lock / Idle / Call / Quit
    Searching --> Released: Pause / Snooze / Lock / Idle / Call / Quit
```

1. **UI / Main Thread (Qt Event Loop):** Runs tray icon, settings dialogs, overlay animation (~30 FPS *only while visible*; 0 draws when hidden), and a 1 Hz tick for `policy` + `break_timer`.
2. **Vision Worker Thread (`nice +10`, capped OpenCV/inference threads):**
   - **Active:** Captures `640x360` YUYV, runs MediaPipe Face Landmarker at **15 FPS** (skipping extra frames before RGB conversion, with `0.85x` pacing tolerance for low-light auto-exposure).
   - **No face (>10s):** Drops to **2 FPS** searching mode.
   - **Paused / Locked / Idle / Call Active:** Stops loop and **releases `/dev/video*`** completely so other apps can use the camera and the camera LED turns off.
3. **Zero dGPU policy:** MediaPipe is initialized strictly with the CPU delegate (`BaseOptions.Delegate.CPU`). No CUDA/Vulkan/OpenGL compute contexts are created.

## Overlay Abstraction (Ubuntu 24.04 X11 & Ubuntu 26.04 Wayland)

```mermaid
flowchart LR
    Engines["ReminderEngine / BreakTimer"] -->|"OverlayCommand"| Base["OverlayBackend Protocol"]
    Base -->|"Ubuntu 24.04 (X11)"| X11["X11OverlayBackend (PySide6 QPainter ToolTip)"]
    Base -->|"Ubuntu 26.04 (Wayland)"| DBus["GnomeDbusOverlayBackend"]
    DBus -->|"Session D-Bus"| Ext["unstare@local GNOME Shell Extension (Cairo)"]
    DBus -.->|"Fallback if extension disabled"| X11
```

All reminder logic emits abstract commands (`show`, `confirm_blink`, `hide`) to an `OverlayBackend`:

- **`X11OverlayBackend` (Ubuntu 24.04 X11):** Renders the vector animated eye with `QPainter` in a transparent, frameless, non-focus-stealing (`ToolTip` + `WindowDoesNotAcceptFocus`), optionally click-through (`WindowTransparentForInput`) window positioned on the target monitor and 9-point anchor.
- **`GnomeDbusOverlayBackend` (Ubuntu 26.04 GNOME Wayland):** Sends D-Bus commands to the tiny companion GNOME Shell extension (`unstare@local`), which draws the same vector animated eye via Cairo directly in GNOME's `uiGroup` — preserving exact monitor/corner positioning, click-through, always-on-top, and zero focus stealing without needing `wlr-layer-shell`. Falls back gracefully if the extension is not enabled.

## Side-Angle Blink Detection Strategy

When a laptop camera observes a user looking at an external monitor (25°–50° yaw), the far eye is foreshortened or partially occluded:

1. MediaPipe Face Landmarker outputs `eyeBlinkLeft`, `eyeBlinkRight`, 3D eye landmarks (for aspect-corrected pixel EAR), and the facial transformation matrix (head yaw).
2. `domain/blink_detector.py` computes a yaw-weighted combined blink score favoring the camera-facing eye, subtracts a slowly adapting per-eye open baseline, reinforces with EAR drops, and requires clean pulse duration confirmation (`40–700 ms`, filtering out downward glances).
3. A 5-second calibration routine establishes personal open-eye baseline and blink peak thresholds for the user's lighting, glasses, and camera angle.
