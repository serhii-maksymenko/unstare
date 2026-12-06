---
name: repo-hygiene
description: >-
  Use this skill when finishing a milestone, organizing repository files, or
  preparing git commits in unstare so commit history stays clean, atomic,
  and free of stray artifacts.
---

# Repository Hygiene & Milestone Commits

Keep `unstare` clean, well-organized, and easy to navigate as a personal open-source repo.

## 1. Repository Layout Rules

- Keep source code under `src/unstare/`, tests under `tests/`, helper scripts
  under `scripts/`, docs under `docs/`, icons under `assets/icons/`, and the
  Wayland extension under `gnome-extension/unstare@local/`.
- Never leave temporary captures, scratch scripts, logs, SQLite DBs, model
  binaries (`.task`), or `.bash_history` tracked in Git. Update `.gitignore`
  immediately if a new tool or runtime creates local files.
- Remove obsolete files or dead modules rather than leaving commented-out code
  or unused backups in the tree.

## 2. When to Commit a Milestone

Commit whenever a coherent, verified unit of work is complete — e.g.:
- A new domain module + its unit tests
- A self-contained UI dialog, overlay change, or adapter
- A bug fix with a regression test
- Documentation, tooling, or skill updates

Do not bundle unrelated refactors, feature work, and doc/tooling edits into one
giant commit; stage logically related files per commit instead.

## 3. Pre-Commit Checklist

1. Run `make check` (`ruff check`, `ruff format --check`, `mypy src`, `pytest`).
2. Inspect `git status` and `git diff --stat` to verify only intended files are
   staged and no runtime/media/secret files slipped in.
3. Write a concise Conventional Commit message (`feat:`, `fix:`, `refactor:`,
   `docs:`, `test:`, `chore:`) focused on *what* changed and *why*.
4. Confirm `git status` is clean after committing.
