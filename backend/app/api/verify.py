"""Verification endpoint (Figure 5 in the architecture document).

Order matters: cheap checks first, model search last, and a decision is only
attached to an identity when the answer is allow or review. A denied attempt
records that a face was seen, not who it probably was - that is a deliberate
privacy choice, and it also stops an attacker confirming enrolment by
measuring the score.
"""

import time
import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from ..api.security import Principal, current_principal
from ..config import settings
from ..domain.policy import Policy, decide
from ..store import get_store

router = APIRouter(prefix="/v1", tags=["verify"])


class VerifyRequest(BaseModel):
    embedding: list[float] = Field(..., min_length=512, max_length=512,
                                   description="512-d ArcFace embedding, L2 normalised or raw")
    quality: float = Field(1.0, ge=0, le=1)
    # Defaulting to 1.0 would mean "no liveness score = assumed live", which is
    # how a system ends up admitting a photograph. Absent means unmeasured, and
    # an unmeasured score cannot produce an allow.
    liveness: float | None = Field(None, ge=0, le=1)
    challenge_passed: bool | None = None
    event_uuid: str | None = Field(None, description="idempotency key from the device")
    device_id: str | None = None
    offline: bool = False


class VerifyResponse(BaseModel):
    decision: str
    reason: str
    liveness_score: float | None = None
    person_id: str | None = None
    score: float | None = None
    runner_up: float | None = None
    margin: float | None = None
    event_id: str | None = None
    latency_ms: int


@router.post("/verify", response_model=VerifyResponse)
def verify(payload: VerifyRequest, principal: Principal = Depends(current_principal)):
    store = get_store()
    policy = Policy(
        threshold=settings.default_threshold,
        margin=settings.default_margin,
        pad_threshold=settings.default_pad_threshold,
        require_active_challenge=settings.require_active_challenge,
        min_quality=settings.min_quality,
    )

    started = time.perf_counter()
    candidates = store.search(payload.embedding, top_k=5)
    outcome = decide(policy, candidates, payload.quality, payload.liveness, payload.challenge_passed)
    latency_ms = int((time.perf_counter() - started) * 1000)

    try:
        event = store.record_event(
            event_uuid=payload.event_uuid or str(uuid.uuid4()),
            person_id=outcome.person_id if outcome.decision.value in {"allow", "review"} else None,
            decision=outcome.decision.value,
            reason=outcome.reason.value,
            score=outcome.score,
            offline=payload.offline,
            device_id=payload.device_id,
            latency_ms=latency_ms,
        )
    except ValueError as exc:            # unknown device, reused idempotency key
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            {"error": "event_not_recorded", "detail": str(exc)}) from exc

    return VerifyResponse(
        decision=outcome.decision.value,
        reason=outcome.reason.value,
        liveness_score=payload.liveness,
        person_id=outcome.person_id if outcome.allowed else None,
        score=outcome.score,
        runner_up=outcome.runner_up,
        margin=outcome.margin,
        event_id=event.id,
        latency_ms=latency_ms,
    )
