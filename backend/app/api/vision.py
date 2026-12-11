"""Frame endpoints - the path a real gate device uses.

The JSON endpoint `/v1/verify` takes an embedding, which is right for the
kiosk-to-server design (the frame never leaves the gate). These endpoints take
the frame itself, for the demo, for benchmarking and for the fallback design
where a thin client posts a JPEG.

A frame is analysed once: detect, align, measure quality, embed. The decision
is the same pure function the JSON path uses, so the two cannot drift.
"""

from __future__ import annotations

import time
import uuid

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status

from ..api.security import Principal, current_principal
from ..config import settings
from ..domain.policy import Policy, decide
from ..services import image_store, vision_service
from ..store import get_store
from ..store.records import Sample

router = APIRouter(prefix="/v1", tags=["vision"])

MAX_FRAME_BYTES = 8 * 1024 * 1024


class FrameRejected(Exception):
    def __init__(self, status_code: int, code: str, detail: str):
        super().__init__(detail)
        self.status_code, self.code, self.detail = status_code, code, detail


def current_policy() -> Policy:
    """The operating point, in one place, for every frame path."""
    return Policy(
        threshold=settings.default_threshold,
        margin=settings.default_margin,
        pad_threshold=settings.default_pad_threshold,
        require_active_challenge=settings.require_active_challenge,
        min_quality=settings.min_quality,
    )



async def _read_frame(upload: UploadFile) -> bytes:
    if upload.content_type and not upload.content_type.startswith("image/"):
        raise FrameRejected(415, "not_an_image", f"expected image/*, got {upload.content_type}")
    data = await upload.read()
    if not data:
        raise FrameRejected(400, "empty_frame", "the uploaded frame is empty")
    if len(data) > MAX_FRAME_BYTES:
        raise FrameRejected(413, "frame_too_large", f"frame exceeds {MAX_FRAME_BYTES} bytes")
    return data


def _analyse(data: bytes):
    """Run the pipeline, translating its refusals into HTTP-ish errors."""
    from vision.pipeline import AmbiguousFrame, NoFaceDetected

    pipeline = vision_service.get_pipeline()
    try:
        return pipeline.analyse_bytes(data)
    except NoFaceDetected as exc:
        raise FrameRejected(422, "no_face", "no face found; centre your face in the frame") from exc
    except AmbiguousFrame as exc:
        raise FrameRejected(409, "ambiguous_frame", str(exc)) from exc
    except ValueError as exc:             # undecodable image
        raise FrameRejected(400, "undecodable_image", str(exc)) from exc


def _raise(rejected: FrameRejected) -> None:
    raise HTTPException(rejected.status_code, {"error": rejected.code, "detail": rejected.detail})


@router.post("/verify/frame")
async def verify_frame(
    file: UploadFile = File(..., description="JPEG/PNG frame from the gate camera"),
    challenge_passed: bool | None = Form(None),
    device_id: str | None = Form(None),
    event_uuid: str | None = Form(None),
    offline: bool = Form(False),
    principal: Principal = Depends(current_principal),
):
    """Verify one frame and return the gate decision."""
    started = time.perf_counter()
    try:
        data = await _read_frame(file)
    except FrameRejected as exc:
        _raise(exc)

    try:
        analysis = _analyse(data)
    except vision_service.VisionUnavailable as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE,
                            {"error": "vision_unavailable", "detail": str(exc)}) from exc
    except FrameRejected as exc:
        _raise(exc)

    quality = vision_service.to_quality_report(analysis.quality)
    # PAD needs the frame, not just the embedding: measure_liveness falls back to
    # resolve_liveness() when no model is configured, which is the "unmeasured"
    # state the policy routes to review.
    liveness_score, liveness_source = vision_service.measure_liveness(analysis)

    # A frame that failed a capture check is not "0.57 good", it is unusable.
    # The fractional score is kept for the dashboard, but the gate must see a
    # hard fail: otherwise a frame with a blurred, turned, dark face averages
    # past min_quality and is admitted.
    gate_score = quality.score if quality.accepted else 0.0

    store = get_store()
    candidates = store.search(analysis.embedding.tolist(), top_k=5)
    outcome = decide(current_policy(), candidates, gate_score, liveness_score, challenge_passed)
    latency_ms = int((time.perf_counter() - started) * 1000)

    try:
        event = store.record_event(
            event_uuid=event_uuid or str(uuid.uuid4()),
            person_id=outcome.person_id if outcome.decision.value in {"allow", "review"} else None,
            decision=outcome.decision.value,
            reason=outcome.reason.value,
            score=outcome.score,
            offline=offline,
            device_id=device_id,
            latency_ms=latency_ms,
        )
    except ValueError as exc:            # unregistered device, reused idempotency key
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            {"error": "event_not_recorded", "detail": str(exc)}) from exc

    return {
        "decision": outcome.decision.value,
        "reason": outcome.reason.value,
        "person_id": outcome.person_id if outcome.allowed else None,
        "score": outcome.score,
        "runner_up": outcome.runner_up,
        "margin": outcome.margin,
        "event_id": event.id,
        "latency_ms": latency_ms,
        "quality": {
            "accepted": quality.accepted,
            "score": round(quality.score, 4),
            "reasons": list(quality.reasons),
            "skipped": list(quality.skipped),
            "measured": {
                "face_pixels": analysis.quality.get("face_pixels"),
                "blur_variance": round(float(analysis.quality.get("blur_variance", 0.0)), 2),
                "yaw_deg": round(float(analysis.quality.get("yaw_deg", 0.0)), 2),
                "pitch_deg": round(float(analysis.quality.get("pitch_deg", 0.0)), 2),
                "brightness": round(float(analysis.quality.get("brightness", 0.0)), 2),
                "det_score": round(float(analysis.detection.score), 4),
            },
        },
        "liveness": {"score": liveness_score, "source": liveness_source},
        "model": analysis_model_marker(),
    }


def analysis_model_marker() -> str:
    pipeline = vision_service.get_pipeline()
    return getattr(pipeline, "marker", "unknown")


# Public names for the other routers that analyse frames. Batch enrolment runs the
# same decode, analysis and error mapping, so the two paths cannot drift apart.
analyse_frame = _analyse
read_frame = _read_frame
raise_rejected = _raise


@router.post("/enrolments/{session_id}/samples/frame", status_code=status.HTTP_201_CREATED)
async def add_frame_sample(
    session_id: str,
    file: UploadFile = File(...),
    principal: Principal = Depends(current_principal),
):
    """Capture one enrolment sample straight from a frame.

    The sample is only kept when the captured frame passes the quality gate, so
    a bad capture never pollutes the gallery - it is rejected while the student
    is still standing there, not discovered at the gate three weeks later.
    """
    from ..api import enrolment

    # The same per-process session service the JSON endpoints use: accepted
    # samples are held against the session, so a second instance would silently
    # lose them.
    MAX_ACCEPTED_SAMPLES = enrolment.MAX_ACCEPTED_SAMPLES
    service = enrolment.service
    try:
        data = await _read_frame(file)
    except FrameRejected as exc:
        _raise(exc)

    try:
        analysis = _analyse(data)
    except vision_service.VisionUnavailable as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE,
                            {"error": "vision_unavailable", "detail": str(exc)}) from exc
    except FrameRejected as exc:
        _raise(exc)

    q = analysis.quality
    report = service.assess_capture(
        face_count=int(q.get("face_count", 1)),
        face_pixels=int(q.get("face_pixels", 0)),
        blur_variance=float(q.get("blur_variance", 0.0)),
        yaw_deg=float(q.get("yaw_deg", 0.0)),
        pitch_deg=float(q.get("pitch_deg", 0.0)),
        brightness=float(q.get("brightness", 0.0)),
        occlusion=q.get("occlusion"),
    )

    total = service.accepted_count(session_id)
    accepted = report.accepted
    if accepted and total >= MAX_ACCEPTED_SAMPLES:
        accepted, total = False, total
        report.reasons.append("enough_samples")
    elif accepted:
        total = service.remember(session_id, analysis.embedding.tolist())

    store = get_store()
    key = f"enrolment/{session_id}/{uuid.uuid4().hex}.jpg"
    store.add_sample(session_id, Sample(
        index=max(total, 1),
        quality={
            "score": report.score,
            "reasons": list(report.reasons),
            "blur_variance": q.get("blur_variance"),
            "yaw_deg": q.get("yaw_deg"),
            "pitch_deg": q.get("pitch_deg"),
            "brightness": q.get("brightness"),
            "occlusion": q.get("occlusion"),
            "byte_size": len(data),
        },
        # One key per capture: a rejected frame must not collide with the
        # sample that follows it.
        asset_key=key,
        accepted=accepted,
        embedding=[float(v) for v in analysis.embedding.tolist()] if accepted else None,
    ))
    image_store.save(key, data)

    return {
        "accepted": accepted,
        "score": round(report.score, 4),
        "reasons": list(report.reasons),
        "skipped": list(report.skipped),
        "accepted_total": total,
        "guidance": guidance_for(report),
    }


def guidance_for(report) -> str:
    """One short instruction for the person in front of the camera."""
    if report.accepted:
        return "Good capture - hold still for the next one"
    # These strings are the reason codes from domain.quality.assess(); a
    # mismatch here silently sends every failure to the fallback message.
    if "blur" in report.reasons:
        return "Hold still and keep the camera steady"
    if "face_too_small" in report.reasons:
        return "Move closer to the camera"
    if "too_dark" in report.reasons or "too_bright" in report.reasons:
        return "Lighting is uneven - avoid standing against a bright window"
    if "yaw" in report.reasons or "pitch" in report.reasons:
        return "Look straight at the camera"
    if "face_count" in report.reasons:
        return "Make sure only one person is in the frame"
    return "Please try again"


@router.get("/vision/info")
def vision_info(principal: Principal = Depends(current_principal)):
    """Operational view of the recogniser: what is loaded, what it will decide."""
    status_info = vision_service.pipeline_status()
    return {
        "pipeline": status_info,
        "det_size": list(settings.det_size),
        "threshold": settings.default_threshold,
        "margin": settings.default_margin,
        "pad_threshold": settings.default_pad_threshold,
        "require_active_challenge": settings.require_active_challenge,
        "embedding_dim": settings.embedding_dim,
        "liveness_mode": settings.liveness_mode,
        "liveness": vision_service.liveness_status(),
    }
