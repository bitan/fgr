"""Frame endpoint tests.

The pipeline is replaced with a stub at the service seam, so these tests are
about the API contract: what a frame turns into, what is returned, what is
refused and what is recorded. The real detector and embedder are covered in
vision/tests/test_real_models.py, which skips when the weights are absent.
"""

import math
import random
from types import SimpleNamespace

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("numpy")

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402
from app.services import vision_service  # noqa: E402
from vision.pipeline import AmbiguousFrame, NoFaceDetected  # noqa: E402

client = TestClient(app)

PERSON = "11111111-1111-4111-8111-111111111111"


def unit(seed: int, dim: int = 512) -> list[float]:
    rng = random.Random(seed)
    raw = [rng.gauss(0, 1) for _ in range(dim)]
    norm = math.sqrt(sum(v * v for v in raw))
    return [v / norm for v in raw]


def headers(person_id=PERSON, roles="student"):
    return {"X-Person-Id": person_id, "X-Roles": roles}


def stub_analysis(embedding):
    return SimpleNamespace(
        embedding=_as_array(embedding),
        quality={
            "face_count": 1, "face_pixels": 240, "blur_variance": 320.0,
            "brightness": 128.0, "yaw_deg": 3.0, "pitch_deg": 2.0,
            "occlusion": None,
        },
        detection=SimpleNamespace(score=0.94),
    )


def _as_array(values):
    import numpy as np
    return np.asarray(values, dtype="float32")


class StubPipeline:
    marker = "stub-model"

    def __init__(self, embedding=None, exc=None):
        self._embedding = embedding
        self._exc = exc
        self.calls = 0

    def analyse_bytes(self, data):
        self.calls += 1
        if self._exc is not None:
            raise self._exc
        return stub_analysis(self._embedding)


# tests/conftest.py empties the store before every test, in both store modes.


def use_pipeline(monkeypatch, pipeline):
    monkeypatch.setattr(vision_service, "get_pipeline", lambda: pipeline)
    return pipeline


def enrol(embedding):
    started = client.post("/v1/enrolments", json={"consent_policy_code": "enrolment-v1"},
                          headers=headers())
    session_id = started.json()["session_id"]
    for i in range(3):
        client.post(f"/v1/enrolments/{session_id}/samples",
                    json={"asset_key": f"e/{i}.jpg", "face_pixels": 240,
                          "blur_variance": 300.0, "brightness": 130.0,
                          "embedding": embedding},
                    headers=headers())
    return client.post(f"/v1/enrolments/{session_id}/submit", headers=headers()).json()


def post_frame(pipeline_embedding=None, challenge=True, **kwargs):
    return client.post(
        "/v1/verify/frame",
        files={"file": ("frame.jpg", b"\xff\xd8\xff\xe0stub", "image/jpeg")},
        data={"challenge_passed": str(challenge).lower(), "device_id": "gate-1", **kwargs},
        headers=headers(),
    )


def test_frame_verification_is_a_review_when_liveness_was_not_measured(monkeypatch):
    embedding = unit(21)
    enrol(embedding)
    use_pipeline(monkeypatch, StubPipeline(embedding))

    response = post_frame()
    body = response.json()

    assert response.status_code == 200, body
    assert body["decision"] == "review"
    assert body["reason"] == "liveness_unavailable"
    assert body["person_id"] is None
    assert body["liveness"] == {"score": None, "source": "pad_not_configured"}
    assert body["quality"]["accepted"] is True
    # No identity evidence was evaluated, so no score is reported - the same
    # rule that keeps a spoof from confirming an enrolment.
    assert body["score"] is None
    assert body["event_id"]


def test_frame_verification_allows_when_liveness_is_measured(monkeypatch):
    embedding = unit(22)
    enrol(embedding)
    use_pipeline(monkeypatch, StubPipeline(embedding))
    monkeypatch.setattr(vision_service, "resolve_liveness", lambda: (0.97, "stub_pad"))

    body = post_frame().json()

    assert body["decision"] == "allow", body
    assert body["person_id"] == PERSON
    assert body["liveness"]["source"] == "stub_pad"
    assert body["quality"]["skipped"] == ["occlusion"]


def test_frame_verification_denies_a_stranger(monkeypatch):
    enrol(unit(23))
    use_pipeline(monkeypatch, StubPipeline(unit(999)))
    monkeypatch.setattr(vision_service, "resolve_liveness", lambda: (0.97, "stub_pad"))

    body = post_frame().json()
    assert body["decision"] == "deny"
    assert body["person_id"] is None


def test_frame_without_a_face_is_refused(monkeypatch):
    use_pipeline(monkeypatch, StubPipeline(exc=NoFaceDetected("none")))
    response = post_frame()
    assert response.status_code == 422
    assert response.json()["detail"]["error"] == "no_face"


def test_ambiguous_frame_is_refused_with_guidance(monkeypatch):
    use_pipeline(monkeypatch, StubPipeline(exc=AmbiguousFrame("two faces")))
    response = post_frame()
    assert response.status_code == 409
    assert response.json()["detail"]["error"] == "ambiguous_frame"


def test_non_image_upload_is_refused(monkeypatch):
    use_pipeline(monkeypatch, StubPipeline(unit(24)))
    response = client.post("/v1/verify/frame",
                           files={"file": ("notes.txt", b"hello", "text/plain")},
                           headers=headers())
    assert response.status_code == 415
    assert response.json()["detail"]["error"] == "not_an_image"


def test_missing_models_report_vision_unavailable(monkeypatch):
    def unavailable():
        raise vision_service.VisionUnavailable("models missing")

    monkeypatch.setattr(vision_service, "get_pipeline", unavailable)
    response = post_frame()
    assert response.status_code == 503
    assert response.json()["detail"]["error"] == "vision_unavailable"


def test_poor_quality_frame_is_reviewed_and_recorded(monkeypatch):
    embedding = unit(25)
    enrol(embedding)
    pipeline = use_pipeline(monkeypatch, StubPipeline(embedding))
    monkeypatch.setattr(vision_service, "resolve_liveness", lambda: (0.97, "stub_pad"))

    original = pipeline.analyse_bytes

    def blurry(data):
        analysis = original(data)
        analysis.quality.update(blur_variance=5.0, brightness=20.0, yaw_deg=40.0)
        return analysis

    pipeline.analyse_bytes = blurry
    body = post_frame().json()

    assert body["decision"] == "review"
    assert body["reason"] == "poor_quality"
    assert body["quality"]["accepted"] is False
    assert {"blur", "too_dark", "yaw"} <= set(body["quality"]["reasons"])

    audit = client.get("/v1/admin/audit",
                       headers=headers(person_id="33333333-3333-4333-8333-333333333333",
                                       roles="auditor")).json()
    decisions = [e for e in audit["entries"] if e["event_type"] == "verification.decision"]
    assert decisions and decisions[0]["entity_id"] == body["event_id"]


def test_frame_samples_can_be_captured_and_submitted(monkeypatch):
    embedding = unit(26)
    use_pipeline(monkeypatch, StubPipeline(embedding))

    started = client.post("/v1/enrolments", json={"consent_policy_code": "enrolment-v1"},
                          headers=headers())
    session_id = started.json()["session_id"]

    for i in range(3):
        response = client.post(
            f"/v1/enrolments/{session_id}/samples/frame",
            files={"file": (f"{i}.jpg", b"\xff\xd8\xff\xe0stub", "image/jpeg")},
            headers=headers(),
        )
        assert response.status_code == 201, response.text
        body = response.json()
        assert body["accepted"] is True, body
        assert body["accepted_total"] == i + 1
        assert "Good capture" in body["guidance"]

    submitted = client.post(f"/v1/enrolments/{session_id}/submit", headers=headers())
    assert submitted.status_code == 200, submitted.text

    verified = client.post("/v1/verify", json={"embedding": embedding, "quality": 0.95,
                                               "liveness": 0.95, "challenge_passed": True},
                           headers=headers()).json()
    assert verified["decision"] == "allow"


def test_vision_info_reports_the_active_policy(monkeypatch):
    use_pipeline(monkeypatch, StubPipeline(unit(27)))
    body = client.get("/v1/vision/info", headers=headers()).json()
    assert body["pipeline"]["enabled"] is True
    assert body["embedding_dim"] == 512
    assert body["liveness_mode"] in {"strict", "dev"}
    assert 0 < body["threshold"] < 1
