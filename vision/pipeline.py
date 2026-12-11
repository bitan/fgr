"""The recognition pipeline.

    bytes -> decode -> SCRFD detect -> pick the subject -> align 112x112
          -> quality metrics -> ArcFace embedding (512-d, L2 normalised)

Everything downstream (matching in pgvector, the decision policy, the audit
record) consumes this one object. The detector and the embedder are injected,
which is what makes the pipeline testable without 288 MB of weights and
swappable when the team fine-tunes its own recogniser.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

import numpy as np

from . import models
from .align import align_face, landmark_landing_error
from .imageops import DecodedImage, decode_image
from .quality import measure
from .scrfd import Detection


class NoFaceDetected(ValueError):
    """Raised when the frame contains nothing that looks like a face."""


class AmbiguousFrame(ValueError):
    """Raised when several faces are close in size and the subject is unclear."""


class Detector(Protocol):
    def detect(self, bgr: np.ndarray) -> list[Detection]: ...


class Embedder(Protocol):
    def embed(self, aligned_bgr: np.ndarray) -> np.ndarray: ...


@dataclass
class Analysis:
    detection: Detection
    aligned: np.ndarray            # 112x112x3 BGR, the model input
    embedding: np.ndarray          # 512-d float32, L2 normalised
    quality: dict
    landmark_error: float
    alignment_matrix: np.ndarray | None = None   # 2x3, source pixels -> 112 crop
    also_detected: list[Detection] = field(default_factory=list)
    image: DecodedImage | None = None

    def as_event_fields(self) -> dict:
        """The subset that belongs in a verification event (never the image)."""
        return {
            "score_inputs": {
                "det_score": round(self.detection.score, 4),
                "quality": self.quality.get("quality_score"),
                "yaw_deg": round(self.quality.get("yaw_deg", 0.0), 2),
                "pitch_deg": round(self.quality.get("pitch_deg", 0.0), 2),
                "blur_variance": round(self.quality.get("blur_variance", 0.0), 2),
                "brightness": round(self.quality.get("brightness", 0.0), 2),
            }
        }


class FacePipeline:
    def __init__(self, detector: Detector, embedder: Embedder,
                 marker: str = "unknown", ambiguity_ratio: float = 0.75):
        self.detector = detector
        self.embedder = embedder
        self.marker = marker
        self.ambiguity_ratio = ambiguity_ratio

    # ---------------- construction ----------------
    @classmethod
    def from_models(cls, det_size=(640, 640), providers: list[str] | None = None,
                    det_thresh: float = 0.5) -> "FacePipeline":
        """Build the real pipeline from the buffalo_l files on disk.

        Raises ModelMissing with the exact command to run when they are absent,
        which is what the readiness probe reports.
        """
        from .arcface import ArcFaceEmbedder
        from .scrfd import ScrfdDetector

        detector_path = models.require("det_10g.onnx")
        embedder_path = models.require("w600k_r50.onnx")
        detector = ScrfdDetector(detector_path, det_size=det_size, det_thresh=det_thresh,
                                 providers=providers)
        embedder = ArcFaceEmbedder(embedder_path, providers=providers)
        manifest = models.read_manifest()
        marker = manifest.get("w600k_r50.onnx", {}).get("sha256", "unknown")[:12]
        return cls(detector, embedder, marker=marker)

    def warmup(self) -> dict:
        return {
            "detector_ms": self.detector.warmup(),
            "embedder_ms": self.embedder.warmup(),
            "model_marker": self.marker,
        }

    # ---------------- analysis ----------------
    def pick_subject(self, detections: list[Detection]) -> Detection:
        if not detections:
            raise NoFaceDetected("no face in frame")
        largest = detections[0]                     # detector already sorts by area
        if len(detections) > 1:
            second = detections[1]
            if second.area >= largest.area * self.ambiguity_ratio:
                raise AmbiguousFrame(
                    f"two faces of similar size ({largest.area:.0f} vs {second.area:.0f} px^2); "
                    "ask the student to step forward and try again"
                )
        return largest

    def analyse_bytes(self, data: bytes, strict_single: bool = True) -> Analysis:
        decoded = decode_image(data)
        analysis = self.analyse(decoded.bgr, strict_single=strict_single)
        analysis.image = decoded
        return analysis

    def analyse(self, bgr: np.ndarray, strict_single: bool = True) -> Analysis:
        detections = self.detector.detect(bgr)
        if len(detections) > 1 and strict_single:
            subject = self.pick_subject(detections)      # raises if ambiguous
        else:
            subject = self.pick_subject(detections)

        aligned, matrix = align_face(bgr, subject.kps)
        warped = np.array([matrix[:, :2] @ point + matrix[:, 2] for point in subject.kps])
        embedding = np.asarray(self.embedder.embed(aligned), dtype=np.float32)

        quality = measure(bgr, subject)
        quality["landmark_error_px"] = landmark_landing_error(warped)

        others = [d for d in detections if d is not subject]
        return Analysis(detection=subject, aligned=aligned, embedding=embedding,
                        quality=quality, landmark_error=quality["landmark_error_px"],
                        alignment_matrix=matrix, also_detected=others)

    # ---------------- convenience ----------------
    def analyse_path(self, path: str | Path, strict_single: bool = True) -> Analysis:
        return self.analyse_bytes(Path(path).read_bytes(), strict_single=strict_single)


def similarity(a: np.ndarray, b: np.ndarray) -> float:
    """Cosine similarity between two embeddings (both already normalised)."""
    return float(np.dot(np.asarray(a, dtype=np.float64), np.asarray(b, dtype=np.float64)))
