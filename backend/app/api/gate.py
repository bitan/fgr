"""Gatekeeper phone endpoints.

The gate at the door is often operated by one person with a phone, not a fixed
kiosk. This router is the whole of that flow:

    POST /v1/gate/scan                 frame(s) -> decision + person to display
    POST /v1/gate/scans/{id}/decision  the gatekeeper's allow/refuse, recorded
    GET  /v1/gate/info                 policy, PAD status, reason codes

The decision itself is not reimplemented here. Analysis, quality, PAD, the
head-turn challenge, matching and `policy.decide` are exactly the path
`/v1/verify/frame` uses. What this adds is the *display* block - a name is
useless to the policy but necessary to the person holding the phone - and the
final human decision, which is attributed and written to the audit chain.

The scan route is gatekeeper-only. Enrolment officers and students cannot read
names from it.
"""

from __future__ import annotations

import logging
import time
import uuid

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from pydantic import BaseModel, Field

from ..api.security import Principal, require_roles
from ..config import settings
from ..domain.policy import Decision, Outcome, decide
from ..services import vision_service
from ..store import get_store, roster
from .admin import OVERRIDE_REASONS
from .vision import (FrameRejected, analyse_frame, current_policy, guidance_for,
                     read_frame)

log = logging.getLogger(__name__)

router = APIRouter(prefix="/v1/gate", tags=["gate"])

GATE_ROLES = ("gatekeeper", "security_admin")

_FRAME_GUIDANCE = {
    "no_face": "Centre the person's face in the frame and try again",
    "ambiguous_frame": "Two faces are too close in size - ask others to step out of frame",
    "not_an_image": "The camera sent something that is not an image",
    "empty_frame": "The capture was empty - try again",
    "frame_too_large": "The frame is too large - lower the camera resolution",
    "undecodable_image": "The frame could not be read - try again",
}

_REASON_GUIDANCE = {
    "ok": "Face matches an enrolled person",
    "liveness_unavailable": "Liveness is not measured on this gate - a supervisor must decide",
    "liveness_failed": "Presentation attack suspected - this looks like a photo or a screen",
    "below_threshold": "No enrolled person is close enough to this face",
    "ambiguous_match": "Two enrolled people are this close - check a photo ID",
    "no_match": "This face is not enrolled at this gate",
}


def _person_card(store, person_id: str) -> dict | None:
    person = store.get_person(person_id)
    if person is None:
        return None
    identifiers = store.identifiers_for(person_id)
    primary = next((i for i in identifiers if i["type"] in {"student_no", "staff_no"}), None)
    # The name and number are the biometric store's; the year and department
    # are the registrar's register. A person with no register row (staff, a
    # visitor, a student enrolled before the register existed) simply has no
    # year to show - it is not an error.
    student = (roster.by_number(primary["value"])
               if primary and primary["type"] == "student_no" else None)
    return {
        "person_id": person.id,
        "full_name": person.full_name,
        "reference": primary["value"] if primary else None,
        "reference_type": primary["type"] if primary else None,
        "person_type": person.person_type,
        "status": person.status,
        "department": student["department"] if student else None,
        "year_of_study": student["year_of_study"] if student else None,
    }


async def _analyse_upload(upload: UploadFile, field: str):
    """Read + analyse one upload, mapping refusals to an operator-facing error."""
    try:
        data = await read_frame(upload)
        return analyse_frame(data)
    except FrameRejected as exc:
        raise HTTPException(
            exc.status_code,
            {"error": exc.code, "detail": exc.detail,
             "guidance": _FRAME_GUIDANCE.get(exc.code, "Try the capture again"),
             "field": field},
        ) from exc
    except vision_service.VisionUnavailable as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE,
                            {"error": "vision_unavailable", "detail": str(exc)}) from exc


def _guidance(outcome: Outcome, challenge: dict | None) -> str:
    if outcome.reason.value == "challenge_failed":
        return (challenge or {}).get("detail") or "Head-turn check failed - try again"
    if outcome.reason.value == "poor_quality":
        return "The frame is not usable - hold still, face the camera and try again"
    return _REASON_GUIDANCE.get(outcome.reason.value, "Look at the screen")


def _quality_block(quality, analysis) -> dict:
    measured = analysis.quality
    return {
        "accepted": quality.accepted,
        "score": round(quality.score, 4),
        "reasons": list(quality.reasons),
        "skipped": list(quality.skipped),
        "measured": {
            "face_pixels": measured.get("face_pixels"),
            "blur_variance": round(float(measured.get("blur_variance", 0.0)), 2),
            "yaw_deg": round(float(measured.get("yaw_deg", 0.0)), 2),
            "brightness": round(float(measured.get("brightness", 0.0)), 2),
            "det_score": round(float(analysis.detection.score), 4),
        },
    }


@router.get("/info")
def gate_info(principal: Principal = Depends(require_roles(*GATE_ROLES))):
    """Everything the phone needs to draw the screen before the first scan."""
    return {
        "policy": {
            "threshold": settings.default_threshold,
            "margin": settings.default_margin,
            "pad_threshold": settings.default_pad_threshold,
            "require_active_challenge": settings.require_active_challenge,
        },
        "liveness": vision_service.liveness_status(),
        "challenge": {
            "required": settings.require_active_challenge,
            "min_yaw_delta_deg": settings.challenge_min_yaw_deg,
            "instruction": "Turn your head slowly to one side",
        },
        "device_default": "gate-1",
        "reasons": OVERRIDE_REASONS,
        "gatekeeper": principal.person_id,
    }


@router.post("/scan")
async def scan_face(
    file: UploadFile = File(..., description="frame with the face centred"),
    challenge_file: UploadFile | None = File(
        None, description="second frame after the requested head turn"),
    device_id: str = Form("gate-1"),
    event_uuid: str | None = Form(None),
    principal: Principal = Depends(require_roles(*GATE_ROLES)),
):
    """One scan, one decision, plus the identity a gatekeeper needs to see.

    The response is written for a human at a door: `decision` and `reason` are
    the policy's answer, `person` is who the gallery matched (only for allow and
    review - a denied face is not attributed), and `guidance` is the sentence to
    show. An unmeasured PAD score yields `review`, never `allow`.
    """
    started = time.perf_counter()
    first = await _analyse_upload(file, "frame")

    second = None
    if challenge_file is not None:
        second = await _analyse_upload(challenge_file, "challenge_frame")
    elif settings.require_active_challenge:
        # No event is recorded: a scan without the turn was never a decision,
        # it was an incomplete capture. The page retries immediately.
        raise HTTPException(
            422,
            {"error": "challenge_required",
             "detail": "the active head-turn frame is required by this gate's policy",
             "guidance": "Turn your head slowly when the prompt appears, then scan again",
             "field": "challenge_frame"},
        )

    challenge = None
    challenge_passed = None
    if second is not None:
        from vision.challenge import head_turn
        result = head_turn(
            first.quality, second.quality, first.embedding, second.embedding,
            min_yaw_delta=settings.challenge_min_yaw_deg,
            min_similarity=settings.challenge_min_similarity,
        )
        challenge = result.as_dict()
        challenge_passed = result.passed

    quality = vision_service.to_quality_report(first.quality)
    # An unusable frame is not "0.57 good": the gate sees a hard fail so a
    # blurred, turned or dark face cannot average its way past min_quality.
    gate_score = quality.score if quality.accepted else 0.0

    liveness_score, liveness_source = vision_service.measure_liveness(first)
    if second is not None:
        second_score, second_source = vision_service.measure_liveness(second)
        # A spoof anywhere in the sequence fails the sequence.
        if second_score is not None and (liveness_score is None or second_score < liveness_score):
            liveness_score, liveness_source = second_score, second_source

    store = get_store()
    candidates = store.search(first.embedding.tolist(), top_k=5)
    outcome = decide(current_policy(), candidates, gate_score, liveness_score, challenge_passed)
    latency_ms = int((time.perf_counter() - started) * 1000)
    log.info(
        "gate scan device=%s decision=%s reason=%s quality=%s accepted=%s reasons=%s "
        "measured=%s challenge=%s",
        device_id, outcome.decision.value, outcome.reason.value,
        round(quality.score, 4), quality.accepted, list(quality.reasons),
        _quality_block(quality, first)["measured"], challenge_passed,
    )

    try:
        event = store.record_event(
            event_uuid=event_uuid or str(uuid.uuid4()),
            person_id=outcome.person_id if outcome.decision in {Decision.ALLOW, Decision.REVIEW} else None,
            decision=outcome.decision.value,
            reason=outcome.reason.value,
            score=outcome.score,
            offline=False,
            device_id=device_id,
            latency_ms=latency_ms,
        )
    except ValueError as exc:            # unregistered device, reused idempotency key
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            {"error": "event_not_recorded", "detail": str(exc)}) from exc

    # The policy withholds an identity when liveness was not measured, because an
    # unattributed deny cannot confirm an enrolment. A gatekeeper still has to
    # compare the face in front of them against *someone*, so the closest match
    # is displayed for this one reason - and only when it clears the match
    # threshold. The event itself keeps `person_id = null`.
    display_id = outcome.person_id
    display_score = outcome.score
    if (display_id is None and outcome.reason.value == "liveness_unavailable"
            and candidates):
        best = max(candidates, key=lambda candidate: candidate.score)
        if best.score >= current_policy().threshold:
            display_id, display_score = best.person_id, best.score

    person = None
    if display_id and outcome.decision in {Decision.ALLOW, Decision.REVIEW}:
        person = _person_card(store, display_id)
        if person is not None and outcome.person_id is None:
            person["match_score"] = round(display_score, 4)
            person["identified"] = False

    return {
        "decision": outcome.decision.value,
        "reason": outcome.reason.value,
        "person": person,
        "score": outcome.score,
        "runner_up": outcome.runner_up,
        "margin": outcome.margin,
        "event_id": event.id,
        "latency_ms": latency_ms,
        "quality": _quality_block(quality, first),
        "liveness": {"score": liveness_score, "source": liveness_source,
                     "pad_threshold": settings.default_pad_threshold},
        "challenge": challenge,
        "guidance": _guidance(outcome, challenge),
        "model": getattr(vision_service.get_pipeline(), "marker", "unknown"),
    }


class GateDecisionRequest(BaseModel):
    action: str = Field(..., pattern="^(allow|reject)$")
    # Only needed when the gatekeeper overrides the model, but a refusal note is
    # welcome too: it is what answers "why was she stopped" later.
    reason_code: str | None = None
    note: str | None = Field(None, max_length=500)


@router.post("/scans/{event_id}/decision")
def record_decision(event_id: str, payload: GateDecisionRequest,
                    principal: Principal = Depends(require_roles(*GATE_ROLES))):
    """Record the gatekeeper's final allow/refuse against a scan.

    * Confirming the model's answer is an audit entry, not an override.
    * Allowing when the model did not (`review`/`deny`) is an override and needs
      one of the registered reason codes - the same table the admin endpoint
      uses, so the audit trail has one vocabulary.
    * Refusing is always allowed: the gate stays shut, which is the safe default.
    """
    store = get_store()
    event = store.get_event(event_id)
    if event is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, {"error": "event_not_found"})

    note = (payload.note or "").strip() or None

    if payload.action == "reject":
        store.record_gate_decision(event_id, principal.person_id, "gate.rejected", note)
        return {"event_id": event_id, "action": "reject", "recorded": True,
                "override": False, "actor": principal.person_id,
                "model_decision": event.decision}

    if event.decision == Decision.ALLOW.value:
        store.record_gate_decision(event_id, principal.person_id, "gate.confirmed", note)
        return {"event_id": event_id, "action": "allow", "recorded": True,
                "override": False, "actor": principal.person_id,
                "model_decision": event.decision}

    reason = OVERRIDE_REASONS.get(payload.reason_code or "")
    if reason is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, {
            "error": "override_reason_required",
            "detail": "allowing a face the model did not clear requires a reason_code",
            "allowed": sorted(OVERRIDE_REASONS)})
    if reason["requires_note"] and note is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, {
            "error": "note_required",
            "detail": f"reason {payload.reason_code} requires a note"})

    try:
        store.add_override(event_id, principal.person_id, payload.reason_code, note)
    except ValueError as exc:
        detail = str(exc)
        code = (status.HTTP_404_NOT_FOUND if detail == "event not found"
                else status.HTTP_409_CONFLICT if "already has an override" in detail
                else status.HTTP_400_BAD_REQUEST)
        raise HTTPException(code, {"error": "override_not_recorded",
                                    "detail": detail}) from exc

    store.record_gate_decision(event_id, principal.person_id, "gate.overridden",
                               f"{payload.reason_code}:{note or ''}")
    return {"event_id": event_id, "action": "allow", "recorded": True,
            "override": True, "reason_code": payload.reason_code,
            "actor": principal.person_id, "model_decision": event.decision}
