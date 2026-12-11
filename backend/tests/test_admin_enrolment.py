"""Operator-driven batch enrolment.

The pipeline is stubbed at the service seam, so these tests are about the console
contract: who the subject is, what one bad photo out of thirty does, what the
batch reports about missing angles, and what is refused at submit.
"""

import math
import random
from types import SimpleNamespace

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("numpy")

from fastapi.testclient import TestClient  # noqa: E402

from app.api import admin_enrolment  # noqa: E402
from app.config import settings  # noqa: E402
from app.main import app, body_limit  # noqa: E402
from app.services import vision_service  # noqa: E402
from app.store import get_store  # noqa: E402
from vision.pipeline import NoFaceDetected  # noqa: E402

client = TestClient(app)

OFFICER = "22222222-2222-4222-8222-222222222222"
STUDENT = "11111111-1111-4111-8111-111111111111"


def headers(person_id=OFFICER, roles="registrar"):
    return {"X-Person-Id": person_id, "X-Roles": roles}


def unit(seed: int, dim: int = 512) -> list[float]:
    rng = random.Random(seed)
    raw = [rng.gauss(0, 1) for _ in range(dim)]
    norm = math.sqrt(sum(v * v for v in raw))
    return [v / norm for v in raw]


def varied(seed: int, weight: float = 0.25) -> list[float]:
    """One person, a different pose: same base, different off-axis component."""
    base, offset = unit(1), unit(seed + 5000)
    return [b * (1 - weight) + o * weight for b, o in zip(base, offset)]


def quality(yaw=0.0, pitch=0.0, brightness=130.0):
    return {"face_count": 1, "face_pixels": 240, "blur_variance": 320.0,
            "brightness": brightness, "yaw_deg": yaw, "pitch_deg": pitch,
            "occlusion": None}


class StubPipeline:
    marker = "stub-model"

    def __init__(self, items):
        self.items = list(items)
        self.calls = 0

    def analyse_bytes(self, data):
        self.calls += 1
        item = self.items.pop(0)
        if isinstance(item, Exception):
            raise item
        embedding, measured = item
        import numpy as np
        return SimpleNamespace(
            embedding=np.asarray(embedding, dtype="float32"),
            quality=measured,
            detection=SimpleNamespace(score=0.95),
        )


def use_pipeline(monkeypatch, items):
    """One pipeline instance for the whole request: the endpoint asks for it per
    photo, and a fresh stub each time would replay the first item forever."""
    pipeline = StubPipeline(items)
    monkeypatch.setattr(vision_service, "get_pipeline", lambda: pipeline)
    return pipeline


def upload(session_id, items, monkeypatch):
    use_pipeline(monkeypatch, items)
    files = [("files", (f"photo-{i + 1}.jpg", b"\xff\xd8\xff\xe0stub", "image/jpeg"))
             for i in range(len(items))]
    return client.post(f"/v1/admin/enrolments/{session_id}/photos", files=files,
                       headers=headers())


def make_person(student_no="S-1001", full_name="Amina Yusuf"):
    response = client.post("/v1/admin/people",
                           json={"full_name": full_name, "student_no": student_no},
                           headers=headers())
    assert response.status_code == 201, response.text
    return response.json()


def open_session(student_no="S-1001", full_name="Amina Yusuf"):
    person = make_person(student_no, full_name)
    response = client.post("/v1/admin/enrolments",
                           json={"person_id": person["person_id"],
                                 "evidence_ref": "FORM-77"},
                           headers=headers())
    assert response.status_code == 201, response.text
    return person, response.json()["session_id"]


# ---------------------------------------------------------------- people
def test_batch_photo_route_gets_its_own_body_limit():
    """One request carries 20-30 photos; the ordinary 10 MB cap cannot hold them."""
    assert body_limit("/v1/admin/enrolments/abc/photos") == settings.max_batch_bytes
    assert body_limit("/v1/verify/frame") == settings.max_request_bytes
    assert body_limit("/v1/admin/enrolments") == settings.max_request_bytes
    assert settings.max_batch_bytes > settings.max_request_bytes


def test_creating_a_person_with_a_student_number_is_idempotent():
    first = make_person("S-2001")
    second = client.post("/v1/admin/people",
                         json={"full_name": "Someone Else", "student_no": "S-2001"},
                         headers=headers())

    assert second.status_code == 409
    assert second.json()["detail"]["person_id"] == first["person_id"]


def test_student_number_resolves_to_the_person():
    person = make_person("S-2002")

    found = client.get("/v1/admin/people", params={"student_no": "S-2002"},
                       headers=headers())

    assert found.status_code == 200
    assert found.json()["people"][0]["person_id"] == person["person_id"]
    assert found.json()["people"][0]["identifiers"] == [
        {"type": "student_no", "value": "S-2002"}]


def test_search_by_name_finds_the_person():
    person = make_person("S-2003", full_name="Dawit Bekele")

    found = client.get("/v1/admin/people", params={"q": "dawit"}, headers=headers())

    assert found.status_code == 200
    assert [p["person_id"] for p in found.json()["people"]] == [person["person_id"]]


# ---------------------------------------------------------------- session
def test_the_officer_is_the_actor_and_the_student_is_the_subject():
    person, session_id = open_session("S-3001")

    body = client.get(f"/v1/admin/enrolments/{session_id}", headers=headers()).json()

    assert body["person_id"] == person["person_id"]
    assert body["officer_id"] == OFFICER
    store = get_store()
    if store.name == "memory":
        consent = store.consents[body["consent_id"]]
        assert consent.person_id == person["person_id"]
        assert consent.granted_by == OFFICER
        assert consent.method == "in_person"
        assert consent.evidence_ref == "FORM-77"


def test_unknown_person_cannot_be_enrolled():
    response = client.post("/v1/admin/enrolments",
                           json={"person_id": "99999999-9999-4999-8999-999999999999"},
                           headers=headers())
    assert response.status_code == 404


def test_students_cannot_open_an_enrolment_session():
    response = client.post("/v1/admin/people", json={"full_name": "X"},
                           headers=headers(STUDENT, "student"))
    assert response.status_code == 403


# ---------------------------------------------------------------- batch
def test_one_bad_photo_does_not_fail_the_batch(monkeypatch):
    _, session_id = open_session("S-4001")
    base = varied(0)

    response = upload(session_id, [
        (base, quality(yaw=0.0)),
        (unit(999), quality(yaw=10.0)),
        (base, quality(yaw=0.0)),            # same shot twice
        NoFaceDetected("no face"),           # unusable frame
    ], monkeypatch)

    body = response.json()
    assert response.status_code == 201, body

    verdicts = body["photos"]
    assert [p["accepted"] for p in verdicts] == [True, True, False, False]
    assert verdicts[2]["reasons"] == ["near_duplicate"]
    assert verdicts[2]["duplicate_of"] == "photo-1"
    assert verdicts[3]["reasons"] == ["no_face"]

    assert body["accepted_this_batch"] == 2
    assert body["duplicates_this_batch"] == 1
    assert body["stored_photos"] == 4


def test_frontal_batch_reports_the_angles_it_lacks(monkeypatch):
    _, session_id = open_session("S-4002")
    items = [(varied(i), quality(yaw=0.0, brightness=130.0)) for i in range(5)]

    body = upload(session_id, items, monkeypatch).json()

    assert body["coverage"]["complete"] is False
    assert "yaw:left" in body["coverage"]["missing"]
    assert "yaw:right" in body["coverage"]["missing"]


def test_varied_batch_reports_complete_coverage(monkeypatch):
    _, session_id = open_session("S-4003")
    items = [
        (varied(0), quality(yaw=-20.0, brightness=70.0)),
        (varied(1), quality(yaw=0.0, brightness=130.0)),
        (varied(2), quality(yaw=20.0, brightness=200.0)),
    ]

    body = upload(session_id, items, monkeypatch).json()

    assert body["coverage"]["complete"] is True
    assert body["coverage"]["missing"] == []


def test_batch_stops_at_the_slot_limit(monkeypatch):
    monkeypatch.setattr(admin_enrolment, "MAX_BATCH_SAMPLES", 2)
    _, session_id = open_session("S-4004")
    items = [(varied(i), quality()) for i in range(4)]

    body = upload(session_id, items, monkeypatch).json()

    assert [p["accepted"] for p in body["photos"]] == [True, True, False, False]
    assert body["photos"][2]["reasons"] == ["batch_full"]
    assert body["stored_photos"] == 2
    assert body["remaining_slots"] == 0


def test_rejected_photo_is_stored_so_the_console_can_show_it(monkeypatch):
    _, session_id = open_session("S-4005")
    items = [(varied(0), quality(yaw=0.0)),
             (varied(1), quality(yaw=40.0))]     # head turned past the gate

    body = upload(session_id, items, monkeypatch).json()

    assert body["photos"][1]["accepted"] is False
    assert "yaw" in body["photos"][1]["quality"]["reasons"]
    assert body["stored_photos"] == 2
    assert body["accepted_photos"] == 1


# ---------------------------------------------------------------- submit
def test_submit_builds_a_template_that_verifies(monkeypatch):
    person, session_id = open_session("S-5001")
    monkeypatch.setattr(admin_enrolment, "MIN_BATCH_ACCEPTED", 6)

    items = [(varied(i), quality(yaw=(-20.0 if i % 3 == 0 else 20.0 if i % 3 == 1 else 0.0),
                                brightness=(70.0 if i < 3 else 200.0 if i >= 6 else 130.0)))
             for i in range(8)]
    assert upload(session_id, items, monkeypatch).status_code == 201

    response = client.post(f"/v1/admin/enrolments/{session_id}/submit", headers=headers())
    body = response.json()

    assert response.status_code == 200, body
    assert body["state"] == "submitted"
    assert body["photos_used"] == 8
    assert body["dropped_photo_indices"] == []
    assert body["coverage"]["complete"] is True

    # The gallery now answers with this person, not just with a template id.
    # Liveness is stubbed here because strict mode short-circuits to review
    # before matching - the point of this test is the template, not the policy.
    use_pipeline(monkeypatch, [(varied(3), quality(yaw=5.0))])
    monkeypatch.setattr(vision_service, "resolve_liveness", lambda: (0.97, "stub_pad"))
    verified = client.post(
        "/v1/verify/frame",
        files={"file": ("frame.jpg", b"\xff\xd8\xff\xe0stub", "image/jpeg")},
        data={"challenge_passed": "true", "device_id": "gate-1"},
        headers=headers(OFFICER, "gatekeeper"),
    ).json()

    assert verified["decision"] == "allow", verified
    assert verified["person_id"] == person["person_id"]
    assert verified["score"] > 0.9


def test_submit_refuses_a_batch_below_the_minimum(monkeypatch):
    _, session_id = open_session("S-5002")
    upload(session_id, [(varied(i), quality()) for i in range(3)], monkeypatch)

    response = client.post(f"/v1/admin/enrolments/{session_id}/submit", headers=headers())

    assert response.status_code == 409
    assert response.json()["detail"]["error"] == "not_enough_photos"


def test_submit_refuses_a_batch_of_two_people(monkeypatch):
    _, session_id = open_session("S-5003")
    monkeypatch.setattr(admin_enrolment, "MIN_BATCH_ACCEPTED", 6)

    items = [(varied(i), quality()) for i in range(6)]
    items += [(unit(500 + i), quality()) for i in range(6)]
    assert upload(session_id, items, monkeypatch).status_code == 201

    response = client.post(f"/v1/admin/enrolments/{session_id}/submit", headers=headers())

    assert response.status_code == 409
    assert response.json()["detail"]["error"] == "inconsistent_batch"


# ---------------------------------------------------------------- review queue
def two_people_batch(monkeypatch, student_no="S-6001"):
    """Six photos of one person and six of another, uploaded together."""
    person, session_id = open_session(student_no)
    monkeypatch.setattr(admin_enrolment, "MIN_BATCH_ACCEPTED", 6)
    items = [(varied(i), quality()) for i in range(6)]
    items += [(unit(500 + i), quality()) for i in range(6)]
    assert upload(session_id, items, monkeypatch).status_code == 201
    response = client.post(f"/v1/admin/enrolments/{session_id}/submit", headers=headers())
    return person, session_id, response.json()["detail"]


def test_a_mixed_batch_becomes_a_review_with_the_evidence_attached(monkeypatch):
    person, session_id, detail = two_people_batch(monkeypatch)

    assert detail["error"] == "inconsistent_batch"
    review_id = detail["review_id"]

    # The photos purge after 30 days; the evidence has to stand alone.
    evidence = detail["evidence"]
    assert len(evidence["photos"]) == 12
    assert evidence["anchor_photo"] in range(1, 13)
    assert len(evidence["disagreeing"]) == 6
    assert set(evidence["agreeing"]) | set(evidence["disagreeing"]) == set(range(1, 13))

    queue = client.get("/v1/admin/reviews", headers=headers()).json()
    assert [r["review_id"] for r in queue["reviews"]] == [review_id]
    assert queue["reviews"][0]["full_name"] == person["full_name"]
    assert queue["reviews"][0]["reason"] == "inconsistent_batch"
    assert queue["counts"]["open"] == 1

    # The session stays open and the console is told why a submit would fail.
    session = client.get(f"/v1/admin/enrolments/{session_id}", headers=headers()).json()
    assert session["state"] == "open"
    assert session["open_review"]["review_id"] == review_id


def test_approving_a_mixed_batch_enrols_the_agreeing_group(monkeypatch):
    person, session_id, detail = two_people_batch(monkeypatch, "S-6002")

    response = client.post(f"/v1/admin/reviews/{detail['review_id']}/approve",
                           json={"note": "photos 7-12 are the student, the rest a colleague"},
                           headers=headers())
    body = response.json()

    assert response.status_code == 200, body
    assert body["state"] == "approved"
    assert body["session_state"] == "submitted"
    assert body["photos_used"] == 6
    assert len(body["dropped_photo_indices"]) == 6
    assert any("excluded as inconsistent" in w for w in body["warnings"])

    store = get_store()
    assert len(store.active_templates(person["person_id"])) == 1
    session = client.get(f"/v1/admin/enrolments/{session_id}", headers=headers()).json()
    assert session["state"] == "submitted"
    assert session["open_review"] is None


def test_rejecting_a_batch_closes_it_for_good(monkeypatch):
    _, session_id, detail = two_people_batch(monkeypatch, "S-6003")

    body = client.post(f"/v1/admin/reviews/{detail['review_id']}/reject",
                       json={"note": "wrong folder - two students in these photos"},
                       headers=headers()).json()

    assert body["state"] == "rejected"
    assert body["session_state"] == "rejected"

    # Nothing can be added to a refused batch afterwards.
    more = upload(session_id, [(varied(0), quality())], monkeypatch)
    assert more.status_code == 409


def test_a_batch_that_matches_another_person_is_not_enrolled_yet(monkeypatch):
    """Siblings exist, so a near-identical face is a question, not a verdict."""
    monkeypatch.setattr(admin_enrolment, "MIN_BATCH_ACCEPTED", 6)

    first, first_session = open_session("S-6101")
    assert upload(first_session, [(varied(i), quality()) for i in range(8)],
                 monkeypatch).status_code == 201
    assert client.post(f"/v1/admin/enrolments/{first_session}/submit",
                       headers=headers()).status_code == 200

    twin, twin_session = open_session("S-6102", full_name="Twin Sister")
    assert upload(twin_session, [(varied(i), quality()) for i in range(8)],
                  monkeypatch).status_code == 201
    response = client.post(f"/v1/admin/enrolments/{twin_session}/submit", headers=headers())
    body = response.json()

    assert response.status_code == 409
    assert body["detail"]["error"] == "possible_duplicate"
    matches = body["detail"]["matches"]
    assert matches[0]["person_id"] == first["person_id"]
    assert matches[0]["full_name"] == first["full_name"]

    # No template for the second person while the question is open.
    store = get_store()
    assert store.active_templates(twin["person_id"]) == []
    assert len(store.active_templates(first["person_id"])) == 1

    approved = client.post(f"/v1/admin/reviews/{body['detail']['review_id']}/approve",
                           json={"note": "twins - registrar checked their student cards"},
                           headers=headers())
    assert approved.status_code == 200, approved.text
    assert len(store.active_templates(twin["person_id"])) == 1
    # The sibling's template is untouched: they were never the subject here.
    assert len(store.active_templates(first["person_id"])) == 1


def test_re_enrolling_the_same_person_is_not_a_duplicate_review(monkeypatch):
    monkeypatch.setattr(admin_enrolment, "MIN_BATCH_ACCEPTED", 6)
    person, first = open_session("S-6201")
    upload(first, [(varied(i), quality()) for i in range(8)], monkeypatch)
    assert client.post(f"/v1/admin/enrolments/{first}/submit",
                       headers=headers()).status_code == 200

    again = client.post("/v1/admin/enrolments",
                        json={"person_id": person["person_id"]}, headers=headers())
    second = again.json()["session_id"]
    upload(second, [(varied(i + 20), quality()) for i in range(8)], monkeypatch)

    response = client.post(f"/v1/admin/enrolments/{second}/submit", headers=headers())

    assert response.status_code == 200, response.text
    store = get_store()
    # The new template replaced the old one rather than sitting beside it.
    assert len(store.active_templates(person["person_id"])) == 1


def test_only_a_registrar_may_close_a_review(monkeypatch):
    _, _, detail = two_people_batch(monkeypatch, "S-6004")

    response = client.post(f"/v1/admin/reviews/{detail['review_id']}/approve",
                           json={"note": "fine, enrol them"},
                           headers=headers(OFFICER, "enrolment_officer"))

    assert response.status_code == 403
    assert client.get(f"/v1/admin/reviews/{detail['review_id']}",
                      headers=headers()).json()["state"] == "open"


def test_a_review_needs_a_note_and_can_only_be_closed_once(monkeypatch):
    _, _, detail = two_people_batch(monkeypatch, "S-6005")
    path = f"/v1/admin/reviews/{detail['review_id']}/reject"

    assert client.post(path, json={"note": "no"}, headers=headers()).status_code == 422
    assert client.post(path, json={"note": "two people in one folder"},
                       headers=headers()).status_code == 200

    second = client.post(path, json={"note": "two people in one folder"}, headers=headers())
    assert second.status_code == 409
    assert second.json()["detail"]["error"] == "review_closed"


def test_submit_drops_the_photo_that_is_not_the_person(monkeypatch):
    _, session_id = open_session("S-5004")
    monkeypatch.setattr(admin_enrolment, "MIN_BATCH_ACCEPTED", 6)

    items = [(varied(i), quality()) for i in range(8)] + [(unit(999), quality())]
    assert upload(session_id, items, monkeypatch).status_code == 201

    body = client.post(f"/v1/admin/enrolments/{session_id}/submit",
                       headers=headers()).json()

    assert body["photos_used"] == 8
    assert body["dropped_photo_indices"] == [9]
    assert any("excluded as inconsistent" in w for w in body["warnings"])


def test_a_submitted_session_cannot_take_more_photos(monkeypatch):
    _, session_id = open_session("S-5005")
    monkeypatch.setattr(admin_enrolment, "MIN_BATCH_ACCEPTED", 3)
    upload(session_id, [(varied(i), quality()) for i in range(3)], monkeypatch)
    assert client.post(f"/v1/admin/enrolments/{session_id}/submit",
                       headers=headers()).status_code == 200

    response = upload(session_id, [(varied(9), quality())], monkeypatch)

    assert response.status_code == 409
    assert response.json()["detail"]["error"] == "session_not_open"

# ---------------------------------------------------------------- batch actions
def submitted_batch(monkeypatch, student_no="S-7001"):
    person, session_id = open_session(student_no)
    monkeypatch.setattr(admin_enrolment, "MIN_BATCH_ACCEPTED", 6)
    assert upload(session_id, [(varied(i), quality()) for i in range(8)],
                  monkeypatch).status_code == 201
    response = client.post(f"/v1/admin/enrolments/{session_id}/submit", headers=headers())
    assert response.status_code == 200, response.text
    return person, session_id


def test_the_batch_list_carries_the_id_and_the_action_preconditions(monkeypatch):
    person, session_id = submitted_batch(monkeypatch)

    body = client.get("/v1/admin/enrolments", headers=headers()).json()
    batch = body["batches"][0]

    assert batch["session_id"] == session_id
    assert batch["full_name"] == person["full_name"]
    assert batch["state"] == "submitted"
    assert batch["accepted_photos"] == 8
    assert batch["template_status"] == "active"
    assert batch["has_active_template"] is True


def test_revoking_a_batch_revokes_its_template_but_keeps_the_photos(monkeypatch):
    person, session_id = submitted_batch(monkeypatch, "S-7002")

    response = client.post(f"/v1/admin/enrolments/{session_id}/revoke", headers=headers())

    assert response.status_code == 200, response.text
    assert response.json()["template_status"] == "revoked"
    assert get_store().active_templates(person["person_id"]) == []
    photos = client.get(f"/v1/admin/enrolments/{session_id}/photos", headers=headers())
    assert photos.status_code == 200
    assert len(photos.json()["photos"]) == 8


def test_deleting_a_batch_revokes_then_removes_it(monkeypatch):
    person, session_id = submitted_batch(monkeypatch, "S-7003")

    response = client.delete(f"/v1/admin/enrolments/{session_id}", headers=headers())

    assert response.status_code == 200, response.text
    assert response.json()["revoked"]
    assert get_store().get_session(session_id) is None
    assert get_store().active_templates(person["person_id"]) == []
    assert client.get(f"/v1/admin/enrolments/{session_id}",
                      headers=headers()).status_code == 404


def test_retake_opens_a_new_batch_for_the_same_person(monkeypatch):
    person, session_id = submitted_batch(monkeypatch, "S-7004")

    response = client.post(f"/v1/admin/enrolments/{session_id}/retake", headers=headers())

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["person_id"] == person["person_id"]
    assert body["session_id"] != session_id
    assert body["state"] == "open"
    assert body["stored_photos"] == 0
    assert get_store().get_session(session_id).state == "submitted"
