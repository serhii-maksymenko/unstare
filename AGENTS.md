# Unstare — Project Rules

This is a small, personal desktop app. Keep the architecture clean, modular, and lightweight — avoid enterprise boilerplate, heavy frameworks, and speculative abstractions.

## Core Invariants (Non-Negotiable)

1. **Privacy & Consent**
   - Never open any camera device without explicit user permission.
   - Process camera frames strictly in memory; never write frames, photos, or videos to disk (except when the user explicitly requests a temporary debug capture).
   - Store only aggregate local metrics (blinks/min, break counts) in SQLite; zero cloud or network telemetry.
2. **Low Resource & Zero dGPU Usage**
   - Run MediaPipe strictly on **CPU** (never initialize CUDA/Vulkan/GPU delegates on dedicated GPUs).
   - Cap inference & OpenCV threads (`cv2.setNumThreads(2)`, 1–2 inference threads) and lower worker priority (`os.nice(10)`).
   - Always release `/dev/video*` completely when paused, screen-locked, idle, or exiting.
3. **Ubuntu 24.04 (X11) & Ubuntu 26.04 (GNOME Wayland) Compatibility**
   - Pin the project runtime to Python 3.12 via `uv`.
   - Keep all overlay rendering behind `ui/overlay/base.py` (`OverlayBackend` protocol) so X11 and GNOME Wayland backends stay interchangeable.
   - Use D-Bus (`org.gnome.ScreenSaver`, `org.gnome.Mutter.IdleMonitor`) and StatusNotifierItem/AppIndicator rather than X11-only desktop APIs where possible.

## Architecture Boundaries

- `src/unstare/domain/`: **Pure Python only.** Zero imports from `PySide6`, `cv2`, `mediapipe`, `sqlite3`, or OS/D-Bus libraries. Functions and state machines accept timestamps as parameters (no hidden `time.time()` calls) so tests are fast and deterministic.
- `src/unstare/config/`: Typed dataclass schema + atomic JSON store.
- `src/unstare/vision/`: Camera capture + MediaPipe Face Landmarker worker producing `domain.models.EyeSample`.
- `src/unstare/system/`: Linux desktop adapters (autostart, idle/lock/call detection, audio cue, logging, single-instance lock).
- `src/unstare/storage/`: Local SQLite hourly stats repository.
- `src/unstare/ui/`: Thin PySide6 UI (tray, settings, calibration, overlays). No business logic in widgets.
- `src/unstare/app.py`: Composition root wiring everything together.

## Coding & Documentation Discipline

- Python 3.12 with type annotations on all functions and public dataclasses.
- Keep modules small and single-purpose; prefer simple dataclasses and `Protocol` interfaces over deep inheritance.
- Every change to `domain/`, `config/`, or `storage/` must include or update unit tests in `tests/`.
- Run the quality gate before finishing a task:
  - `uv run ruff check .`
  - `uv run ruff format --check .`
  - `uv run mypy src`
  - `uv run pytest`
- Keep `docs/architecture.md` in sync when modules or data flows change, and append a short entry to `docs/decisions.md` whenever a non-obvious technical trade-off is made.
- **Repository & Git discipline:** Keep the repository cleanly organized, update `.gitignore` for any new local/runtime artifacts, and commit each verified milestone with a clear Conventional Commit message (`feat:`, `fix:`, `refactor:`, `docs:`, `chore:`). See `.agents/skills/repo-hygiene/SKILL.md`.
