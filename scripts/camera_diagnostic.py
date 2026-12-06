"""Consent-gated in-memory webcam diagnostic for unstare.

Measures side-angle face detection rate, head yaw, left/right blink blendshapes
and EAR, and CPU/RAM/dGPU resource usage without saving any frames to disk.
"""

from __future__ import annotations

import argparse
import contextlib
import math
import os
import resource
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

# Limit thread fan-out before importing numpy / cv2 / mediapipe.
os.environ.setdefault("OMP_NUM_THREADS", "2")
os.environ.setdefault("OPENBLAS_NUM_THREADS", "2")
os.environ.setdefault("MKL_NUM_THREADS", "2")
os.environ.setdefault("TF_NUM_INTRAOP_THREADS", "2")
os.environ.setdefault("TF_NUM_INTEROP_THREADS", "1")

import mediapipe as mp
import numpy as np
from mediapipe.tasks import python as mp_python
from mediapipe.tasks.python import vision as mp_vision

from unstare.vision.sources import open_frame_source

LEFT_EYE_IDX = (362, 385, 387, 263, 373, 380)
RIGHT_EYE_IDX = (33, 160, 158, 133, 153, 144)


@dataclass(frozen=True)
class FrameMetrics:
    t_sec: float
    face_detected: bool
    yaw_deg: float | None = None
    pitch_deg: float | None = None
    blink_left: float | None = None
    blink_right: float | None = None
    ear_left: float | None = None
    ear_right: float | None = None


class LandmarkLike(Protocol):
    x: float
    y: float


def compute_ear(
    landmarks: list[LandmarkLike],
    indices: tuple[int, ...],
    width: int,
    height: int,
) -> float:
    pts = np.array(
        [[landmarks[i].x * width, landmarks[i].y * height] for i in indices],
        dtype=np.float64,
    )
    v1 = float(np.linalg.norm(pts[1] - pts[5]))
    v2 = float(np.linalg.norm(pts[2] - pts[4]))
    h = float(np.linalg.norm(pts[0] - pts[3]))
    return (v1 + v2) / (2.0 * h) if h > 1e-6 else 0.0


def extract_yaw_pitch(matrix: np.ndarray) -> tuple[float, float]:
    rot = matrix[:3, :3]
    yaw = math.degrees(math.atan2(float(rot[0, 2]), float(rot[2, 2])))
    pitch = math.degrees(
        math.atan2(-float(rot[1, 2]), math.hypot(float(rot[1, 0]), float(rot[1, 1])))
    )
    return yaw, pitch


def check_nvidia_vram_for_pid(pid: int) -> str:
    try:
        out = subprocess.check_output(
            [
                "nvidia-smi",
                "--query-compute-apps=pid,used_memory",
                "--format=csv,noheader,nounits",
            ],
            text=True,
            stderr=subprocess.DEVNULL,
            timeout=3,
        )
    except (FileNotFoundError, subprocess.SubprocessError):
        return "nvidia-smi unavailable"

    for line in out.strip().splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) == 2 and parts[0].isdigit() and int(parts[0]) == pid:
            return f"{parts[1]} MiB"
    return "0 MiB"


def pct(values: list[float], q: float) -> float:
    return float(np.percentile(values, q)) if values else float("nan")


def sparkline(values: list[float], width: int = 60) -> str:
    if not values:
        return ""
    blocks = " .:-=+*#%@"
    step = max(1, len(values) / width)
    chars: list[str] = []
    for i in range(min(width, len(values))):
        start = int(i * step)
        end = max(start + 1, int((i + 1) * step))
        v = max(values[start:end])
        idx = min(len(blocks) - 1, max(0, int(v * (len(blocks) - 1))))
        chars.append(blocks[idx])
    return "".join(chars)


def run_diagnostic(
    device: int,
    seconds: float,
    width: int,
    height: int,
    target_fps: float,
    model_path: Path,
) -> None:
    with contextlib.suppress(OSError):
        os.nice(10)

    if not model_path.exists():
        raise FileNotFoundError(f"Model not found at {model_path}")

    options = mp_vision.FaceLandmarkerOptions(
        base_options=mp_python.BaseOptions(
            model_asset_path=str(model_path),
            delegate=mp_python.BaseOptions.Delegate.CPU,
        ),
        running_mode=mp_vision.RunningMode.VIDEO,
        num_faces=1,
        min_face_detection_confidence=0.4,
        min_face_presence_confidence=0.4,
        min_tracking_confidence=0.4,
        output_face_blendshapes=True,
        output_facial_transformation_matrixes=True,
    )

    try:
        source = open_frame_source(
            device_index=device,
            width=width,
            height=height,
            max_fps=target_fps,
        )
    except RuntimeError as exc:
        print(
            f"Could not open /dev/video{device}: {exc}\n"
            "Hint: If another direct-V4L2 app (or older Unstare instance) holds the camera, "
            "pause it from the tray and retry.",
            file=sys.stderr,
        )
        raise SystemExit(1) from exc

    actual_w = source.width
    actual_h = source.height
    print(
        f"Opened /dev/video{device} via {source.backend_name} at {actual_w}x{actual_h} "
        f"(processing <= {target_fps:.1f} FPS, in-memory only)"
    )

    samples: list[FrameMetrics] = []
    min_interval = 1.0 / target_fps
    frames_grabbed = 0
    vram_during = "unknown"

    landmarker = mp_vision.FaceLandmarker.create_from_options(options)
    try:
        # Warm up auto-exposure for 0.5s
        warm_end = time.monotonic() + 0.5
        while time.monotonic() < warm_end:
            source.read_rgb()

        cpu_start = resource.getrusage(resource.RUSAGE_SELF)
        t0 = time.monotonic()
        last_proc = -1.0
        vram_checked = False

        while True:
            now = time.monotonic()
            elapsed = now - t0
            if elapsed >= seconds:
                break

            rgb = source.read_rgb()
            if rgb is None:
                time.sleep(0.01)
                continue
            frames_grabbed += 1

            if last_proc >= 0 and (now - last_proc) < (min_interval * 0.85):
                continue
            last_proc = now

            mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
            ts_ms = max(1, int(elapsed * 1000))
            result = landmarker.detect_for_video(mp_image, ts_ms)

            if not vram_checked and elapsed >= seconds * 0.5:
                vram_during = check_nvidia_vram_for_pid(os.getpid())
                vram_checked = True

            if result.face_landmarks:
                lms = result.face_landmarks[0]
                ear_l = compute_ear(lms, LEFT_EYE_IDX, actual_w, actual_h)
                ear_r = compute_ear(lms, RIGHT_EYE_IDX, actual_w, actual_h)

                bl_map = (
                    {b.category_name: b.score for b in result.face_blendshapes[0]}
                    if result.face_blendshapes
                    else {}
                )
                blink_l = bl_map.get("eyeBlinkLeft")
                blink_r = bl_map.get("eyeBlinkRight")

                yaw = pitch = None
                if result.facial_transformation_matrixes:
                    yaw, pitch = extract_yaw_pitch(
                        np.asarray(result.facial_transformation_matrixes[0], dtype=np.float64)
                    )

                samples.append(
                    FrameMetrics(
                        t_sec=elapsed,
                        face_detected=True,
                        yaw_deg=yaw,
                        pitch_deg=pitch,
                        blink_left=blink_l,
                        blink_right=blink_r,
                        ear_left=ear_l,
                        ear_right=ear_r,
                    )
                )
            else:
                samples.append(FrameMetrics(t_sec=elapsed, face_detected=False))

        wall_elapsed = time.monotonic() - t0
        cpu_end = resource.getrusage(resource.RUSAGE_SELF)
    finally:
        landmarker.close()
        source.close()

    cpu_used = (cpu_end.ru_utime - cpu_start.ru_utime) + (cpu_end.ru_stime - cpu_start.ru_stime)
    cpu_cores = os.cpu_count() or 1
    cpu_pct_1core = 100.0 * cpu_used / max(wall_elapsed, 1e-6)
    cpu_pct_total = cpu_pct_1core / cpu_cores
    peak_rss_mb = cpu_end.ru_maxrss / 1024.0

    detected = [s for s in samples if s.face_detected]
    det_rate = 100.0 * len(detected) / max(len(samples), 1)
    yaws = [s.yaw_deg for s in detected if s.yaw_deg is not None]
    pitches = [s.pitch_deg for s in detected if s.pitch_deg is not None]
    bl_l = [s.blink_left for s in detected if s.blink_left is not None]
    bl_r = [s.blink_right for s in detected if s.blink_right is not None]
    ear_l_vals = [s.ear_left for s in detected if s.ear_left is not None]
    ear_r_vals = [s.ear_right for s in detected if s.ear_right is not None]

    print("\n=== Diagnostic Summary ===")
    print(f"Duration:          {wall_elapsed:.2f}s")
    print(f"Frames grabbed:    {frames_grabbed} ({frames_grabbed / wall_elapsed:.1f} FPS)")
    print(f"Frames processed:  {len(samples)} ({len(samples) / wall_elapsed:.1f} FPS)")
    print(f"Face detected:     {len(detected)}/{len(samples)} ({det_rate:.1f}%)")
    if yaws:
        print(
            f"Head yaw (deg):    median={pct(yaws, 50):+.1f}  "
            f"min={min(yaws):+.1f}  max={max(yaws):+.1f}"
        )
    if pitches:
        print(f"Head pitch (deg):  median={pct(pitches, 50):+.1f}")
    if bl_l and bl_r:
        print(
            f"eyeBlinkLeft:      p25={pct(bl_l, 25):.3f}  p50={pct(bl_l, 50):.3f}  "
            f"p90={pct(bl_l, 90):.3f}  max={max(bl_l):.3f}"
        )
        print(
            f"eyeBlinkRight:     p25={pct(bl_r, 25):.3f}  p50={pct(bl_r, 50):.3f}  "
            f"p90={pct(bl_r, 90):.3f}  max={max(bl_r):.3f}"
        )
        print(f"Left  trace:       [{sparkline(bl_l)}]")
        print(f"Right trace:       [{sparkline(bl_r)}]")
        # Count simple pulses > 0.40 on max(left, right)
        combined = [max(l_val, r_val) for l_val, r_val in zip(bl_l, bl_r, strict=True)]
        pulses = 0
        in_blink = False
        for v in combined:
            if not in_blink and v >= 0.40:
                in_blink = True
                pulses += 1
            elif in_blink and v < 0.25:
                in_blink = False
        print(f"Rough blink count: {pulses} (threshold max(L,R) >= 0.40)")
    if ear_l_vals and ear_r_vals:
        print(
            f"EAR Left:          min={min(ear_l_vals):.3f}  p50={pct(ear_l_vals, 50):.3f}  "
            f"p90={pct(ear_l_vals, 90):.3f}"
        )
        print(
            f"EAR Right:         min={min(ear_r_vals):.3f}  p50={pct(ear_r_vals, 50):.3f}  "
            f"p90={pct(ear_r_vals, 90):.3f}"
        )

    print("\n=== Resource Usage ===")
    print(f"CPU (1-core eq):   {cpu_pct_1core:.1f}%")
    print(f"CPU (total {cpu_cores}t):   {cpu_pct_total:.2f}%")
    print(f"Peak RSS RAM:      {peak_rss_mb:.1f} MiB")
    print(f"NVIDIA dGPU VRAM:  {vram_during}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Run in-memory blink detection diagnostic.")
    parser.add_argument("--device", type=int, default=0, help="Video device index (/dev/videoN)")
    parser.add_argument("--seconds", type=float, default=10.0, help="Capture duration in seconds")
    parser.add_argument("--width", type=int, default=640)
    parser.add_argument("--height", type=int, default=360)
    parser.add_argument("--target-fps", type=float, default=15.0)
    parser.add_argument(
        "--model",
        type=Path,
        default=Path("assets/models/face_landmarker.task"),
    )
    args = parser.parse_args()
    run_diagnostic(
        device=args.device,
        seconds=args.seconds,
        width=args.width,
        height=args.height,
        target_fps=args.target_fps,
        model_path=args.model,
    )


if __name__ == "__main__":
    main()
