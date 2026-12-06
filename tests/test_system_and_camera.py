"""Unit tests for system adapters and sysfs camera enumeration (no webcam access)."""

from __future__ import annotations

from pathlib import Path

from unstare.system.autostart import AutostartManager, default_exec_cmd
from unstare.system.desktop_state import (
    parse_idle_ms,
    parse_pactl_call_active,
    parse_screensaver_active,
)
from unstare.system.single_instance import SingleInstanceLock
from unstare.vision.camera import list_cameras
from unstare.vision.sources import build_gstreamer_pipeline, parse_pipewire_camera_node


def test_autostart_enable_disable(tmp_path: Path) -> None:
    mgr = AutostartManager(autostart_dir=tmp_path)
    assert not mgr.is_enabled()

    mgr.set_enabled(True, exec_cmd=["/usr/bin/python3", "-m", "unstare"])
    assert mgr.is_enabled()
    content = mgr.desktop_file.read_text(encoding="utf-8")
    assert "Exec=/usr/bin/python3 -m unstare" in content
    assert "Icon=unstare" in content
    assert "X-GNOME-Autostart-enabled=true" in content

    mgr.set_enabled(False)
    assert not mgr.is_enabled()


def test_default_exec_cmd_prefers_installed_binary(tmp_path: Path) -> None:
    fake_bin = tmp_path / "unstare"
    fake_bin.write_text("#!/bin/sh\n", encoding="utf-8")
    fake_bin.chmod(0o755)
    assert default_exec_cmd(installed_bin=fake_bin) == [str(fake_bin)]

    missing = tmp_path / "does-not-exist"
    assert default_exec_cmd(installed_bin=missing)[1:] == ["-m", "unstare"]


def test_single_instance_lock_blocks_second_holder(tmp_path: Path) -> None:
    lock_path = tmp_path / "app.lock"
    first = SingleInstanceLock(lock_path)
    second = SingleInstanceLock(lock_path)
    assert first.acquire() is True
    assert second.acquire() is False
    first.release()
    assert second.acquire() is True
    second.release()


def test_desktop_state_parsers() -> None:
    assert parse_screensaver_active("(true,)") is True
    assert parse_screensaver_active("(false,)") is False
    assert parse_screensaver_active(None) is False

    assert abs(parse_idle_ms("(uint64 12500,)") - 12.5) < 1e-6
    assert parse_idle_ms(None) == 0.0

    active_mic = """
Source Output #42
\tDriver: PipeWire
\tCorked: no
\tProperties:
\t\tapplication.name = "Google Chrome"
"""
    corked_mic = """
Source Output #43
\tCorked: yes
\tProperties:
\t\tapplication.name = "Zoom"
"""
    assert parse_pactl_call_active(active_mic) is True
    assert parse_pactl_call_active(corked_mic) is False
    assert parse_pactl_call_active("") is False


def test_list_cameras_filters_metadata_nodes(tmp_path: Path) -> None:
    v0 = tmp_path / "video0"
    v0.mkdir()
    (v0 / "index").write_text("0\n", encoding="utf-8")
    (v0 / "name").write_text("HD User Facing: HD User Facing\n", encoding="utf-8")

    v1 = tmp_path / "video1"
    v1.mkdir()
    (v1 / "index").write_text("1\n", encoding="utf-8")
    (v1 / "name").write_text("HD User Facing: HD User Facing\n", encoding="utf-8")

    cams = list_cameras(sysfs_dir=tmp_path)
    assert len(cams) == 1
    assert cams[0].index == 0
    assert cams[0].name == "HD User Facing"
    assert cams[0].path == "/dev/video0"


def test_parse_pipewire_camera_node_and_pipeline() -> None:
    sample_dump = """
    [
      {"id": 10, "info": {"props": {"media.class": "Audio/Source", "node.name": "mic0"}}},
      {
        "id": 51,
        "info": {
          "props": {
            "media.class": "Video/Source",
            "node.name": "v4l2_input.usb-cam0",
            "api.v4l2.path": "/dev/video0",
            "object.path": "v4l2:/dev/video0"
          }
        }
      },
      {
        "id": 52,
        "info": {
          "props": {
            "media.class": "Video/Source",
            "node.name": "v4l2_input.usb-cam2",
            "object.path": "v4l2:/dev/video2"
          }
        }
      }
    ]
    """
    assert parse_pipewire_camera_node(sample_dump, 0) == "v4l2_input.usb-cam0"
    assert parse_pipewire_camera_node(sample_dump, 2) == "v4l2_input.usb-cam2"
    assert parse_pipewire_camera_node(sample_dump, 4) is None
    assert parse_pipewire_camera_node("not json", 0) is None

    cmd = build_gstreamer_pipeline("v4l2_input.usb-cam0", 640, 360, 15.0)
    assert cmd[0] == "gst-launch-1.0"
    assert "target-object=v4l2_input.usb-cam0" in cmd
    assert "max-rate=15" in cmd
    assert "video/x-raw,format=RGB,width=640,height=360" in cmd
