"""Pipeline tests with fakes.

The detector and the embedder are the only parts that need weights, so they are
injected. Everything else - subject selection, ambiguity handling, the order of
operations, what ends up in the analysis object - is verified here.
"""

import io

import numpy as np
import pytest
from PIL import Image

from vision.align import ARCFACE_REFERENCE
from vision.pipeline import AmbiguousFrame, FacePipeline, NoFaceDetected, similarity
from vision.scrfd import Detection


class FakeDetector:
    def __init__(self, detections):
        self.detections = detections
        self.calls = 0

    def detect(self, bgr):
        self.calls += 1
        return list(self.detections)


class FakeEmbedder:
    """Deterministic: the embedding is the mean of the crop, repeated and normalised."""

    def __init__(self, seed=0):
        self.rng = np.random.default_rng(seed)

    def embed(self, aligned_bgr):
        base = self.rng.random(512).astype(np.float32)
        base += float(np.asarray(aligned_bgr, dtype=np.float32).mean()) / 1000.0
        return base / np.linalg.norm(base)


def detection(scale=1.5, offset=(30.0, 25.0), bbox=(80.0, 95.0, 150.0, 175.0), score=0.9):
    kps = (ARCFACE_REFERENCE * scale + np.array(offset, dtype=np.float32)).astype(np.float32)
    return Detection(bbox=np.array(bbox, dtype=np.float32), kps=kps, score=score)


def image(h=200, w=200):
    return np.full((h, w, 3), 130, dtype=np.uint8)


def pipeline(detections):
    return FacePipeline(FakeDetector(detections), FakeEmbedder(), marker="fake00000000")


def test_no_face_is_an_error_not_an_empty_result():
    with pytest.raises(NoFaceDetected):
        pipeline([]).analyse(image())


def test_analysis_contains_what_the_decision_needs():
    analysis = pipeline([detection()]).analyse(image())

    assert analysis.embedding.shape == (512,)
    assert np.linalg.norm(analysis.embedding) == pytest.approx(1.0, abs=1e-5)
    assert analysis.aligned.shape == (112, 112, 3)
    assert analysis.quality["face_pixels"] == 70          # min(box side)
    assert analysis.landmark_error < 1.0                  # landmarks map exactly by construction
    assert analysis.also_detected == []


def test_the_largest_face_is_the_subject_at_a_gate():
    small = detection(scale=0.6, offset=(10.0, 10.0), bbox=(10.0, 10.0, 60.0, 60.0))
    large = detection(scale=1.5, offset=(30.0, 25.0), bbox=(80.0, 95.0, 150.0, 175.0))
    subject = pipeline([large, small]).analyse(image())

    assert subject.detection is large
    assert len(subject.also_detected) == 1


def test_two_similar_faces_are_rejected_rather_than_guessed():
    first = detection(bbox=(20.0, 20.0, 120.0, 120.0))
    second = detection(bbox=(90.0, 20.0, 190.0, 120.0), offset=(95.0, 25.0))
    assert second.area == pytest.approx(first.area)

    with pytest.raises(AmbiguousFrame, match="two faces"):
        pipeline([first, second]).analyse(image())


def test_analysis_from_raw_bytes_decodes_and_records_the_image():
    buffer = io.BytesIO()
    Image.new("RGB", (200, 200), (90, 110, 130)).save(buffer, format="PNG")

    analysis = pipeline([detection()]).analyse_bytes(buffer.getvalue())

    assert analysis.image is not None
    assert (analysis.image.width, analysis.image.height) == (200, 200)
    assert analysis.image.format == "PNG"


def test_event_fields_never_include_the_image():
    analysis = pipeline([detection()]).analyse(image())
    fields = analysis.as_event_fields()["score_inputs"]

    assert set(fields) == {"det_score", "quality", "yaw_deg", "pitch_deg",
                           "blur_variance", "brightness"}
    assert "embedding" not in str(fields)


def test_similarity_compares_normalised_embeddings():
    a = np.array([1.0, 0.0, 0.0], dtype=np.float32)
    b = np.array([1.0, 0.0, 0.0], dtype=np.float32)
    c = np.array([0.0, 1.0, 0.0], dtype=np.float32)
    assert similarity(a, b) == pytest.approx(1.0)
    assert similarity(a, c) == pytest.approx(0.0)
