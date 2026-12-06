"""Pluggable RGB camera frame sources: PipeWire (multi-app sharing) with V4L2 fallback."""

from __future__ import annotations

import contextlib
import json
import logging
import select
import shutil
import subprocess
import threading
import time
from typing import Protocol

import cv2
import numpy as np

logger = logging.getLogger(__name__)


class FrameSource(Protocol):
    """Abstract in-memory RGB camera frame source."""

    @property
    def backend_name(self) -> str: ...

    @property
    def width(self) -> int: ...

    @property
    def height(self) -> int: ...

    def read_rgb(self, stop_event: threading.Event | None = None) -> np.ndarray | None: ...

    def close(self) -> None: ...


def parse_pipewire_camera_node(pw_dump_json: str, device_index: int) -> str | None:
    """Resolve a /dev/videoN index to its PipeWire Video/Source node.name."""
    try:
        objects = json.loads(pw_dump_json)
    except json.JSONDecodeError:
        return None
    if not isinstance(objects, list):
        return None

    target_dev = f"/dev/video{device_index}"
    target_obj_path = f"v4l2:{target_dev}"

    fallback_name: str | None = None
    for obj in objects:
        if not isinstance(obj, dict):
            continue
        info = obj.get("info")
        if not isinstance(info, dict):
            continue
        props = info.get("props")
        if not isinstance(props, dict):
            continue
        if props.get("media.class") != "Video/Source":
            continue
        node_name = props.get("node.name")
        if not isinstance(node_name, str) or not node_name:
            continue
        if props.get("api.v4l2.path") == target_dev or props.get("object.path") == target_obj_path:
            return node_name
        if device_index == 0 and fallback_name is None:
            fallback_name = node_name
    return fallback_name


def find_pipewire_camera_node(device_index: int) -> str | None:
    """Query pw-dump for the PipeWire node corresponding to /dev/videoN."""
    if shutil.which("pw-dump") is None:
        return None
    try:
        out = subprocess.check_output(
            ["pw-dump"],
            text=True,
            stderr=subprocess.DEVNULL,
            timeout=1.5,
        )
    except (FileNotFoundError, subprocess.SubprocessError):
        return None
    return parse_pipewire_camera_node(out, device_index)


def is_pipewire_gstreamer_available() -> bool:
    """Return True when gst-launch-1.0 and the pipewiresrc plugin are available."""
    if shutil.which("gst-launch-1.0") is None or shutil.which("gst-inspect-1.0") is None:
        return False
    try:
        res = subprocess.run(
            ["gst-inspect-1.0", "pipewiresrc"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=1.5,
            check=False,
        )
        return res.returncode == 0
    except (FileNotFoundError, subprocess.SubprocessError):
        return False


def build_gstreamer_pipeline(
    node_name: str,
    width: int,
    height: int,
    max_fps: float,
) -> list[str]:
    """Construct a low-overhead GStreamer pipewiresrc -> RGB stdout command."""
    rate_cap = max(5, min(30, round(max_fps)))
    return [
        "gst-launch-1.0",
        "-q",
        "pipewiresrc",
        f"target-object={node_name}",
        "do-timestamp=true",
        "!",
        "videorate",
        f"max-rate={rate_cap}",
        "!",
        "videoscale",
        "method=0",
        "!",
        f"video/x-raw,width={width},height={height}",
        "!",
        "videoconvert",
        "!",
        f"video/x-raw,format=RGB,width={width},height={height}",
        "!",
        "fdsink",
        "fd=1",
    ]


class PipeWireFrameSource:
    """Multi-app shareable webcam source backed by GStreamer pipewiresrc."""

    def __init__(
        self,
        node_name: str,
        width: int,
        height: int,
        max_fps: float,
        startup_timeout: float = 3.0,
    ) -> None:
        self._node_name = node_name
        self._width = width
        self._height = height
        self._frame_bytes = width * height * 3
        self._closed = False
        self._first_frame: np.ndarray | None = None

        cmd = build_gstreamer_pipeline(node_name, width, height, max_fps)
        self._proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            bufsize=0,
        )
        # Verify the pipeline actually delivers a frame before reporting open success.
        first = self._read_frame_blocking(timeout=startup_timeout, stop_event=None)
        if first is None:
            err = ""
            if self._proc.stderr is not None:
                with contextlib.suppress(OSError):
                    err = self._proc.stderr.read(512).decode("utf-8", errors="replace").strip()
            self.close()
            raise RuntimeError(f"PipeWire pipeline failed for {node_name}: {err or 'no frames'}")
        self._first_frame = first

    @property
    def backend_name(self) -> str:
        return "pipewire"

    @property
    def width(self) -> int:
        return self._width

    @property
    def height(self) -> int:
        return self._height

    def read_rgb(self, stop_event: threading.Event | None = None) -> np.ndarray | None:
        if self._closed:
            return None
        if self._first_frame is not None:
            frame = self._first_frame
            self._first_frame = None
            return frame
        return self._read_frame_blocking(timeout=2.0, stop_event=stop_event)

    def _read_frame_blocking(
        self,
        *,
        timeout: float,
        stop_event: threading.Event | None,
    ) -> np.ndarray | None:
        stdout = self._proc.stdout
        if stdout is None or self._closed:
            return None

        fd = stdout.fileno()
        buf = bytearray()
        deadline = time.monotonic() + timeout
        while len(buf) < self._frame_bytes:
            if self._closed or (stop_event is not None and stop_event.is_set()):
                return None
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return None
            try:
                ready, _, _ = select.select([fd], [], [], min(0.15, remaining))
            except (OSError, ValueError):
                return None
            if not ready:
                if self._proc.poll() is not None:
                    return None
                continue
            chunk = stdout.read(self._frame_bytes - len(buf))
            if not chunk:
                return None
            buf.extend(chunk)

        return np.frombuffer(bytes(buf), dtype=np.uint8).reshape((self._height, self._width, 3))

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        proc = self._proc
        with contextlib.suppress(OSError):
            proc.terminate()
        try:
            proc.wait(timeout=1.0)
        except subprocess.TimeoutExpired:
            with contextlib.suppress(OSError):
                proc.kill()
            with contextlib.suppress(subprocess.SubprocessError):
                proc.wait(timeout=1.0)
        if proc.stdout is not None:
            with contextlib.suppress(OSError):
                proc.stdout.close()
        if proc.stderr is not None:
            with contextlib.suppress(OSError):
                proc.stderr.close()


class V4L2FrameSource:
    """Direct V4L2 fallback source using OpenCV (exclusive /dev/video* access)."""

    def __init__(self, device_index: int, width: int, height: int) -> None:
        cap = cv2.VideoCapture(device_index, cv2.CAP_V4L2)
        cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter.fourcc(*"YUYV"))
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, width)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
        cap.set(cv2.CAP_PROP_FPS, 30)
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        if not cap.isOpened():
            cap.release()
            raise RuntimeError(f"/dev/video{device_index} is busy or unavailable")
        self._cap = cap
        self._width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)) or width
        self._height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)) or height

    @property
    def backend_name(self) -> str:
        return "v4l2"

    @property
    def width(self) -> int:
        return self._width

    @property
    def height(self) -> int:
        return self._height

    def read_rgb(self, stop_event: threading.Event | None = None) -> np.ndarray | None:
        if stop_event is not None and stop_event.is_set():
            return None
        ok, frame = self._cap.read()
        if not ok or frame is None:
            return None
        return cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)

    def close(self) -> None:
        self._cap.release()


def open_frame_source(
    device_index: int,
    width: int,
    height: int,
    max_fps: float,
    *,
    prefer_pipewire: bool = True,
) -> FrameSource:
    """Open PipeWire camera source when available, falling back cleanly to direct V4L2."""
    if prefer_pipewire and is_pipewire_gstreamer_available():
        node = find_pipewire_camera_node(device_index)
        if node is not None:
            try:
                source = PipeWireFrameSource(node, width, height, max_fps=max_fps)
                logger.info(
                    "Opened camera /dev/video%d via PipeWire (%s, %dx%d)",
                    device_index,
                    node,
                    source.width,
                    source.height,
                )
                return source
            except RuntimeError as exc:
                logger.info("PipeWire capture unavailable (%s); falling back to V4L2", exc)

    v4l2_source = V4L2FrameSource(device_index, width, height)
    logger.info(
        "Opened camera /dev/video%d via V4L2 (%dx%d)",
        device_index,
        v4l2_source.width,
        v4l2_source.height,
    )
    return v4l2_source
