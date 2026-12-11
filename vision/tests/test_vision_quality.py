"""Quality tests: the numbers that decide retry versus reject at capture."""

import numpy as np
import pytest

from vision.align import ARCFACE_REFERENCE
from vision.quality import blur_variance, measure, pose_proxy
from vision.scrfd import Detection


def reference_detection(scale=1.8, offset=(130.0, 120.0), score=0.9):
    kps = (ARCFACE_REFERENCE * scale + np.array(offset, dtype=np.float32)).astype(np.float32)
    return Detection(bbox=np.array([190.0, 200.0, 290.0, 300.0], dtype=np.float32),
                     kps=kps, score=score)


def test_the_reference_template_has_no_pose_offset():
    # The ArcFace template is not perfectly symmetric: its nose sits 0.11 px to
    # the right of the eye midpoint, which is 0.006 of the inter-ocular distance.
    # That is the floor for this proxy, so the test allows it while still
    # catching a real misalignment.
    pose = pose_proxy(ARCFACE_REFERENCE)
    assert abs(pose["yaw_ratio"]) < 0.01
    # pitch floor is set by the four-decimal rounding of the template constants
    assert abs(pose["pitch_ratio"]) < 1e-4
    assert abs(pose["yaw_deg"]) < 1.0
    assert pose["inter_ocular_px"] == pytest.approx(35.2372, abs=1e-3)


def test_a_turned_head_produces_a_signed_yaw_proxy():
    landmarks = ARCFACE_REFERENCE.copy()
    landmarks[2, 0] -= 6            # nose moves left: head turned to its right
    pose = pose_proxy(landmarks)
    assert pose["yaw_ratio"] < 0
    assert pose["yaw_deg"] < 0

    landmarks[2, 0] += 12           # and the other way
    assert pose_proxy(landmarks)["yaw_ratio"] > 0


def test_a_raised_chin_changes_the_pitch_proxy():
    landmarks = ARCFACE_REFERENCE.copy()
    landmarks[2, 1] -= 8            # nose higher relative to the eyes
    assert pose_proxy(landmarks)["pitch_deg"] < 0


def test_degenerate_landmarks_do_not_divide_by_zero():
    landmarks = ARCFACE_REFERENCE.copy()
    landmarks[1] = landmarks[0]     # both eyes at the same pixel
    pose = pose_proxy(landmarks)
    assert pose["inter_ocular_px"] == 0
    assert pose["yaw_ratio"] == 0 and pose["pitch_deg"] == 0


def test_blur_variance_separates_sharp_from_flat():
    rng = np.random.default_rng(3)
    noise = rng.integers(0, 255, size=(64, 64), dtype=np.uint8)
    flat = np.full((64, 64), 128, dtype=np.uint8)
    assert blur_variance(noise) > 100
    assert blur_variance(flat) < 1


def test_measure_reports_every_field_the_quality_gate_needs():
    rng = np.random.default_rng(7)
    image = rng.integers(0, 255, size=(400, 400, 3), dtype=np.uint8)
    detection = reference_detection()

    metrics = measure(image, detection)

    assert metrics["face_count"] == 1
    assert metrics["face_pixels"] == 100              # min(box width, box height)
    assert metrics["blur_variance"] > 0
    assert 0 <= metrics["brightness"] <= 255
    assert metrics["det_score"] == detection.score
    assert metrics["occlusion"] is None               # no occlusion model in this build
    assert "yaw_deg" in metrics and "pitch_deg" in metrics
    assert metrics["inter_ocular_px"] > 0
