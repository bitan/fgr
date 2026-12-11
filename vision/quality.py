"""Capture quality measured on the real frame.

The gate never gets a studio portrait, so before anything is matched the frame
is measured: how big the face is, how sharp, how bright, and how far the head
is turned. The numbers feed `app.domain.quality.assess`, which decides whether
to reject at capture, retry, or send to review.

Pose note: `yaw_deg` and `pitch_deg` here are *proxies* derived from landmark
geometry, not measured 3D angles. They are monotonic in the real angle, which
is what a quality gate needs, and the raw normalised ratios are returned too so
the constants below can be calibrated against a set with known angles in week 4.
Anything that claims to report a true angle from five 2D points is guessing.
"""

from __future__ import annotations

import cv2
import numpy as np

from .imageops import crop_with_margin
from .scrfd import Detection

# Reference ratios from the ArcFace template used by align.py.
_REFERENCE_EYE_MID_Y = (51.6963 + 51.5014) / 2
_REFERENCE_NOSE_Y = 71.7366
_REFERENCE_IOD = 73.5318 - 38.2946
_REFERENCE_PITCH_RATIO = (_REFERENCE_NOSE_Y - _REFERENCE_EYE_MID_Y) / _REFERENCE_IOD

# Degrees per unit of normalised ratio. Deliberately conservative: these map a
# ratio of ~0.4 to roughly 25-30 degrees, which matches the pose limits in the
# quality gate. Calibrate, do not trust.
_YAW_GAIN = 90.0
_PITCH_GAIN = 100.0


def blur_variance(gray: np.ndarray) -> float:
    """Variance of the Laplacian: sharp frames score high, blurry frames low."""
    if gray.size == 0:
        return 0.0
    return float(cv2.Laplacian(gray, cv2.CV_64F).var())


def pose_proxy(kps: np.ndarray) -> dict:
    """Normalised yaw/pitch asymmetry plus the degrees the gate compares against."""
    left_eye, right_eye, nose, left_mouth, right_mouth = np.asarray(kps, dtype=np.float64)
    inter_ocular = float(np.linalg.norm(right_eye - left_eye))
    if inter_ocular <= 0:
        return {"inter_ocular_px": 0.0, "yaw_ratio": 0.0, "pitch_ratio": 0.0,
                "yaw_deg": 0.0, "pitch_deg": 0.0}

    eye_mid_y = (left_eye[1] + right_eye[1]) / 2
    yaw_ratio = ((nose[0] - left_eye[0]) - (right_eye[0] - nose[0])) / inter_ocular
    pitch_ratio = ((nose[1] - eye_mid_y) / inter_ocular) - _REFERENCE_PITCH_RATIO

    return {
        "inter_ocular_px": inter_ocular,
        "yaw_ratio": float(yaw_ratio),
        "pitch_ratio": float(pitch_ratio),
        "yaw_deg": float(np.clip(yaw_ratio * _YAW_GAIN, -90, 90)),
        "pitch_deg": float(np.clip(pitch_ratio * _PITCH_GAIN, -90, 90)),
        "mouth_tilt_deg": float(np.degrees(np.arctan2(*(right_mouth - left_mouth)[::-1]))),
    }


def measure(bgr: np.ndarray, detection: Detection) -> dict:
    """Quality metrics for one detection, in the units `quality.assess` expects.

    `occlusion` is None on purpose: there is no occlusion model in this build,
    and inventing a number here would quietly weaken the gate. The quality
    assessment skips the check and records that it was skipped.
    """
    face_region = crop_with_margin(bgr, detection.bbox, margin=0.25)
    gray = cv2.cvtColor(face_region, cv2.COLOR_BGR2GRAY)
    pose = pose_proxy(detection.kps)

    return {
        "face_count": 1,
        "face_pixels": int(min(detection.width, detection.height)),
        "bbox_area": int(detection.area),
        "blur_variance": blur_variance(gray),
        "brightness": float(gray.mean()),
        "occlusion": None,
        "det_score": detection.score,
        **pose,
    }
