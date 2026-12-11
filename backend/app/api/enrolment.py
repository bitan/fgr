"""Enrolment endpoints (Figure 6 in the architecture document)."""

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from ..api.security import Principal, current_principal
from ..config import settings
from ..services.enrolment_service import EnrolmentService
from ..store import get_store
from ..store.records import Sample

router = APIRouter(prefix="/v1", tags=["enrolment"])
service = EnrolmentService()

MIN_ACCEPTED_SAMPLES = 3
MAX_ACCEPTED_SAMPLES = 5


class StartRequest(BaseModel):
    consent_policy_code: str = Field(..., description="e.g. enrolment-v1")
    purpose: str = Field("enrolment")


class StartResponse(BaseModel):
    session_id: str
    consent_id: str
    guidance: list[str]


class SampleRequest(BaseModel):
    asset_key: str
    face_count: int = 1
    face_pixels: int = 200
    blur_variance: float = 200.0
    yaw_deg: float = 0.0
    pitch_deg: float = 0.0
    brightness: float = 128.0
    occlusion: float = 0.0
    embedding: list[float] | None = Field(None, min_length=512, max_length=512)


class SampleResponse(BaseModel):
    accepted: bool
    score: float
    reasons: list[str]
    accepted_total: int


@router.post("/enrolments", response_model=StartResponse, status_code=status.HTTP_201_CREATED)
def start_enrolment(payload: StartRequest, principal: Principal = Depends(current_principal)):
    """Consent first. There is no enrolment without a signed, versioned consent."""
    store = get_store()
    try:
        consent = store.record_consent(principal.person_id, payload.consent_policy_code, payload.purpose)
        session = store.open_enrolment(principal.person_id, consent.id)
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc

    return StartResponse(
        session_id=session.id,
        consent_id=consent.id,
        guidance=["Remove glasses glare", "Face the camera, eyes open", "Even lighting",
                  "No hat or covering over the face", "Hold still until the ring completes"],
    )


@router.post("/enrolments/{session_id}/samples", response_model=SampleResponse)
def add_sample(session_id: str, payload: SampleRequest,
               principal: Principal = Depends(current_principal)):
    report = service.assess_capture(
        face_count=payload.face_count, face_pixels=payload.face_pixels,
        blur_variance=payload.blur_variance, yaw_deg=payload.yaw_deg,
        pitch_deg=payload.pitch_deg, brightness=payload.brightness,
        occlusion=payload.occlusion,
    )

    total = service.accepted_count(session_id)
    if report.accepted and payload.embedding is not None:
        if total >= MAX_ACCEPTED_SAMPLES:
            return SampleResponse(accepted=False, score=report.score,
                                  reasons=["enough_samples"], accepted_total=total)
        total = service.remember(session_id, payload.embedding)

    store = get_store()
    # The real record, not a stand-in namespace: both repositories read named
    # fields, and a duck-typed object only satisfies whichever one you tested.
    store.add_sample(session_id, Sample(
        index=total or 1,
        quality={
            "score": report.score,
            "reasons": list(report.reasons),
            "blur_variance": payload.blur_variance,
            "yaw_deg": payload.yaw_deg,
            "pitch_deg": payload.pitch_deg,
            "brightness": payload.brightness,
            "occlusion": payload.occlusion,
            "byte_size": 1,
        },
        asset_key=payload.asset_key,
        accepted=report.accepted,
        embedding=payload.embedding if report.accepted else None,
    ))

    return SampleResponse(accepted=report.accepted, score=report.score,
                          reasons=list(report.reasons), accepted_total=total)


@router.post("/enrolments/{session_id}/submit")
def submit_enrolment(session_id: str, principal: Principal = Depends(current_principal)):
    stored = service.accepted_count(session_id)
    if stored < MIN_ACCEPTED_SAMPLES:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"need {MIN_ACCEPTED_SAMPLES} accepted samples, have {stored}",
        )

    embedding = service.average(session_id)
    store = get_store()
    duplicates = service.duplicate_check(store.search(embedding, top_k=3))

    template = store.submit_enrolment(session_id, embedding)
    service.forget(session_id)

    return {
        "session_id": session_id,
        "template_id": template.id,
        "state": "submitted",
        "duplicate_check": duplicates,
        "note": "raw samples are purged 30 days after enrolment (db/schema.sql)",
    }


@router.get("/me/biometrics")
def my_biometrics(principal: Principal = Depends(current_principal)):
    """What is stored about me, under which consent, with which retention.

    Served from whichever repository is configured, so a data-subject access
    request is answered from the same place the gate reads.
    """
    store = get_store()
    return {
        "person_id": principal.person_id,
        "active_templates": store.active_templates(principal.person_id),
        "consents": store.list_consents(principal.person_id),
        "raw_images_retention_days": 30,
    }


@router.delete("/me/biometrics")
def withdraw(principal: Principal = Depends(current_principal)):
    """Withdrawal is self-service and takes effect immediately on matching."""
    store = get_store()
    revoked = store.withdraw_consent(principal.person_id, "gate_verification")
    store.withdraw_consent(principal.person_id, "enrolment")
    return {"withdrawn": True, "templates_revoked": revoked,
            "note": "raw images purge within 30 days; template removed immediately"}
