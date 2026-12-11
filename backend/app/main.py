"""FaceGate API.

Demo mode (FACEGATE_STORE=memory, the default) runs with no database:
    uvicorn app.main:app --reload

PostgreSQL mode needs db/schema.sql applied and DATABASE_URL set.
"""

import logging
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from .api import admin, admin_enrolment, enrolment, gate, health, roster, verify, vision
from .config import settings

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("facegate")


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings.validate()
    log.info("facegate starting env=%s store=%s threshold=%.3f margin=%.3f",
             settings.app_env, settings.store, settings.default_threshold, settings.default_margin)
    yield
    log.info("facegate stopping")


app = FastAPI(
    title="FaceGate API",
    version="0.1.0",
    description="University gate identity verification: enrolment, verification, audit.",
    lifespan=lifespan,
)

app.include_router(health.router)
app.include_router(verify.router)
app.include_router(enrolment.router)
app.include_router(roster.router)
app.include_router(admin.router)
app.include_router(admin_enrolment.router)
app.include_router(vision.router)
app.include_router(gate.router)

# The enrolment console: plain HTML/CSS/JS, same origin as the API it calls. It
# is unauthenticated by design - it holds no data, and every byte it renders has
# to come from an endpoint that checks the officer's identity.
app.mount("/console", StaticFiles(directory=Path(__file__).resolve().parent / "web",
                                  html=True), name="console")
# The gatekeeper app: the phone camera, served from the same origin so the page
# can call the API without CORS and the camera sits under the page's own
# Permissions-Policy. Installable (manifest + service worker).
app.mount("/gate", StaticFiles(directory=Path(__file__).resolve().parent / "web" / "gate",
                               html=True), name="gate")


def body_limit(path: str) -> int:
    """The body cap for a route.

    A batch enrolment request carries 20-30 photos by design, so it gets its own
    ceiling; everything else keeps the ordinary one. Raising the global cap
    instead would hand every unauthenticated endpoint a 64 MB upload slot.
    """
    if path.startswith("/v1/admin/enrolments/") and path.endswith("/photos"):
        return settings.max_batch_bytes
    # A gate scan carries two frames (neutral + head turn), each with its own
    # 8 MB ceiling; the ordinary single-request cap would reject a legal scan.
    if path == "/v1/gate/scan":
        return settings.max_request_bytes * 2
    return settings.max_request_bytes


@app.middleware("http")
async def request_context(request: Request, call_next):
    """Request id, body size cap and security headers (controls C7, C16, C18)."""
    request_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
    length = request.headers.get("content-length")
    if length and int(length) > body_limit(request.url.path):
        return JSONResponse({"detail": "payload too large"}, status_code=413,
                            headers={"X-Request-ID": request_id})

    started = time.perf_counter()
    response = await call_next(request)
    elapsed_ms = int((time.perf_counter() - started) * 1000)

    response.headers["X-Request-ID"] = request_id
    response.headers["X-Response-Time-ms"] = str(elapsed_ms)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "camera=(self), microphone=()"
    # Explicit rather than left to default-src: the console previews the photos it
    # is about to upload from blob: URLs, and nothing else needs to load script,
    # style or data from anywhere.
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self'; style-src 'self'; "
        "img-src 'self' blob: data:; connect-src 'self'; "
        "worker-src 'self'; manifest-src 'self'; "
        "frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
    if settings.app_env != "dev":
        response.headers["Strict-Transport-Security"] = "max-age=63072000; includeSubDomains; preload"

    if response.status_code >= 500:
        log.error("rid=%s %s %s -> %s in %sms", request_id, request.method,
                  request.url.path, response.status_code, elapsed_ms)
    return response


# Alias kept so `uvicorn app.main:api` also works in someone else's tooling.
api = app
