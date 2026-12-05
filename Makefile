.PHONY: sync check fmt test run diag

sync:
	uv sync

check:
	uv run ruff check .
	uv run ruff format --check .
	uv run mypy src
	uv run pytest

fmt:
	uv run ruff format .

test:
	uv run pytest

run:
	uv run blink-more

diag:
	uv run python scripts/camera_diagnostic.py --seconds 10
