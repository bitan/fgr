"""Operator-driven batch enrolment.

The kiosk path enrols a student from three live frames. This router is the
registrar's console instead: an officer creates or finds the person, records that
a signed consent exists, and uploads 20-30 deliberately varied photos.

Two things make it a different endpoint rather than a flag on the old one:

  * the **subject is a field, not the caller**. A student enrolling themselves and
    an officer enrolling someone else are different acts with different
    accountability, so the officer's identity is recorded as an actor while the
    student stays the subject of the consent and the template;
  * the **batch is the unit of work**. One blurry photo out of thirty must not
    fail the request, so each file gets its own verdict, near-duplicates are
    dropped instead of wasting slots, and the response says which angles and
    lighting conditions the batch still lacks.

The thresholds below are starting points, calibrated in week 4 like every other
number in the decision path.
"""

from __future__ import annotations

import hashlib
import uuid

from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile, status
from pydantic import BaseModel, Field

from ..api.security import Principal, require_roles
from ..domain import batch
from ..services import image_store, vision_service
from ..store import get_store, roster
from ..store.records import Sample
from . import enrolment as enrolment_api
from .vision import FrameRejected, analyse_frame, read_frame

router = APIRouter(prefix="/v1/admin", tags=["enrolment"])

# A batch is capped by stored photos, not accepted ones: a rejected frame still
# uses a slot, and an operator who uploads 60 blurry pictures should be told to
# reshoot rather than silently accepted.
MAX_BATCH_SAMPLES = 40

# Enough photos for the centroid to be meaningful after outlier rejection. Below
# this the console asks for more; it is a floor, not a target - the target is
# coverage, which is reported separately.
MIN_BATCH_ACCEPTED = 12

ENROLMENT_ROLES = ("registrar", "security_admin", "enrolment_officer")
# Reading the batch list is wider: an auditor watches the same pane as the
# officer, but only the enrolment roles may change what is in it.
BATCH_VIEW_ROLES = ENROLMENT_ROLES + ("auditor",)
# Closing a review is a ruling on someone's biometrics, so it is narrower than
# capturing the batch: an officer may submit, only a registrar may decide.
REVIEW_ROLES = ("registrar", "security_admin")

GUIDANCE = [
    "Frontal, look straight at the camera",
    "Then a shot turned to each side, roughly 20-30 degrees",
    "One with glasses if they wear them, one without",
    "One by a window or outdoors so the gallery is not all one lighting",
    "Blur and turned-away photos are rejected; retake rather than keep them",
]


class PersonCreate(BaseModel):
    full_name: str = Field(..., min_length=1, max_length=200)
    student_no: str | None = Field(None, description="stored as person_identifier")
    person_type: str = Field("student", description="student | staff | contractor | visitor")


class EnrolmentStart(BaseModel):
    person_id: str
    consent_policy_code: str = "enrolment-v1"
    method: str = Field("in_person", description="portal | in_person | paper")
    evidence_ref: str | None = Field(None, description="signed form or reference number")


def _person_body(person, identifiers: list[dict] | None = None) -> dict:
    return {"person_id": person.id, "full_name": person.full_name,
            "person_type": person.person_type, "status": person.status,
            "identifiers": identifiers or []}


def _session_body(session_id: str, session) -> dict:
    accepted = [s for s in session.samples if s.accepted]
    report = batch.coverage([s.quality for s in accepted])
    review = get_store().open_review_for(session_id)
    return {
        "session_id": session_id,
        "person_id": session.person_id,
        "consent_id": session.consent_id,
        "officer_id": session.officer_id,
        "state": session.state,
        "stored_photos": len(session.samples),
        "accepted_photos": len(accepted),
        "remaining_slots": max(0, MAX_BATCH_SAMPLES - len(session.samples)),
        "min_accepted": MIN_BATCH_ACCEPTED,
        "ready_to_submit": len(accepted) >= MIN_BATCH_ACCEPTED,
        "coverage": report,
        # Set when a submit was refused and is waiting on a registrar. The
        # console shows the ticket instead of offering a submit that would only
        # raise the same flag again.
        "open_review": {"review_id": review.id, "reason": review.reason} if review else None,
    }


# ---------------------------------------------------------------- people
@router.post("/people", status_code=status.HTTP_201_CREATED)
def create_person(payload: PersonCreate,
                  principal: Principal = Depends(require_roles(*ENROLMENT_ROLES))):
    """Create the person a batch will be attached to.

    Idempotency is deliberate: a student number that already exists is a 409 with
    the existing person, not a second row. Two person rows for one student would
    split their template across two identities and make every match a coin flip.
    """
    store = get_store()
    identifiers: dict[str, str] = {}
    if payload.student_no:
        existing = store.find_person_by_identifier("student_no", payload.student_no)
        if existing is not None:
            raise HTTPException(status.HTTP_409_CONFLICT, {
                "error": "identifier_taken",
                "detail": f"student_no {payload.student_no} already belongs to {existing.full_name}",
                "person_id": existing.id,
            })
        identifiers["student_no"] = payload.student_no

    try:
        person = store.create_person(payload.full_name, payload.person_type, identifiers)
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc

    # Put the person id on the register row so the desk can tell "on the
    # register" from "actually enrolled", and the gate can print the year and
    # department beside the name. Best effort: a student who is not in the
    # register still gets enrolled.
    if payload.student_no:
        roster.link(payload.student_no, person.id)

    return _person_body(person, [{"type": k, "value": v} for k, v in identifiers.items()])


@router.get("/people")
def search_people(student_no: str | None = None, q: str | None = None, limit: int = 50,
                  principal: Principal = Depends(require_roles(*ENROLMENT_ROLES))):
    store = get_store()
    if student_no:
        person = store.find_person_by_identifier("student_no", student_no)
        if person is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, {
                "error": "person_not_found", "detail": f"no person with student_no {student_no}"})
        return {"people": [_person_body(person, [{"type": "student_no", "value": student_no}])]}
    return {"people": store.search_people(q, limit)}


@router.get("/people/{person_id}")
def get_person(person_id: str,
               principal: Principal = Depends(require_roles(*ENROLMENT_ROLES))):
    person = get_store().get_person(person_id)
    if person is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, {"error": "person_not_found"})
    return _person_body(person)


# ---------------------------------------------------------------- sessions
@router.post("/enrolments", status_code=status.HTTP_201_CREATED)
def start_enrolment(payload: EnrolmentStart,
                    principal: Principal = Depends(require_roles(*ENROLMENT_ROLES))):
    """Open a batch session for one person.

    The consent row names the student, and ``granted_by`` names the officer
    asserting that the student signed. That is why this endpoint is not the
    self-service one: there the caller and the subject are the same person and the
    distinction cannot be recorded.
    """
    store = get_store()
    person = store.get_person(payload.person_id)
    if person is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, {
            "error": "person_not_found",
            "detail": "create the person first - /v1/admin/people"})

    try:
        consent = store.record_consent(
            payload.person_id, payload.consent_policy_code, "enrolment",
            method=payload.method, granted_by=principal.person_id,
            evidence_ref=payload.evidence_ref,
        )
        session = store.open_enrolment(payload.person_id, consent.id,
                                       officer_id=principal.person_id)
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc

    return {
        "session_id": session.id,
        "person_id": person.id,
        "full_name": person.full_name,
        "consent_id": consent.id,
        "officer_id": session.officer_id,
        "max_photos": MAX_BATCH_SAMPLES,
        "min_accepted": MIN_BATCH_ACCEPTED,
        "required_coverage": [req.describe() for req in batch.REQUIREMENTS],
        "guidance": GUIDANCE,
    }


@router.get("/enrolments")
def list_enrolments(state: str | None = None, limit: int = 100,
                    principal: Principal = Depends(require_roles(*BATCH_VIEW_ROLES))):
    """Every recent batch, newest first, with the buttons' preconditions.

    The live pane used to infer enrolled batches from audit rows, so a fresh
    restart showed nothing until someone enrolled again. The batch table is the
    source of truth; the audit tail stays beside it as the history.
    """
    store = get_store()
    entries = []
    for header in store.list_sessions(limit=limit, state=state):
        session = store.get_session(header.id)
        if session is None:
            continue
        person = store.get_person(session.person_id)
        templates = store.templates_for_session(session.id)
        active = next((t for t in templates if t.status == "active"), None)
        latest = active or (templates[0] if templates else None)
        entries.append({
            "session_id": session.id,
            "person_id": session.person_id,
            "full_name": person.full_name if person else None,
            "state": session.state,
            "opened_at": session.opened_at.isoformat(),
            "stored_photos": len(session.samples),
            "accepted_photos": sum(1 for s in session.samples if s.accepted),
            "min_accepted": MIN_BATCH_ACCEPTED,
            "template_id": latest.id if latest else None,
            "template_status": latest.status if latest else None,
            "has_active_template": active is not None,
        })
    return {"batches": entries}


@router.get("/enrolments/{session_id}")
def read_enrolment(session_id: str,
                   principal: Principal = Depends(require_roles(*ENROLMENT_ROLES))):
    session = get_store().get_session(session_id)
    if session is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, {"error": "session_not_found"})
    return _session_body(session_id, session)


@router.post("/enrolments/{session_id}/photos", status_code=status.HTTP_201_CREATED)
async def add_photos(session_id: str,
                     files: list[UploadFile] = File(...),
                     principal: Principal = Depends(require_roles(*ENROLMENT_ROLES))):
    """Run a whole batch of photos through the pipeline in one request.

    Per-file failures are verdicts, not errors: a batch of thirty photos should
    not be discarded because two of them are blurred. Only a missing model fails
    the request, because then every photo would fail identically.
    """
    store = get_store()
    session = store.get_session(session_id)
    if session is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, {"error": "session_not_found"})
    if session.state != "open":
        raise HTTPException(status.HTTP_409_CONFLICT, {
            "error": "session_not_open", "detail": f"session is {session.state}"})

    stored = len(session.samples)
    accepted_vectors = [list(s.embedding) for s in session.samples if s.accepted and s.embedding]
    photos: list[dict] = []

    for upload in files:
        name = upload.filename or f"photo-{len(photos) + 1}"

        if stored >= MAX_BATCH_SAMPLES:
            photos.append({"name": name, "accepted": False, "reasons": ["batch_full"],
                           "duplicate_of": None, "quality": None})
            continue

        data: bytes | None = None
        try:
            data = await read_frame(upload)
            analysis = analyse_frame(data)
        except vision_service.VisionUnavailable as exc:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, {
                "error": "vision_unavailable", "detail": str(exc)}) from exc
        except FrameRejected as exc:
            # A frame that could not be analysed is still a stored sample: the
            # console shows the operator what was refused and why.
            stored += 1
            key = f"enrolment/{session_id}/{uuid.uuid4().hex}.jpg"
            store.add_sample(session_id, Sample(
                index=stored,
                quality={"score": 0.0, "reasons": [exc.code]},
                asset_key=key,
                accepted=False,
            ))
            # A refused frame is still retained: "why was this rejected" is a
            # question the officer asks with the picture in front of them.
            if data is not None:
                image_store.save(key, data)
            photos.append({"name": name, "accepted": False, "reasons": [exc.code],
                           "duplicate_of": None, "quality": None})
            continue

        report = vision_service.to_quality_report(analysis.quality)
        reasons = list(report.reasons)
        duplicate_of = None
        vector: list[float] | None = None
        accepted = report.accepted

        if accepted:
            vector = [float(v) for v in analysis.embedding.tolist()]
            index = _duplicate_index(vector, accepted_vectors)
            if index is not None:
                accepted, duplicate_of = False, f"photo-{index + 1}"
                reasons = ["near_duplicate"]
            else:
                accepted_vectors.append(vector)

        measured = analysis.quality
        quality = {
            "score": float(report.score),
            "reasons": reasons,
            "blur_variance": float(measured.get("blur_variance") or 0.0),
            "yaw_deg": float(measured.get("yaw_deg") or 0.0),
            "pitch_deg": float(measured.get("pitch_deg") or 0.0),
            "brightness": float(measured.get("brightness") or 0.0),
            "occlusion": measured.get("occlusion"),
            "face_pixels": int(measured.get("face_pixels") or 0),
            "det_score": float(analysis.detection.score),
            "byte_size": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
        }

        stored += 1
        key = f"enrolment/{session_id}/{uuid.uuid4().hex}.jpg"

        store.add_sample(session_id, Sample(
            index=stored, quality=quality,
            asset_key=key,
            accepted=accepted, embedding=vector if accepted else None,
        ))
        image_store.save(key, data)

        photos.append({
            # ``reasons`` sits at the top level for every verdict, analysed or not,
            # so the console can render one list without special cases.
            "name": name, "accepted": accepted, "duplicate_of": duplicate_of,
            "reasons": reasons,
            "quality": {"score": round(quality["score"], 4), "reasons": reasons,
                        "yaw_deg": round(quality["yaw_deg"], 2),
                        "pitch_deg": round(quality["pitch_deg"], 2),
                        "brightness": round(quality["brightness"], 2),
                        "blur_variance": round(quality["blur_variance"], 2),
                        "face_pixels": quality["face_pixels"]},
        })

    refreshed = store.get_session(session_id)
    body = _session_body(session_id, refreshed)
    body.update({
        "photos": photos,
        "accepted_this_batch": sum(1 for p in photos if p["accepted"]),
        "duplicates_this_batch": sum(1 for p in photos if p["duplicate_of"]),
    })
    return body


def _duplicate_index(vector: list[float], accepted: list[list[float]]) -> int | None:
    """The first already-accepted photo this one is a re-shot of, if any."""
    for i, other in enumerate(accepted):
        if batch.cosine(vector, other) >= batch.NEAR_DUPLICATE_COSINE:
            return i
    return None


def _build(session, relaxed: bool = False) -> batch.BatchTemplate:
    """One template from the stored photos.

    ``relaxed`` is what a reviewer grants when they have looked at a flagged batch
    and decided it really is one person: the agreeing group still has to hold
    together, but the "too many outliers" ratio is waived.
    """
    vectors = [list(s.embedding) for s in session.samples if s.accepted and s.embedding]
    return batch.robust_template(
        vectors, max_dropped_ratio=1.0 if relaxed else batch.MAX_DROPPED_RATIO)


def _possible_duplicates(store, session, vector: list[float]) -> list[dict]:
    """Other people this batch already matches, with names for the registrar.

    The subject's own template is excluded: a student re-enrolling is the
    expected match, and their previous template is retired by the submit that
    follows. What needs a human is a *different* person looking the same, because
    two near-identical templates make the gate's margin rule send every crossing
    to review for as long as both exist.
    """
    threshold = enrolment_api.service.duplicate_threshold
    matches = []
    for candidate in store.search(vector, top_k=3):
        if candidate.person_id == session.person_id or candidate.score < threshold:
            continue
        person = store.get_person(candidate.person_id)
        matches.append({"person_id": candidate.person_id,
                        "full_name": person.full_name if person else None,
                        "cosine": round(candidate.score, 4)})
    return matches


def _needs_review(error: str, detail: str, review, extra: dict | None = None):
    """The 409 that parks a batch in the queue, carrying the ticket number."""
    body = {"error": error, "detail": detail, "review_id": review.id,
            "person_id": review.person_id, "evidence": review.detail,
            "next_step": f"POST /v1/admin/reviews/{review.id}/approve or /reject"}
    body.update(extra or {})
    return HTTPException(status.HTTP_409_CONFLICT, body)


# ---------------------------------------------------------------- review queue
def _review_body(review) -> dict:
    store = get_store()
    person = store.get_person(review.person_id)
    session = store.get_session(review.session_id)
    return {
        "review_id": review.id,
        "reason": review.reason,
        "state": review.state,
        "raised_at": review.raised_at.isoformat(),
        "person_id": review.person_id,
        "full_name": person.full_name if person else None,
        "session_id": review.session_id,
        "session_state": session.state if session else None,
        "stored_photos": len(session.samples) if session else None,
        "evidence": review.detail,
        "decided_at": review.decided_at.isoformat() if review.decided_at else None,
        "reviewer_id": review.reviewer_id,
        "decision_note": review.decision_note,
    }


def _open_review(store, review_id: str):
    review = store.get_review(review_id)
    if review is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, {"error": "review_not_found"})
    if review.state != "open":
        raise HTTPException(status.HTTP_409_CONFLICT, {
            "error": "review_closed", "detail": f"review is already {review.state}"})
    return review


class ReviewDecision(BaseModel):
    # A decision about someone's biometrics is worth a sentence. The override
    # endpoint requires the same for the same reason: an appeal is answered from
    # this note, months later, by someone who was not there.
    note: str = Field(..., min_length=3, max_length=500)


@router.get("/reviews")
def list_reviews(state: str = "open", limit: int = 50,
                 principal: Principal = Depends(require_roles(*ENROLMENT_ROLES))):
    """The queue, newest first. ``state=all`` returns decisions as well."""
    store = get_store()
    reviews = store.list_reviews(None if state == "all" else state, limit)
    return {"reviews": [_review_body(r) for r in reviews],
            "counts": {"open": len(store.list_reviews("open", 500))}}


@router.get("/reviews/{review_id}")
def read_review(review_id: str,
                principal: Principal = Depends(require_roles(*ENROLMENT_ROLES))):
    review = get_store().get_review(review_id)
    if review is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, {"error": "review_not_found"})
    return _review_body(review)


@router.post("/reviews/{review_id}/approve")
def approve_review(review_id: str, payload: ReviewDecision,
                   principal: Principal = Depends(require_roles(*REVIEW_ROLES))):
    """Rule that the batch is one person after all, and enrol them from it.

    For a duplicate flag this creates the template that the submit deliberately
    withheld. For an inconsistent batch it builds from the agreeing group with
    the outlier ratio waived - the reviewer has seen the per-photo scores and is
    accepting that the rest is noise.
    """
    store = get_store()
    review = _open_review(store, review_id)
    session = store.get_session(review.session_id)
    if session is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, {"error": "session_not_found"})
    if session.state != "open":
        raise HTTPException(status.HTTP_409_CONFLICT, {
            "error": "session_not_open", "detail": f"session is {session.state}"})

    relaxed = review.reason == "inconsistent_batch"
    try:
        built = _build(session, relaxed=relaxed)
    except batch.BatchInconsistent as exc:
        # Approving does not conjure a template out of photos that still do not
        # agree. The review stays open so the registrar can reject it instead.
        raise HTTPException(status.HTTP_409_CONFLICT, {
            "error": "cannot_build_template", "detail": str(exc),
            "evidence": exc.evidence()}) from exc
    except ValueError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, {
            "error": "cannot_build_template", "detail": str(exc)}) from exc

    template = store.submit_enrolment(session.id, built.template)
    store.decide_review(review_id, principal.person_id, True, payload.note)

    warnings = []
    if built.dropped:
        warnings.append(f"{len(built.dropped)} photo(s) excluded as inconsistent")
    if review.reason == "possible_duplicate":
        matches = (review.detail or {}).get("matches") or []
        if matches:
            warnings.append(
                f"both templates stay live; while they are this close the gate sends "
                f"crossings to review rather than guessing")

    return {"review_id": review_id, "state": "approved", "session_state": "submitted",
            "template_id": template.id, "photos_used": len(built.kept),
            "dropped_photo_indices": [i + 1 for i in built.dropped],
            "reviewer_id": principal.person_id, "note": payload.note,
            "warnings": warnings}


@router.post("/reviews/{review_id}/reject")
def reject_review(review_id: str, payload: ReviewDecision,
                  principal: Principal = Depends(require_roles(*REVIEW_ROLES))):
    """Throw the batch away: it was the wrong person, or two people at once.

    The session is closed as rejected rather than reopened, so nothing can be
    added to it afterwards and the evidence of what was refused stays intact.
    """
    store = get_store()
    review = _open_review(store, review_id)
    store.close_session(review.session_id, "rejected", payload.note)
    store.decide_review(review_id, principal.person_id, False, payload.note)
    return {"review_id": review_id, "state": "rejected", "session_state": "rejected",
            "person_id": review.person_id, "reviewer_id": principal.person_id,
            "note": payload.note,
            "next_step": "start a new enrolment session with the right photos"}


@router.post("/enrolments/{session_id}/submit")
def submit_enrolment(session_id: str,
                     principal: Principal = Depends(require_roles(*ENROLMENT_ROLES))):
    """Turn the batch into one template.

    The template is the centroid of the photos that agree with each other. Photos
    far from that centre are excluded and reported, and a batch that is mostly
    outliers is refused outright rather than enrolled - a template built from the
    wrong person is not discovered until the gate, weeks later.
    """
    store = get_store()
    session = store.get_session(session_id)
    if session is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, {"error": "session_not_found"})
    if session.state != "open":
        raise HTTPException(status.HTTP_409_CONFLICT, {
            "error": "session_not_open", "detail": f"session is {session.state}"})

    accepted = [s for s in session.samples if s.accepted and s.embedding]
    report = batch.coverage([s.quality for s in accepted])
    if len(accepted) < MIN_BATCH_ACCEPTED:
        raise HTTPException(status.HTTP_409_CONFLICT, {
            "error": "not_enough_photos",
            "detail": f"need {MIN_BATCH_ACCEPTED} accepted photos, have {len(accepted)}",
            "coverage": report,
        })

    try:
        built = _build(session)
    except batch.BatchInconsistent as exc:
        # Not an error the operator can fix by retrying: the photos disagree, so
        # a person has to look at them. The review row holds the evidence the
        # reviewer needs after the photos themselves have been purged.
        review = store.raise_review(session_id, session.person_id, "inconsistent_batch",
                                    exc.evidence())
        raise _needs_review("inconsistent_batch", str(exc), review) from exc
    except ValueError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, {
            "error": "cannot_build_template", "detail": str(exc)}) from exc

    # A match against someone else's gallery is a question for a human - siblings
    # and twins exist, and a false reject at enrolment is a support ticket for a
    # month. No template is created while that question is open: the gallery must
    # not carry two vectors it cannot tell apart, and retiring this person's
    # previous template before the answer arrives could leave them with none.
    matches = _possible_duplicates(store, session, built.template)
    if matches:
        review = store.raise_review(
            session_id, session.person_id, "possible_duplicate",
            {"matches": matches, "photos_used": len(built.kept),
             "threshold": enrolment_api.service.duplicate_threshold})
        best = matches[0]
        raise _needs_review(
            "possible_duplicate",
            f"this batch is {best['cosine']:.2f} similar to {best['full_name']} "
            f"- a registrar has to confirm they are different people",
            review, {"matches": matches})

    duplicates = enrolment_api.service.duplicate_check(store.search(built.template, top_k=3))
    template = store.submit_enrolment(session_id, built.template)

    warnings = []
    if report["missing"]:
        warnings.append("batch does not cover: " + ", ".join(report["missing"]))
    if built.dropped:
        warnings.append(f"{len(built.dropped)} photo(s) excluded as inconsistent")

    return {
        "session_id": session_id,
        "person_id": session.person_id,
        "template_id": template.id,
        "state": "submitted",
        "photos_used": len(built.kept),
        "dropped_photo_indices": [i + 1 for i in built.dropped],
        "duplicate_check": duplicates,
        "coverage": report,
        "warnings": warnings,
        "note": "raw photos purge 30 days after enrolment (db/schema.sql)",
    }


# ---------------------------------------------------------------- correcting a batch
@router.get("/enrolments/{session_id}/photos")
def list_session_photos(session_id: str,
                        principal: Principal = Depends(require_roles(*ENROLMENT_ROLES))):
    """Every photo in a batch, for an expanded row in the console.

    ``image_url`` is null for any photo stored before images were retained, and
    for one whose file has since been purged. The console shows the measurements
    instead of a broken frame, because the verdict is still the evidence.
    """
    store = get_store()
    session = store.get_session(session_id)
    if session is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, {"error": "session_not_found"})

    photos = []
    for sample in session.samples:
        quality = sample.quality or {}
        photos.append({
            "sample_id": sample.id,
            "index": sample.index,
            "accepted": sample.accepted,
            "reasons": quality.get("reasons") or [],
            "yaw_deg": round(float(quality.get("yaw_deg") or 0.0), 1),
            "brightness": round(float(quality.get("brightness") or 0.0), 1),
            "retained": bool(sample.asset_key) and image_store.exists(sample.asset_key),
            "image_url": (f"/v1/admin/samples/{sample.id}/image"
                          if sample.id and image_store.exists(sample.asset_key) else None),
        })

    person = store.get_person(session.person_id)
    return {"session_id": session_id, "person_id": session.person_id,
            "full_name": person.full_name if person else None,
            "state": session.state,
            "accepted_photos": sum(1 for p in photos if p["accepted"]),
            "min_accepted": MIN_BATCH_ACCEPTED,
            "photos": photos}


@router.get("/samples/{sample_id}/image")
def read_sample_image(sample_id: str,
                      principal: Principal = Depends(require_roles(*ENROLMENT_ROLES))):
    """The retained JPEG for one photo of a batch.

    Served through the API rather than as a static file so the enrolment roles
    gate it: a face photo is not something an unauthenticated path should reach.
    """
    sample = get_store().get_sample(sample_id)
    if sample is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, {"error": "sample_not_found"})
    data = image_store.load(sample["asset_key"] or "")
    if data is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, {"error": "image_not_retained"})
    return Response(content=data, media_type=_sniff_mime(data),
                    headers={"Cache-Control": "private, max-age=300"})


def _sniff_mime(data: bytes) -> str:
    """The stored bytes are the upload, so label them for what they are."""
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data[:3] == b"GIF":
        return "image/gif"
    return "application/octet-stream"


@router.delete("/samples/{sample_id}")
def remove_sample(sample_id: str,
                  principal: Principal = Depends(require_roles(*ENROLMENT_ROLES))):
    """Remove one photo from a batch.

    A batch that is already enrolled keeps the template it built until the
    console resubmits, so the response says so rather than leaving the operator
    to guess whether anything changed at the gate.
    """
    store = get_store()
    try:
        sample = store.delete_sample(sample_id)
    except ValueError as exc:
        detail = str(exc)
        code = (status.HTTP_404_NOT_FOUND if detail == "sample not found"
                else status.HTTP_409_CONFLICT)
        raise HTTPException(code, {"error": "cannot_remove_photo", "detail": detail}) from exc

    image_store.remove(sample["asset_key"] or "")
    return {"sample_id": sample_id, "session_id": sample["session_id"], "removed": True,
            "needs_resubmit": sample["session_state"] == "submitted",
            "next_step": f"POST /v1/admin/enrolments/{sample['session_id']}/resubmit"}


@router.post("/enrolments/{session_id}/resubmit")
def resubmit_enrolment(session_id: str,
                       principal: Principal = Depends(require_roles(*ENROLMENT_ROLES))):
    """Rebuild an enrolled batch's template from the photos that are left.

    The duplicate check that a first submit runs is skipped on purpose: the
    gallery already accepted this person, and the only thing that changed is
    which of their own photos the template is built from.
    """
    store = get_store()
    session = store.get_session(session_id)
    if session is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, {"error": "session_not_found"})

    accepted = [s for s in session.samples if s.accepted and s.embedding]
    if len(accepted) < MIN_BATCH_ACCEPTED:
        raise HTTPException(status.HTTP_409_CONFLICT, {
            "error": "not_enough_photos",
            "detail": f"need {MIN_BATCH_ACCEPTED} accepted photos, have {len(accepted)}"})

    try:
        built = _build(session)
        template = store.resubmit_enrolment(session_id, built.template)
    except batch.BatchInconsistent as exc:
        # The remaining photos no longer agree with each other. Approving that is
        # a registrar's call, so it goes to the queue rather than being forced.
        review = store.raise_review(session_id, session.person_id, "inconsistent_batch",
                                    exc.evidence())
        raise _needs_review("inconsistent_batch", str(exc), review) from exc
    except ValueError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, {
            "error": "cannot_rebuild_template", "detail": str(exc)}) from exc

    warnings = []
    if built.dropped:
        warnings.append(f"{len(built.dropped)} photo(s) excluded as inconsistent")
    return {"session_id": session_id, "person_id": session.person_id,
            "template_id": template.id, "state": "submitted",
            "photos_used": len(built.kept),
            "dropped_photo_indices": [i + 1 for i in built.dropped],
            "warnings": warnings}


# ---------------------------------------------------------------- batch actions
@router.post("/enrolments/{session_id}/revoke")
def revoke_enrolment(session_id: str,
                     principal: Principal = Depends(require_roles(*ENROLMENT_ROLES))):
    """Revoke the template a batch produced, keeping the batch as history."""
    store = get_store()
    session = store.get_session(session_id)
    if session is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, {"error": "session_not_found"})

    templates = store.templates_for_session(session_id)
    active = [t for t in templates if t.status == "active"]
    if not templates:
        raise HTTPException(status.HTTP_409_CONFLICT, {
            "error": "no_template",
            "detail": "this batch never produced a template - there is nothing to revoke"})
    if not active:
        raise HTTPException(status.HTTP_409_CONFLICT, {
            "error": "already_revoked",
            "detail": "this batch's template is already " + templates[0].status})

    revoked = []
    for template in active:
        store.revoke_template(template.id)
        revoked.append(template.id)
    return {"session_id": session_id, "revoked": revoked, "template_status": "revoked"}


@router.delete("/enrolments/{session_id}")
def delete_enrolment(session_id: str,
                     principal: Principal = Depends(require_roles(*ENROLMENT_ROLES))):
    """Delete a batch and its photos, revoking any template it still owns.

    A batch is not a person: deleting it never removes the person record. If the
    batch is what put the person at the gate, that template is revoked first so
    the deletion cannot quietly leave a working face on the gallery.
    """
    store = get_store()
    session = store.get_session(session_id)
    if session is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, {"error": "session_not_found"})

    revoked = []
    for template in store.templates_for_session(session_id):
        if template.status == "active":
            store.revoke_template(template.id)
            revoked.append(template.id)

    for sample in session.samples:
        if sample.asset_key:
            image_store.remove(sample.asset_key)

    store.delete_session(session_id)
    return {"session_id": session_id, "deleted": True, "revoked": revoked}


@router.post("/enrolments/{session_id}/retake", status_code=status.HTTP_201_CREATED)
def retake_enrolment(session_id: str,
                     principal: Principal = Depends(require_roles(*ENROLMENT_ROLES))):
    """Open a fresh batch for the same person and consent.

    The old batch is left untouched: it is the evidence for the template that is
    already live, and "retake" means capture again, not rewrite what happened.
    """
    store = get_store()
    session = store.get_session(session_id)
    if session is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, {"error": "session_not_found"})
    person = store.get_person(session.person_id)
    if person is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, {"error": "person_not_found"})

    try:
        opened = store.open_enrolment(person.id, session.consent_id,
                                      officer_id=principal.person_id)
    except ValueError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, {
            "error": "cannot_retake", "detail": str(exc)}) from exc

    return {
        **_session_body(opened.id, opened),
        "full_name": person.full_name,
        "max_photos": MAX_BATCH_SAMPLES,
        "required_coverage": [req.describe() for req in batch.REQUIREMENTS],
        "guidance": GUIDANCE,
    }
