"""Health endpoints.

/healthz answers "is the process alive" - the load balancer ejects on this.
/readyz answers "can it serve a decision" - database reachable, model version
configured, policy loaded. Readiness is what /readyz means in diagrams
2 and 4: a node that is up but cannot reach the database must not take traffic.
"""

from fastapi import APIRouter, HTTPException

from ..config import settings
from ..services import vision_service
from ..store import MODEL_VERSION, get_store, store_health

router = APIRouter(tags=["health"])


@router.get("/healthz")
def healthz():
    return {"status": "ok", "env": settings.app_env}


@router.get("/readyz")
def readyz():
    try:
        detail = store_health()
    except Exception as exc:  # noqa: BLE001 - readiness must report, not raise
        raise HTTPException(503, f"store not ready: {exc}") from exc
    # The recogniser is reported, not required: the kiosk path (embeddings from
    # the gate) does not need local model weights, only the frame path does.
    vision = vision_service.pipeline_status()
    degraded = [] if vision.get("ready") else ["frame path (models not loaded)"]
    # An empty database starts cleanly but cannot record a consent or a
    # template, so it is not ready to take traffic either.
    if detail.get("seeded") is False:
        degraded.append("missing reference data (apply db/seed.sql)")

    return {
        "status": "ready" if not degraded else "ready (degraded)",
        "degraded": degraded,
        "vision": vision,
        "model_version": MODEL_VERSION,
        "policy": {
            "threshold": settings.default_threshold,
            "margin": settings.default_margin,
            "pad_threshold": settings.default_pad_threshold,
            "require_active_challenge": settings.require_active_challenge,
        },
        **detail,
    }


@router.get("/version")
def version():
    store = get_store()
    return {"api": "0.1.0", "store": store.name, "model": MODEL_VERSION,
            "embedding_dim": settings.embedding_dim}
