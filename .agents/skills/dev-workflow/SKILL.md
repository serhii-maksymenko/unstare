---
name: dev-workflow
description: >-
  Use this skill when implementing a new feature, refactoring a module, or fixing
  a bug in unstare to keep architecture boundaries, tests, code style, and
  documentation disciplined without over-engineering.
---

# Unstare Development Workflow

Follow this lightweight checklist whenever making code changes in `unstare`.

## 1. Check Boundaries First

Before writing code, verify where the change belongs according to
[architecture.md](../../../docs/architecture.md):

- **State machines, thresholds, timers, policies** -> `src/unstare/domain/`
  (pure Python, injected timestamps, no Qt/OpenCV/MediaPipe/D-Bus imports).
- **Settings schema or persistence** -> `src/unstare/config/`.
- **Webcam or MediaPipe inference** -> `src/unstare/vision/`.
- **Desktop/OS integration** -> `src/unstare/system/`.
- **SQLite aggregates** -> `src/unstare/storage/`.
- **Tray, dialogs, animated eye overlay** -> `src/unstare/ui/` (thin wrappers only).

If a feature crosses layers, define or update the shared typed model in
`src/unstare/domain/models.py` first.

## 2. Implement & Test

1. Write small, typed functions/classes (`disallow_untyped_defs = true`).
2. Add or update deterministic unit tests in `tests/` for any `domain/`,
   `config/`, or `storage/` change.
3. Never commit debug prints, temporary captures, or hardcoded user-specific paths.

## 3. Run the Quality Gate

Run all four checks before reporting work done:

```bash
uv run ruff check .
uv run ruff format --check .
uv run mypy src
uv run pytest
```

If formatting fails, run `uv run ruff format .` and re-check.

## 4. Keep Docs Current (Only What Changed)

- Changed module layout, threading, or data flow? Update
  [docs/architecture.md](../../../docs/architecture.md) (use GitHub-native
  `mermaid` fenced blocks for diagrams and state flows).
- Made a meaningful design or library trade-off? Add a concise dated entry to
  [docs/decisions.md](../../../docs/decisions.md).
- Changed user-facing setup, CLI flags, or key features? Update
  [README.md](../../../README.md).

## 5. Commit the Milestone

Once checks pass and docs are updated, follow the
[repo-hygiene](../repo-hygiene/SKILL.md) skill to verify `git status` and create
a clean Conventional Commit for the milestone.
