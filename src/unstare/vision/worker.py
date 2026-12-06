"""Low-resource CPU-only webcam & MediaPipe Face Landmarker worker."""

from __future__ import annotations

import contextlib
import logging
import math
import os
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Protocol

# Cap thread fan-out so heavy user workloads are never starved.
os.environ.setdefault("OMP_NUM_THREADS", "2")
os.environ.setdefault("OPENBLAS_NUM_THREADS", "2")
os.environ.setdefault("MKL_NUM_THREADS", "2")
os.environ.setdefault("TF_NUM_INTRAOP_THREADS", "2")
os.environ.setdefault("TF_NUM_INTEROP_THREADS", "1")

import cv2
import mediapipe as mp
import numpy as np
from mediapipe.tasks import python as mp_python
from mediapipe.tasks.python import vision as mp_vision

from unstare.config.schema import CameraConfig
from unstare.domain.models import EyeSample
from unstare.vision.camera import ensure_model_file

cv2.setNumThreads(2)

logger = logging.getLogger(__name__)

LEFT_EYE_IDX = (362, 385, 387, 263, 373, 380)
RIGHT_EYE_IDX = (33, 160, 158, 133, 153, 144)


class _LandmarkLike(Protocol):
    x: float
    y: float


def compute_ear_px(
    landmarks: list[_LandmarkLike],
    indices: tuple[int, ...],
    width: int,
    height: int,
) -> float:
    """Compute aspect-corrected Eye Aspect Ratio in pixel coordinates."""
    pts = np.array(
        [[landmarks[i].x * width, landmarks[i].y * height] for i in indices],
        dtype=np.float64,
    )
    v1 = float(np.linalg.norm(pts[1] - pts[5]))
    v2 = float(np.linalg.norm(pts[2] - pts[4]))
    h = float(np.linalg.norm(pts[0] - pts[3]))
    return (v1 + v2) / (2.0 * h) if h > 1e-6 else 0.0


def extract_yaw_pitch(matrix: np.ndarray) -> tuple[float, float]:
    """Extract head yaw and pitch (degrees) from MediaPipe 4x4 facial transform."""
    rot = matrix[:3, :3]
    yaw = math.degrees(math.atan2(float(rot[0, 2]), float(rot[2, 2])))
    pitch = math.degrees(
        math.atan2(-float(rot[1, 2]), math.hypot(float(rot[1, 0]), float(rot[1, 1])))
    )
    return yaw, pitch


class VisionWorker:
    """Background worker capturing frames in memory and emitting EyeSample objects.

    Strictly CPU-only (0 MiB dGPU), adaptive FPS, and guarantees full /dev/video*
    release immediately upon stop().
    """

    def __init__(
        self,
        config: CameraConfig,
        on_sample: Callable[[EyeSample], None],
        on_camera_error: Callable[[str], None] | None = None,
        model_path: Path | None = None,
    ) -> None:
        self._cfg = config
        self._on_sample = on_sample
        self._on_camera_error = on_camera_error
        self._model_path = model_path
        self._preview_lock = threading.Lock()
        self._preview_cb: Callable[[np.ndarray, EyeSample], None] | None = None
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    @property
    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def update_config(self, config: CameraConfig) -> None:
        restart = self.is_running and (
            config.device_index != self._cfg.device_index
            or config.width != self._cfg.width
            or config.height != self._cfg.height
        )
        self._cfg = config
        if restart:
            self.stop()
            self.start()

    def set_preview_callback(self, cb: Callable[[np.ndarray, EyeSample], None] | None) -> None:
        with self._preview_lock:
            self._preview_cb = cb

    def start(self) -> None:
        if self.is_running:
            return
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._run,
            name="unstare-vision",
            daemon=True,
        )
        self._thread.start()

    def stop(self, timeout: float = 3.0) -> None:
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=timeout)
            self._thread = None

    def _run(self) -> None:
        with contextlib.suppress(OSError):
            os.nice(10)

        try:
            model_file = ensure_model_file(self._model_path)
        except Exception as exc:
            logger.exception("Failed to prepare MediaPipe model")
            if self._on_camera_error:
                self._on_camera_error(f"Model download failed: {exc}")
            return

        options = mp_vision.FaceLandmarkerOptions(
            base_options=mp_python.BaseOptions(
                model_asset_path=str(model_file),
                delegate=mp_python.BaseOptions.Delegate.CPU,
            ),
            running_mode=mp_vision.RunningMode.VIDEO,
            num_faces=1,
            min_face_detection_confidence=0.35,
            min_face_presence_confidence=0.35,
            min_tracking_confidence=0.35,
            output_face_blendshapes=True,
            output_facial_transformation_matrixes=True,
        )

        cap = cv2.VideoCapture(self._cfg.device_index, cv2.CAP_V4L2)
        cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter.fourcc(*"YUYV"))
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, self._cfg.width)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self._cfg.height)
        cap.set(cv2.CAP_PROP_FPS, 30)
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)

        if not cap.isOpened():
            logger.warning("Unable to open /dev/video%d (busy or missing)", self._cfg.device_index)
            cap.release()
            if self._on_camera_error:
                self._on_camera_error(f"/dev/video{self._cfg.device_index} is busy or unavailable")
            return

        actual_w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)) or self._cfg.width
        actual_h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)) or self._cfg.height
        logger.info(
            "Vision worker opened /dev/video%d (%dx%d)", self._cfg.device_index, actual_w, actual_h
        )

        landmarker = mp_vision.FaceLandmarker.create_from_options(options)
        t0 = time.monotonic()
        last_proc = -1.0
        last_face_ts = t0
        last_ts_ms = 0
        consecutive_failures = 0

        try:
            while not self._stop_event.is_set():
                ok, frame = cap.read()
                if not ok or frame is None:
                    consecutive_failures += 1
                    if consecutive_failures >= 20:
                        if self._on_camera_error:
                            self._on_camera_error("Camera stream interrupted")
                        break
                    self._stop_event.wait(0.05)
                    continue
                consecutive_failures = 0

                now = time.monotonic()
                searching = (now - last_face_ts) > 10.0
                target_fps = self._cfg.searching_fps if searching else self._cfg.active_fps
                min_interval = 1.0 / max(target_fps, 0.5)

                # Slight tolerance (0.85x) avoids dropping low-light ~10-14 FPS frames.
                if last_proc >= 0.0 and (now - last_proc) < (min_interval * 0.85):
                    continue
                last_proc = now

                rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
                ts_ms = max(last_ts_ms + 1, int((now - t0) * 1000))
                last_ts_ms = ts_ms

                result = landmarker.detect_for_video(mp_image, ts_ms)
                sample = self._extract_sample(result, now, actual_w, actual_h)
                if sample.face_detected:
                    last_face_ts = now

                self._on_sample(sample)

                with self._preview_lock:
                    preview_cb = self._preview_cb
                if preview_cb is not None:
                    preview_cb(rgb, sample)
        finally:
            landmarker.close()
            cap.release()
            logger.info("Vision worker released /dev/video%d", self._cfg.device_index)

    @staticmethod
    def _extract_sample(
        result: object,
        timestamp: float,
        width: int,
        height: int,
    ) -> EyeSample:
        face_landmarks = getattr(result, "face_landmarks", None)
        if not face_landmarks:
            return EyeSample(timestamp=timestamp, face_detected=False)

        lms = face_landmarks[0]
        ear_l = compute_ear_px(lms, LEFT_EYE_IDX, width, height)
        ear_r = compute_ear_px(lms, RIGHT_EYE_IDX, width, height)

        blendshapes = getattr(result, "face_blendshapes", None)
        bl_map = {b.category_name: b.score for b in blendshapes[0]} if blendshapes else {}
        blink_l = bl_map.get("eyeBlinkLeft")
        blink_r = bl_map.get("eyeBlinkRight")

        yaw = 0.0
        pitch = 0.0
        matrices = getattr(result, "facial_transformation_matrixes", None)
        if matrices:
            yaw, pitch = extract_yaw_pitch(np.asarray(matrices[0], dtype=np.float64))

        return EyeSample(
            timestamp=timestamp,
            face_detected=True,
            yaw_deg=yaw,
            pitch_deg=pitch,
            blink_left=float(blink_l) if blink_l is not None else None,
            blink_right=float(blink_r) if blink_r is not None else None,
            ear_left=ear_l,
            ear_right=ear_r,
        )
