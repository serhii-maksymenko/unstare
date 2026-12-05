.PHONY: sync check fmt test run diag install-gnome-ext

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

install-gnome-ext:
	mkdir -p ~/.local/share/gnome-shell/extensions
	ln -sfn "$(PWD)/gnome-extension/blink-more@local" ~/.local/share/gnome-shell/extensions/blink-more@local
	@echo "Linked blink-more@local. On Ubuntu 26.04 Wayland, log out/in then run: gnome-extensions enable blink-more@local"
