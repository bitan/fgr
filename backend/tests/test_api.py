"""API tests: the interface the gate client and the PWA will actually call.

Skipped automatically if FastAPI is not installed, so the domain tests still
run on a bare Python.
"""

import math
import random

import pytest

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402

client = TestClient(app)


def unit(seed: int, dim: int = 512) -> list[float]:
    rng = random.Random(seed)
    raw = [rng.gauss(0, 1) for _ in range(dim)]
    norm = math.sqrt(sum(v * v for v in raw))
    return [v / norm for v in raw]


# The store is reset before every test by tests/conftest.py, which works for
# both the in-memory and the PostgreSQL repository.


def headers(person_id="11111111-1111-4111-8111-111111111111", roles="student"):
    return {"X-Person-Id": person_id, "X-Roles": roles}


def enrol_person(embedding):
    started = client.post("/v1/enrolments",
                          json={"consent_policy_code": "enrolment-v1"},
                          headers=headers())
    assert started.status_code == 201, started.text
    session_id = started.json()["session_id"]

    for i in range(3):
        response = client.post(
            f"/v1/enrolments/{session_id}/samples",
            json={"asset_key": f"enrolment/{session_id}/{i}.jpg", "face_count": 1,
                  "face_pixels": 240, "blur_variance": 300.0, "yaw_deg": 3.0,
                  "pitch_deg": 2.0, "brightness": 130.0, "occlusion": 0.02,
                  "embedding": embedding},
            headers=headers(),
        )
        assert response.status_code == 200, response.text
        assert response.json()["accepted"] is True

    submitted = client.post(f"/v1/enrolments/{session_id}/submit", headers=headers())
    assert submitted.status_code == 200, submitted.text
    return submitted.json()


def test_health_and_readiness():
    assert client.get("/healthz").json()["status"] == "ok"
    ready = client.get("/readyz").json()
    assert ready["status"] == "ready", ready
    assert ready["store"] in {"memory", "postgres"}
    assert 0 < ready["policy"]["threshold"] < 1
    assert "vision" in ready


def test_security_headers_are_present():
    response = client.get("/healthz")
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert "frame-ancestors 'none'" in response.headers["Content-Security-Policy"]


def test_unknown_person_cannot_verify_without_authentication():
    response = client.post("/v1/verify", json={"embedding": unit(1)})
    assert response.status_code == 401


def test_a_verification_without_a_liveness_score_is_reviewed():
    """Omitting liveness must not read as "measured as live"."""
    embedding = unit(10)
    enrol_person(embedding)
    response = client.post("/v1/verify", json={"embedding": embedding, "quality": 0.95,
                                               "challenge_passed": True},
                           headers=headers())
    body = response.json()
    assert body["decision"] == "review"
    assert body["reason"] == "liveness_unavailable"
    assert body["liveness_score"] is None


def test_enrol_then_verify_allows_the_same_face():
    embedding = unit(11)
    enrolled = enrol_person(embedding)
    assert enrolled["duplicate_check"]["duplicate"] is False

    response = client.post("/v1/verify", json={"embedding": embedding, "quality": 0.95,
                                               "liveness": 0.95, "challenge_passed": True},
                           headers=headers())
    body = response.json()
    assert body["decision"] == "allow", body
    assert body["person_id"] == "11111111-1111-4111-8111-111111111111"
    assert body["score"] > 0.9


def test_a_spoof_is_denied_and_does_not_leak_a_match():
    embedding = unit(12)
    enrol_person(embedding)
    response = client.post("/v1/verify", json={"embedding": embedding, "quality": 0.95,
                                               "liveness": 0.10, "challenge_passed": True},
                           headers=headers())
    body = response.json()
    assert body["decision"] == "deny"
    assert body["reason"] == "liveness_failed"
    assert body["person_id"] is None
    assert body["score"] is None


def test_a_stranger_is_denied():
    enrol_person(unit(13))
    response = client.post("/v1/verify", json={"embedding": unit(999), "quality": 0.95,
                                               "liveness": 0.95, "challenge_passed": True},
                           headers=headers())
    assert response.json()["decision"] == "deny"


def test_a_poor_frame_is_reviewed_not_denied():
    embedding = unit(14)
    enrol_person(embedding)
    response = client.post("/v1/verify", json={"embedding": embedding, "quality": 0.10,
                                               "liveness": 0.95, "challenge_passed": True},
                           headers=headers())
    assert response.json()["decision"] == "review"


def test_a_blurry_sample_is_rejected_at_capture():
    started = client.post("/v1/enrolments", json={"consent_policy_code": "enrolment-v1"},
                          headers=headers())
    session_id = started.json()["session_id"]
    response = client.post(f"/v1/enrolments/{session_id}/samples",
                           json={"asset_key": "bad.jpg", "blur_variance": 10.0,
                                 "embedding": unit(15)},
                           headers=headers())
    body = response.json()
    assert body["accepted"] is False
    assert "blur" in body["reasons"]


def test_submit_needs_three_samples():
    started = client.post("/v1/enrolments", json={"consent_policy_code": "enrolment-v1"},
                          headers=headers())
    session_id = started.json()["session_id"]
    response = client.post(f"/v1/enrolments/{session_id}/submit", headers=headers())
    assert response.status_code == 409


def test_withdrawal_removes_the_person_from_matching():
    embedding = unit(16)
    enrol_person(embedding)
    assert client.delete("/v1/me/biometrics", headers=headers()).json()["templates_revoked"] == 1

    response = client.post("/v1/verify", json={"embedding": embedding, "quality": 0.95,
                                               "liveness": 0.95, "challenge_passed": True},
                           headers=headers())
    assert response.json()["decision"] == "deny"


def test_gatekeeper_override_is_recorded_with_a_reason():
    embedding = unit(17)
    enrol_person(embedding)
    verify = client.post("/v1/verify", json={"embedding": embedding, "quality": 0.95,
                                             "liveness": 0.95, "challenge_passed": True},
                         headers=headers()).json()

    denied = client.post("/v1/admin/overrides",
                         json={"event_id": verify["event_id"], "reason_code": "forgot_id"},
                         headers=headers(roles="student"))
    assert denied.status_code == 403  # a student may not override

    allowed = client.post("/v1/admin/overrides",
                          json={"event_id": verify["event_id"], "reason_code": "forgot_id"},
                          headers=headers(person_id="22222222-2222-4222-8222-222222222222",
                                          roles="gatekeeper"))
    assert allowed.status_code == 201

    audit = client.get("/v1/admin/audit",
                       headers=headers(person_id="33333333-3333-4333-8333-333333333333",
                                       roles="auditor")).json()
    assert audit["chain_intact"] is True
    assert any(e["event_type"] == "override.created" for e in audit["entries"])


def test_override_reason_that_needs_a_note_is_enforced():
    started = client.post("/v1/enrolments", json={"consent_policy_code": "enrolment-v1"},
                          headers=headers())
    session_id = started.json()["session_id"]
    for i in range(3):
        client.post(f"/v1/enrolments/{session_id}/samples",
                    json={"asset_key": f"x{i}.jpg", "embedding": unit(18)}, headers=headers())
    client.post(f"/v1/enrolments/{session_id}/submit", headers=headers())
    verify = client.post("/v1/verify", json={"embedding": unit(18), "quality": 0.95,
                                             "liveness": 0.95, "challenge_passed": True},
                         headers=headers()).json()

    response = client.post("/v1/admin/overrides",
                           json={"event_id": verify["event_id"],
                                 "reason_code": "appeal_granted"},
                           headers=headers(person_id="22222222-2222-4222-8222-222222222222",
                                           roles="gatekeeper"))
    assert response.status_code == 400
