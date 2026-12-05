"""Pure-Python side-angle-aware blink detector and calibration builder."""

from __future__ import annotations

from dataclasses import dataclass
from statistics import median

from blink_more.domain.models import (
    BlinkEvent,
    CalibrationProfile,
    DetectorSnapshot,
    EyeSample,
)


def eye_weights_for_yaw(yaw_deg: float) -> tuple[float, float]:
    """Return (left_weight, right_weight) favoring the camera-facing eye at side angles.

    Empirical calibration on side-angle setups (+36..+42 deg yaw) showed the right eye
    blendshape/EAR stays significantly cleaner than the foreshortened left eye.
    """
    abs_yaw = abs(yaw_deg)
    if abs_yaw <= 12.0:
        return (0.5, 0.5)
    t = min(1.0, (abs_yaw - 12.0) / 23.0)
    dominant = 0.5 + 0.35 * t  # 0.50 -> 0.85
    minor = 1.0 - dominant
    return (minor, dominant) if yaw_deg > 0 else (dominant, minor)


@dataclass(frozen=True)
class BlinkDetectorParams:
    sensitivity: float = 0.5
    min_blink_ms: float = 40.0
    max_blink_ms: float = 700.0
    min_inter_blink_ms: float = 180.0
    baseline_ema_alpha: float = 0.04


class BlinkDetector:
    """Adaptive dual-signal (blendshape + EAR) blink state machine."""

    def __init__(
        self,
        params: BlinkDetectorParams | None = None,
        calibration: CalibrationProfile | None = None,
    ) -> None:
        self._params = params or BlinkDetectorParams()
        self._calibration = calibration or CalibrationProfile()
        self._base_left = self._calibration.baseline_left
        self._base_right = self._calibration.baseline_right
        self._ear_open_left = self._calibration.ear_open_left
        self._ear_open_right = self._calibration.ear_open_right
        self._is_closed = False
        self._close_start_ts: float | None = None
        self._peak_delta_in_pulse = 0.0
        self._peak_raw_in_pulse = 0.0
        self._last_blink_ts = -1e9
        self._last_face_ts: float | None = None

    def update_config(
        self,
        params: BlinkDetectorParams | None = None,
        calibration: CalibrationProfile | None = None,
    ) -> None:
        if params is not None:
            self._params = params
        if calibration is not None:
            self._calibration = calibration
            self._base_left = calibration.baseline_left
            self._base_right = calibration.baseline_right
            self._ear_open_left = calibration.ear_open_left
            self._ear_open_right = calibration.ear_open_right

    def reset_pulse(self) -> None:
        self._is_closed = False
        self._close_start_ts = None
        self._peak_delta_in_pulse = 0.0
        self._peak_raw_in_pulse = 0.0

    def _thresholds(self) -> tuple[float, float]:
        if self._calibration.calibrated:
            base_enter = max(0.14, min(0.35, 0.45 * self._calibration.peak_delta))
        else:
            base_enter = 0.21
        scale = 1.35 - 0.70 * max(0.0, min(1.0, self._params.sensitivity))
        enter = max(0.11, min(0.42, base_enter * scale))
        exit_thresh = enter * 0.55
        return enter, exit_thresh

    def process(self, sample: EyeSample) -> DetectorSnapshot:
        """Process a single EyeSample and emit a BlinkEvent when a full blink completes."""
        if not sample.face_detected or (sample.blink_left is None and sample.blink_right is None):
            if (
                self._is_closed
                and self._last_face_ts is not None
                and (sample.timestamp - self._last_face_ts) > 0.5
            ):
                self.reset_pulse()
            return DetectorSnapshot(
                timestamp=sample.timestamp,
                face_detected=False,
                blink_event=None,
                weighted_delta=0.0,
                weighted_raw=0.0,
                baseline_left=self._base_left,
                baseline_right=self._base_right,
                yaw_deg=sample.yaw_deg,
                is_closed=self._is_closed,
            )

        self._last_face_ts = sample.timestamp
        w_l, w_r = eye_weights_for_yaw(sample.yaw_deg)

        bl_l = sample.blink_left if sample.blink_left is not None else sample.blink_right
        bl_r = sample.blink_right if sample.blink_right is not None else sample.blink_left
        assert bl_l is not None and bl_r is not None

        delta_l = max(0.0, bl_l - self._base_left)
        delta_r = max(0.0, bl_r - self._base_right)
        weighted_delta = w_l * delta_l + w_r * delta_r
        weighted_raw = w_l * bl_l + w_r * bl_r

        # Reinforce with aspect-corrected EAR drop when available.
        ear_drop = 0.0
        if sample.ear_left is not None and sample.ear_right is not None:
            drop_l = max(0.0, 1.0 - sample.ear_left / max(self._ear_open_left, 0.08))
            drop_r = max(0.0, 1.0 - sample.ear_right / max(self._ear_open_right, 0.08))
            ear_drop = w_l * drop_l + w_r * drop_r
            if ear_drop >= 0.40 and weighted_delta >= 0.08:
                weighted_delta = max(weighted_delta, weighted_delta * 0.70 + ear_drop * 0.35)

        enter_thresh, exit_thresh = self._thresholds()
        blink_event: BlinkEvent | None = None

        if not self._is_closed:
            if weighted_delta >= enter_thresh or (
                weighted_raw >= 0.62 and weighted_delta >= enter_thresh * 0.65
            ):
                self._is_closed = True
                self._close_start_ts = sample.timestamp
                self._peak_delta_in_pulse = weighted_delta
                self._peak_raw_in_pulse = weighted_raw
            else:
                # Slowly track lighting / gaze-angle baseline drift on open frames.
                alpha = self._params.baseline_ema_alpha
                if delta_l < enter_thresh:
                    self._base_left = min(0.50, (1.0 - alpha) * self._base_left + alpha * bl_l)
                if delta_r < enter_thresh:
                    self._base_right = min(0.50, (1.0 - alpha) * self._base_right + alpha * bl_r)
                if (
                    sample.ear_left is not None
                    and sample.ear_right is not None
                    and weighted_delta < enter_thresh * 0.8
                ):
                    self._ear_open_left = (
                        1.0 - alpha
                    ) * self._ear_open_left + alpha * sample.ear_left
                    self._ear_open_right = (
                        1.0 - alpha
                    ) * self._ear_open_right + alpha * sample.ear_right
        else:
            self._peak_delta_in_pulse = max(self._peak_delta_in_pulse, weighted_delta)
            self._peak_raw_in_pulse = max(self._peak_raw_in_pulse, weighted_raw)
            if weighted_delta <= exit_thresh:
                close_start = self._close_start_ts
                peak_delta = self._peak_delta_in_pulse
                peak_raw = self._peak_raw_in_pulse
                self.reset_pulse()

                if close_start is not None:
                    duration_ms = (sample.timestamp - close_start) * 1000.0
                    since_last_ms = (sample.timestamp - self._last_blink_ts) * 1000.0
                    if (
                        self._params.min_blink_ms <= duration_ms <= self._params.max_blink_ms
                        and since_last_ms >= self._params.min_inter_blink_ms
                    ):
                        self._last_blink_ts = sample.timestamp
                        confidence = min(1.0, max(0.3, peak_delta / max(enter_thresh * 1.5, 0.1)))
                        blink_event = BlinkEvent(
                            timestamp=sample.timestamp,
                            duration_ms=duration_ms,
                            peak_score=peak_raw,
                            confidence=confidence,
                        )

        return DetectorSnapshot(
            timestamp=sample.timestamp,
            face_detected=True,
            blink_event=blink_event,
            weighted_delta=weighted_delta,
            weighted_raw=weighted_raw,
            baseline_left=self._base_left,
            baseline_right=self._base_right,
            yaw_deg=sample.yaw_deg,
            is_closed=self._is_closed,
        )


class CalibrationSession:
    """Collects open-eye and intentional-blink samples to build a CalibrationProfile."""

    def __init__(self) -> None:
        self._open_samples: list[EyeSample] = []
        self._blink_samples: list[EyeSample] = []

    def add_open_sample(self, sample: EyeSample) -> None:
        if (
            sample.face_detected
            and sample.blink_left is not None
            and sample.blink_right is not None
        ):
            self._open_samples.append(sample)

    def add_blink_sample(self, sample: EyeSample) -> None:
        if (
            sample.face_detected
            and sample.blink_left is not None
            and sample.blink_right is not None
        ):
            self._blink_samples.append(sample)

    @property
    def open_count(self) -> int:
        return len(self._open_samples)

    @property
    def blink_count(self) -> int:
        return len(self._blink_samples)

    def finalize(self) -> CalibrationProfile | None:
        if len(self._open_samples) < 5:
            return None

        base_l = median(s.blink_left for s in self._open_samples if s.blink_left is not None)
        base_r = median(s.blink_right for s in self._open_samples if s.blink_right is not None)

        ear_l_vals = [s.ear_left for s in self._open_samples if s.ear_left is not None]
        ear_r_vals = [s.ear_right for s in self._open_samples if s.ear_right is not None]
        ear_open_l = median(ear_l_vals) if ear_l_vals else 0.28
        ear_open_r = median(ear_r_vals) if ear_r_vals else 0.25

        deltas: list[float] = []
        for s in self._blink_samples:
            if s.blink_left is None or s.blink_right is None:
                continue
            w_l, w_r = eye_weights_for_yaw(s.yaw_deg)
            d = w_l * max(0.0, s.blink_left - base_l) + w_r * max(0.0, s.blink_right - base_r)
            deltas.append(d)

        if deltas:
            deltas.sort()
            p95_idx = min(len(deltas) - 1, int(0.95 * (len(deltas) - 1)))
            peak_delta = max(0.16, min(0.75, deltas[p95_idx]))
        else:
            peak_delta = 0.35

        return CalibrationProfile(
            baseline_left=max(0.0, min(0.65, base_l)),
            baseline_right=max(0.0, min(0.65, base_r)),
            ear_open_left=max(0.08, min(0.75, ear_open_l)),
            ear_open_right=max(0.08, min(0.75, ear_open_r)),
            peak_delta=peak_delta,
            calibrated=True,
        )
