"""Deterministic tests for side-angle blink detector and calibration."""

from __future__ import annotations

from blink_more.domain.blink_detector import (
    BlinkDetector,
    BlinkDetectorParams,
    CalibrationSession,
    eye_weights_for_yaw,
)
from blink_more.domain.models import CalibrationProfile, EyeSample


def test_eye_weights_for_yaw_favors_camera_facing_eye() -> None:
    assert eye_weights_for_yaw(0.0) == (0.5, 0.5)
    assert eye_weights_for_yaw(10.0) == (0.5, 0.5)

    w_l_pos, w_r_pos = eye_weights_for_yaw(40.0)
    assert w_r_pos > 0.8 and w_l_pos < 0.2
    assert abs((w_l_pos + w_r_pos) - 1.0) < 1e-6

    w_l_neg, w_r_neg = eye_weights_for_yaw(-40.0)
    assert w_l_neg > 0.8 and w_r_neg < 0.2


def test_detects_clean_side_angle_blink_at_10fps() -> None:
    detector = BlinkDetector(
        calibration=CalibrationProfile(
            baseline_left=0.30,
            baseline_right=0.22,
            ear_open_left=0.35,
            ear_open_right=0.20,
            peak_delta=0.45,
            calibrated=True,
        )
    )
    blinks = []
    t = 0.0
    for step in range(30):
        t = step * 0.1
        is_blink = step in (10, 11, 22)
        sample = EyeSample(
            timestamp=t,
            face_detected=True,
            yaw_deg=38.0,
            blink_left=0.68 if is_blink else 0.30,
            blink_right=0.72 if is_blink else 0.22,
            ear_left=0.07 if is_blink else 0.35,
            ear_right=0.03 if is_blink else 0.20,
        )
        snap = detector.process(sample)
        if snap.blink_event is not None:
            blinks.append(snap.blink_event)

    assert len(blinks) == 2
    assert 150.0 <= blinks[0].duration_ms <= 250.0
    assert 80.0 <= blinks[1].duration_ms <= 150.0


def test_rejects_prolonged_downward_gaze() -> None:
    detector = BlinkDetector(params=BlinkDetectorParams(max_blink_ms=650.0))
    blinks = []
    # Open for 0.5s, looking down (high blink score) for 1.5s, then open again.
    for i in range(30):
        t = i * 0.1
        looking_down = 5 <= i < 20
        snap = detector.process(
            EyeSample(
                timestamp=t,
                face_detected=True,
                yaw_deg=35.0,
                blink_left=0.72 if looking_down else 0.15,
                blink_right=0.72 if looking_down else 0.10,
                ear_left=0.10 if looking_down else 0.30,
                ear_right=0.08 if looking_down else 0.24,
            )
        )
        if snap.blink_event is not None:
            blinks.append(snap.blink_event)

    assert blinks == []


def test_adapts_baseline_to_low_light_shift() -> None:
    detector = BlinkDetector()
    # Feed 40 open frames with higher dim-light baseline (0.28 right, 0.36 left).
    for i in range(40):
        snap = detector.process(
            EyeSample(
                timestamp=i * 0.1,
                face_detected=True,
                yaw_deg=38.0,
                blink_left=0.36,
                blink_right=0.28,
            )
        )
        assert snap.blink_event is None

    # Now perform a real blink from that elevated baseline.
    detector.process(
        EyeSample(
            timestamp=4.1, face_detected=True, yaw_deg=38.0, blink_left=0.70, blink_right=0.72
        )
    )
    snap = detector.process(
        EyeSample(
            timestamp=4.2, face_detected=True, yaw_deg=38.0, blink_left=0.35, blink_right=0.27
        )
    )
    assert snap.blink_event is not None


def test_calibration_session_builds_profile() -> None:
    session = CalibrationSession()
    for i in range(10):
        session.add_open_sample(
            EyeSample(
                timestamp=i * 0.1,
                face_detected=True,
                yaw_deg=36.0,
                blink_left=0.30,
                blink_right=0.20,
                ear_left=0.34,
                ear_right=0.21,
            )
        )
    for i in range(10):
        peak = i in (3, 7)
        session.add_blink_sample(
            EyeSample(
                timestamp=2.0 + i * 0.1,
                face_detected=True,
                yaw_deg=36.0,
                blink_left=0.68 if peak else 0.30,
                blink_right=0.74 if peak else 0.20,
            )
        )
    profile = session.finalize()
    assert profile is not None
    assert profile.calibrated is True
    assert abs(profile.baseline_right - 0.20) < 0.01
    assert profile.peak_delta > 0.35
