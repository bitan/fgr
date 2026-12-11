"""Admin and gatekeeper endpoints.

The override endpoint is the one a gatekeeper uses when a student has no ID.
It requires a reason code, is written to the audit chain, and cannot be edited
afterwards - which is what makes the appeal process believable.
"""

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from ..api.security import Principal, current_principal, require_roles
from ..store import get_store

router = APIRouter(prefix="/v1/admin", tags=["admin"])

# Who may watch the live pane. Wider than /audit on purpose: an enrolment officer
# needs to see their own batch land and to notice a template being revoked, and
# this feed carries no hashes, so it grants no ability to rewrite anything.
LIVE_ROLES = ("registrar", "security_admin", "enrolment_officer", "auditor")

OVERRIDE_REASONS = {
    "forgot_id": {"label": "Student forgot their ID", "requires_note": False},
    "camera_fault": {"label": "Gate camera or network fault", "requires_note": False},
    "liveness_false_reject": {"label": "Liveness rejected a genuine attempt", "requires_note": True},
    "appeal_granted": {"label": "Appeal granted by registrar", "requires_note": True},
}


class OverrideRequest(BaseModel):
    event_id: str
    reason_code: str = Field(..., description="one of: " + ", ".join(OVERRIDE_REASONS))
    note: str | None = None


@router.get("/reasons")
def reasons(principal: Principal = Depends(current_principal)):
    return OVERRIDE_REASONS


@router.get("/events")
def events(limit: int = 50,
           principal: Principal = Depends(require_roles("security_admin", "auditor", "gatekeeper"))):
    return {"events": get_store().list_events(limit=limit)}


@router.post("/overrides", status_code=status.HTTP_201_CREATED)
def override(payload: OverrideRequest,
             principal: Principal = Depends(require_roles("gatekeeper", "security_admin"))):
    reason = OVERRIDE_REASONS.get(payload.reason_code)
    if reason is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "unknown reason code")
    if reason["requires_note"] and not payload.note:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "this reason requires a note")

    store = get_store()
    try:
        store.add_override(payload.event_id, principal.person_id, payload.reason_code,
                           payload.note)
    except ValueError as exc:
        # Unknown event, unknown reason, or an event that already carries an
        # override - all of them the caller's problem, not the server's.
        detail = str(exc)
        code = status.HTTP_404_NOT_FOUND if detail == "event not found" \
            else status.HTTP_409_CONFLICT if "already has an override" in detail \
            else status.HTTP_400_BAD_REQUEST
        raise HTTPException(code, detail) from exc

    return {"event_id": payload.event_id, "reason_code": payload.reason_code,
            "actor": principal.person_id, "recorded": True}


@router.get("/live")
def live(limit: int = 40,
         principal: Principal = Depends(require_roles(*LIVE_ROLES))):
    """The tail of the audit chain, newest first, for the console's live pane."""
    return {"entries": get_store().recent_audit(limit=limit)}


@router.get("/audit")
def audit(limit: int = 100,
          principal: Principal = Depends(require_roles("auditor", "security_admin"))):
    store = get_store()
    if store.name == "memory":
        intact, broken_at = store.audit.verify()
        entries = [{
            "sequence_no": e.sequence_no,
            "event_type": e.event_type,
            "entity_table": e.entity_table,
            "entity_id": e.entity_id,
            "occurred_at": e.occurred_at.isoformat(),
            "record_hash": e.record_hash,
        } for e in store.audit_entries()[-limit:]]
    else:
        intact, broken_at = store.verify_audit_chain()
        entries = store.audit_entries(limit=limit)

    return {"chain_intact": intact, "first_broken_sequence": broken_at, "entries": entries}
