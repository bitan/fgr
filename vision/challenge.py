"""Active challenge: the person turns their head between two frames.

Passive PAD catches a printout or a phone screen; it does not catch a replayed
video of the right person. A head turn that the *server* measures from landmarks
adds a cheap second check - one a static photo cannot produce.

This is a challenge, not a liveness score. It never feeds `pad_threshold`; the
policy checks `challenge_passed` separately, so a failed turn cannot be laundered
into a "low liveness" value, and an unmeasured PAD score still sends the attempt
to review.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

# The yaw in quality.py is a landmark proxy, not a true angle. Eight degrees of
# proxy movement is a deliberate, small head turn; calibrate on the pilot set.
MIN_YAW_DELTA_DEG = 8.0
# Two frames of the same person at slightly different poses still score highly.
# This floor only rejects "the second frame is somebody else".
MIN_SAME_FACE_COSINE = 0.30


@dataclass(frozen=True)
class ChallengeResult:
    measured: bool
    passed: bool
    yaw_delta_deg: float
    similarity: float
    detail: str

    def as_dict(self) -> dict:
        return {
            "measured": self.measured,
            "passed": self.passed,
            "yaw_delta_deg": round(self.yaw_delta_deg, 2),
            "similarity": round(self.similarity, 4),
            "detail": self.detail,
        }


def head_turn(first_quality: dict, second_quality: dict,
              first_embedding: np.ndarray, second_embedding: np.ndarray,
              min_yaw_delta: float = MIN_YAW_DELTA_DEG,
              min_similarity: float = MIN_SAME_FACE_COSINE) -> ChallengeResult:
    """Measure the head turn between two frames of the same face.

    Fails closed on either signal: a large movement between two different faces
    is not a head turn, and the same face with no movement is a held-up photo.
    """
    yaw_delta = abs(float(second_quality.get("yaw_deg", 0.0))
                    - float(first_quality.get("yaw_deg", 0.0)))

    a = np.asarray(first_embedding, dtype=np.float64).reshape(-1)
    b = np.asarray(second_embedding, dtype=np.float64).reshape(-1)
    denominator = float(np.linalg.norm(a) * np.linalg.norm(b))
    similarity = float(a @ b / denominator) if denominator else 0.0

    if similarity < min_similarity:
        return ChallengeResult(
            measured=True, passed=False, yaw_delta_deg=yaw_delta, similarity=similarity,
            detail="the two frames are not the same face - hold still, then turn slowly")
    if yaw_delta < min_yaw_delta:
        return ChallengeResult(
            measured=True, passed=False, yaw_delta_deg=yaw_delta, similarity=similarity,
            detail="no head movement measured - turn your head slowly when asked")
    return ChallengeResult(
        measured=True, passed=True, yaw_delta_deg=yaw_delta, similarity=similarity,
        detail="head turn measured")
