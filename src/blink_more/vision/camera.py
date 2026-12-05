"""Zero-LED V4L2 camera enumeration and MediaPipe model asset resolution."""

from __future__ import annotations

import logging
import os
import re
import urllib.request
from dataclasses import dataclass
from pathlib import Path

logger = logging.getLogger(__name__)

MODEL_URL = (
    "https://storage.googleapis.com/mediapipe-models/"
    "face_landmarker/face_landmarker/float16/latest/face_landmarker.task"
)
MODEL_FILENAME = "face_landmarker.task"
_VIDEO_NUM_RE = re.compile(r"^video(\d+)$")


@dataclass(frozen=True)
class CameraDevice:
    index: int
    name: str
    path: str


def list_cameras(sysfs_dir: Path = Path("/sys/class/video4linux")) -> list[CameraDevice]:
    """Enumerate V4L2 video capture devices via sysfs without opening /dev/video*."""
    if not sysfs_dir.exists():
        return []
    devices: list[CameraDevice] = []
    for entry in sorted(sysfs_dir.iterdir()):
        match = _VIDEO_NUM_RE.match(entry.name)
        if not match:
            continue
        idx = int(match.group(1))
        # Skip V4L2 metadata sub-nodes (index != 0) to avoid duplicate entries.
        index_file = entry / "index"
        if index_file.exists():
            try:
                if index_file.read_text(encoding="utf-8").strip() != "0":
                    continue
            except OSError:
                continue
        name_file = entry / "name"
        try:
            raw_name = name_file.read_text(encoding="utf-8").strip()
        except OSError:
            raw_name = f"Camera {idx}"
        # Deduplicate repeated vendor labels like "HD User Facing: HD User Facing".
        parts = [p.strip() for p in raw_name.split(":") if p.strip()]
        clean_name = parts[0] if len(parts) >= 2 and parts[0] == parts[1] else raw_name
        devices.append(CameraDevice(index=idx, name=clean_name, path=f"/dev/video{idx}"))
    devices.sort(key=lambda d: d.index)
    return devices


def default_model_path() -> Path:
    """Resolve face_landmarker.task from project assets/models or XDG data home."""
    repo_candidate = Path(__file__).resolve().parents[3] / "assets" / "models" / MODEL_FILENAME
    if repo_candidate.exists():
        return repo_candidate
    xdg_data = os.environ.get("XDG_DATA_HOME")
    base = Path(xdg_data) if xdg_data else Path.home() / ".local" / "share"
    return base / "blink-more" / "models" / MODEL_FILENAME


def ensure_model_file(path: Path | None = None) -> Path:
    """Return path to face_landmarker.task, downloading once if missing."""
    target = path or default_model_path()
    if target.exists() and target.stat().st_size > 100_000:
        return target
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target.with_suffix(".tmp")
    logger.info("Downloading MediaPipe Face Landmarker model to %s", target)
    try:
        urllib.request.urlretrieve(MODEL_URL, tmp_path)
        os.replace(tmp_path, target)
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink()
        raise
    return target
