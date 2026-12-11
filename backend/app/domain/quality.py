"""Capture quality: the cheapest accuracy improvement in the system.

Rejecting a bad frame before inference costs nothing and removes most of the
false rejects that students actually feel. Thresholds are deliberately
conservative and are calibrated against the campus dataset in week 4.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class QualityThresholds:
    min_face_pixels: int = 80
    max_blur: float = 120.0          # variance of Laplacian; higher = sharper
    max_yaw_deg: float = 25.0
    max_pitch_deg: float = 20.0
    min_brightness: float = 45.0
    max_brightness: float = 215.0
    max_occlusion: float = 0.35


@dataclass(frozen=True)
class QualityReport:
    accepted: bool
    score: float
    reasons: tuple[str, ...]
    skipped: tuple[str, ...] = ()

    def as_dict(self) -> dict:
        return {"accepted": self.accepted, "score": round(self.score, 4),
                "reasons": list(self.reasons), "skipped": list(self.skipped)}


def assess(
    face_count: int,
    blur_variance: float,
    yaw_deg: float,
    pitch_deg: float,
    brightness: float,
    occlusion: float | None,
    face_pixels: int,
    thresholds: QualityThresholds | None = None,
) -> QualityReport:
    """Score one captured frame. Returns every failed reason, not just the first.

    ``occlusion`` may be None, which means no occlusion model ran. The check is
    then skipped and recorded in ``skipped`` rather than silently passing: a
    measurement that did not happen must not look like a measurement that
    passed.
    """

    t = thresholds or QualityThresholds()
    reasons: list[str] = []
    skipped: list[str] = []

    if face_count != 1:
        reasons.append("face_count")
    if face_pixels < t.min_face_pixels:
        reasons.append("face_too_small")
    if blur_variance < t.max_blur:
        reasons.append("blur")
    if abs(yaw_deg) > t.max_yaw_deg:
        reasons.append("yaw")
    if abs(pitch_deg) > t.max_pitch_deg:
        reasons.append("pitch")
    if brightness < t.min_brightness:
        reasons.append("too_dark")
    elif brightness > t.max_brightness:
        reasons.append("too_bright")
    if occlusion is None:
        skipped.append("occlusion")
    elif occlusion > t.max_occlusion:
        reasons.append("occlusion")

    # Each dimension contributes equally; a frame that fails anything is
    # rejected, but the score is kept so the dashboard can show drift.
    checks = [
        face_count == 1,
        face_pixels >= t.min_face_pixels,
        blur_variance >= t.max_blur,
        abs(yaw_deg) <= t.max_yaw_deg,
        abs(pitch_deg) <= t.max_pitch_deg,
        t.min_brightness <= brightness <= t.max_brightness,
        occlusion is None or occlusion <= t.max_occlusion,
    ]
    score = sum(1 for c in checks if c) / len(checks)

    return QualityReport(accepted=not reasons, score=score, reasons=tuple(reasons),
                         skipped=tuple(skipped))
