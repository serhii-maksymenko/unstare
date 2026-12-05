.PHONY: sync check fmt test run diag install update uninstall install-gnome-ext _install-desktop-assets

DESKTOP_DIR := $(HOME)/.local/share/applications
ICON_DIR := $(HOME)/.local/share/icons/hicolor/scalable/apps
MODEL_DIR := $(HOME)/.local/share/blink-more/models
BIN_PATH := $(HOME)/.local/bin/blink-more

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

_install-desktop-assets:
	mkdir -p "$(DESKTOP_DIR)" "$(ICON_DIR)" "$(MODEL_DIR)"
	install -m 644 assets/icons/blink-more.svg "$(ICON_DIR)/blink-more.svg"
	printf '%s\n' \
		'[Desktop Entry]' \
		'Type=Application' \
		'Name=Blink More' \
		'Comment=Low-resource local blink and eye-care assistant' \
		'Exec=$(BIN_PATH)' \
		'Icon=blink-more' \
		'Terminal=false' \
		'Categories=Utility;' \
		'StartupWMClass=blink-more' \
		> "$(DESKTOP_DIR)/blink-more.desktop"
	@if [ -f assets/models/face_landmarker.task ] && [ ! -f "$(MODEL_DIR)/face_landmarker.task" ]; then \
		cp assets/models/face_landmarker.task "$(MODEL_DIR)/face_landmarker.task"; \
	fi
	@command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database "$(DESKTOP_DIR)" || true
	@command -v gtk-update-icon-cache >/dev/null 2>&1 && gtk-update-icon-cache -q -t "$(HOME)/.local/share/icons/hicolor" || true

install:
	uv tool install --python 3.12 --force .
	$(MAKE) _install-desktop-assets
	@echo "Installed Blink More -> $(BIN_PATH) and Ubuntu App Launcher."

update:
	uv tool install --python 3.12 --force --reinstall .
	$(MAKE) _install-desktop-assets
	@echo "Updated Blink More. Quit and relaunch from the tray/App Launcher to use the new build."

uninstall:
	uv tool uninstall blink-more || true
	rm -f "$(DESKTOP_DIR)/blink-more.desktop" \
		"$(ICON_DIR)/blink-more.svg" \
		"$(HOME)/.config/autostart/blink-more.desktop"
	@command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database "$(DESKTOP_DIR)" || true
	@echo "Uninstalled Blink More (user settings & stats kept in ~/.config/blink-more and ~/.local/share/blink-more)."

install-gnome-ext:
	mkdir -p ~/.local/share/gnome-shell/extensions
	ln -sfn "$(PWD)/gnome-extension/blink-more@local" ~/.local/share/gnome-shell/extensions/blink-more@local
	@echo "Linked blink-more@local. On Ubuntu 26.04 Wayland, log out/in then run: gnome-extensions enable blink-more@local"
