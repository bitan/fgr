"""Gatekeeper phone endpoints.

The camera is stubbed at the pipeline seam. These tests are about the contract:
who may scan, what a scan returns to the person holding the phone, what is
recorded, and what it takes to allow someone the model did not clear.
"""

import math
import random
from types import SimpleNamespace

import numpy as np
import pytest

pytest.importorskip("fastapi")
pytest.importorskip("numpy")

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402
from app.services import vision_service  # noqa: E402

client = TestClient(app)

GATEKEEPER = "22222222-2222-4222-8222-222222222222"
AUDITOR = "33333333-3333-4333-8333-333333333333"


def unit(seed: int, dim: int = 512) -> list[float]:
    rng = random.Random(seed)
    raw = [rng.gauss(0, 1) for _ in range(dim)]
    norm = math.sqrt(sum(v * v for v in raw))
    return [v / norm for v in raw]


def headers(person_id=GATEKEEPER, roles="gatekeeper"):
    return {"X-Person-Id": person_id, "X-Roles": roles}


class ScanPipeline:
    """One embedding; yaw depends on which capture the frame belongs to."""

    marker = "stub-model"

    def __init__(self, embedding, turned_yaw=20.0, neutral_yaw=3.0):
        self.embedding = np.asarray(embedding, dtype=np.float32)
        self.turned_yaw = float(turned_yaw)
        self.neutral_yaw = float(neutral_yaw)

    def analyse_bytes(self, data):
        turned = b"turn" in data
        return SimpleNamespace(
            embedding=self.embedding,
            quality={
                "face_count": 1, "face_pixels": 260, "blur_variance": 320.0,
                "brightness": 128.0,
                "yaw_deg": self.turned_yaw if turned else self.neutral_yaw,
                "pitch_deg": 2.0, "occlusion": None,
            },
            detection=SimpleNamespace(score=0.95, bbox=(40, 30, 140, 150)),
            image=SimpleNamespace(bgr=np.zeros((180, 180, 3), dtype=np.uint8)),
        )


def use_pipeline(monkeypatch, pipeline):
    monkeypatch.setattr(vision_service, "get_pipeline", lambda: pipeline)


def enrol(monkeypatch, embedding, student_no="S-9001", name="Amina Yusuf"):
    """Create the person, enrol three samples, and point the gate at the stub."""
    person = client.post("/v1/admin/people",
                         json={"full_name": name, "student_no": student_no},
                         headers=headers(roles="registrar")).json()
    student = headers(person["person_id"], "student")

    started = client.post("/v1/enrolments",
                          json={"consent_policy_code": "enrolment-v1"}, headers=student)
    session_id = started.json()["session_id"]
    for index in range(3):
        client.post(f"/v1/enrolments/{session_id}/samples",
                    json={"asset_key": f"e/{index}.jpg", "face_pixels": 260,
                          "blur_variance": 320.0, "brightness": 128.0,
                          "yaw_deg": 2.0, "pitch_deg": 1.0,
                          "embedding": embedding},
                    headers=student)
    submitted = client.post(f"/v1/enrolments/{session_id}/submit", headers=student)
    assert submitted.status_code == 200, submitted.text

    use_pipeline(monkeypatch, ScanPipeline(embedding))
    return person


def scan(app_headers=None, challenge=True):
    files = {"file": ("frame.jpg", b"neutral-frame", "image/jpeg")}
    if challenge:
        files["challenge_file"] = ("turn.jpg", b"turn-frame", "image/jpeg")
    return client.post("/v1/gate/scan", files=files,
                       data={"device_id": "gate-1"},
                       headers=app_headers or headers())


def measured_liveness(monkeypatch, score=0.97):
    monkeypatch.setattr(vision_service, "measure_liveness",
                        lambda analysis: (score, "stub_pad"))


# ------------------------------------------------------------------ access

def test_scanning_is_gatekeeper_only(monkeypatch):
    enrol(monkeypatch, unit(41))
    response = scan(headers(roles="student"))
    assert response.status_code == 403


def test_gate_info_reports_pad_and_challenge_state():
    body = client.get("/v1/gate/info", headers=headers()).json()
    assert body["challenge"]["required"] is True
    assert "pad" in body["liveness"]
    assert "liveness_false_reject" in body["reasons"]


# ------------------------------------------------------------------- scan

def test_a_scan_without_the_head_turn_never_reaches_a_decision(monkeypatch):
    enrol(monkeypatch, unit(42))
    response = scan(challenge=False)
    assert response.status_code == 422
    assert response.json()["detail"]["error"] == "challenge_required"


def test_no_head_movement_is_a_deny(monkeypatch):
    embedding = unit(43)
    enrol(monkeypatch, embedding)
    measured_liveness(monkeypatch)
    use_pipeline(monkeypatch, ScanPipeline(embedding, turned_yaw=4.0))

    body = scan().json()
    assert body["decision"] == "deny"
    assert body["reason"] == "challenge_failed"
    assert body["person"] is None
    assert "head movement" in body["guidance"]


def test_a_live_matching_scan_returns_the_person_and_allows(monkeypatch):
    embedding = unit(44)
    person = enrol(monkeypatch, embedding)
    measured_liveness(monkeypatch)

    body = scan().json()

    assert body["decision"] == "allow", body
    assert body["person"]["person_id"] == person["person_id"]
    assert body["person"]["full_name"] == "Amina Yusuf"
    assert body["person"]["reference"] == "S-9001"
    assert body["person"]["reference_type"] == "student_no"
    assert body["challenge"]["passed"] is True
    assert body["liveness"]["source"] == "stub_pad"
    assert body["event_id"]


def test_without_a_pad_score_the_scan_is_reviewed_but_names_the_candidate(monkeypatch):
    embedding = unit(45)
    enrol(monkeypatch, embedding)

    body = scan().json()

    assert body["decision"] == "review"
    assert body["reason"] == "liveness_unavailable"
    assert body["liveness"]["score"] is None
    assert body["person"]["full_name"] == "Amina Yusuf"


def test_a_stranger_is_denied_and_not_named(monkeypatch):
    enrol(monkeypatch, unit(46))
    use_pipeline(monkeypatch, ScanPipeline(unit(999)))
    measured_liveness(monkeypatch)

    body = scan().json()
    assert body["decision"] == "deny"
    assert body["reason"] == "below_threshold" or body["reason"] == "no_match"
    assert body["person"] is None


# --------------------------------------------------------------- decision

def test_allowing_a_reviewed_scan_records_an_override_with_a_reason(monkeypatch):
    enrol(monkeypatch, unit(47))
    scan_body = scan().json()
    assert scan_body["decision"] == "review"

    response = client.post(
        f"/v1/gate/scans/{scan_body['event_id']}/decision",
        json={"action": "allow", "reason_code": "liveness_false_reject",
              "note": "checked the photo ID, she is enrolled"},
        headers=headers())
    body = response.json()

    assert response.status_code == 200, body
    assert body["override"] is True
    assert body["action"] == "allow"

    audit = client.get("/v1/admin/audit",
                       headers=headers(AUDITOR, "auditor")).json()
    types = [entry["event_type"] for entry in audit["entries"]]
    assert "override.created" in types
    assert "gate.overridden" in types


def test_an_override_without_a_reason_is_refused(monkeypatch):
    enrol(monkeypatch, unit(48))
    scan_body = scan().json()

    response = client.post(f"/v1/gate/scans/{scan_body['event_id']}/decision",
                           json={"action": "allow"}, headers=headers())
    assert response.status_code == 400
    assert response.json()["detail"]["error"] == "override_reason_required"


def test_refusing_is_always_recorded(monkeypatch):
    enrol(monkeypatch, unit(49))
    scan_body = scan().json()

    response = client.post(f"/v1/gate/scans/{scan_body['event_id']}/decision",
                           json={"action": "reject", "note": "said it was not him"},
                           headers=headers())
    assert response.status_code == 200
    assert response.json()["override"] is False


def test_confirming_an_allow_is_not_an_override(monkeypatch):
    embedding = unit(50)
    enrol(monkeypatch, embedding)
    measured_liveness(monkeypatch)
    scan_body = scan().json()
    assert scan_body["decision"] == "allow"

    body = client.post(f"/v1/gate/scans/{scan_body['event_id']}/decision",
                       json={"action": "allow"}, headers=headers()).json()
    assert body["override"] is False
    assert body["recorded"] is True
