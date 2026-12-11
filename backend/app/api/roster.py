"""Enrolment-register lookups for the desk.

Two things the officer does at the desk, both served here:

  * types a name (or part of one) and picks the student from the register;
  * reads the number off a student card and lets the register fill the name in.

The register is read-only from this router. ``person_id`` is filled by the
enrolment endpoints once a batch is submitted, so nothing here can create a
student or reassign a number.
"""

from fastapi import APIRouter, Depends, HTTPException, status

from ..api.security import Principal, require_roles
from ..store import roster

router = APIRouter(prefix="/v1/admin/roster", tags=["enrolment"])

# The desk reads names to enrol people; the auditor reads the same list as
# part of reconciling who is enrolled. Nobody else needs it.
ROSTER_ROLES = ("registrar", "security_admin", "enrolment_officer", "auditor")


@router.get("")
def read_roster(q: str = "", student_no: str | None = None, limit: int = 8,
                principal: Principal = Depends(require_roles(*ROSTER_ROLES))):
    """Search by name, or resolve one student number exactly.

    An empty ``q`` returns nothing rather than the whole register: the desk's
    search box calls this on every keystroke, and a two-letter query should not
    stream a campus.
    """
    if student_no:
        student = roster.by_number(student_no)
        if student is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, {
                "error": "student_not_found",
                "detail": f"no student with number {student_no}",
            })
        return {"students": [student]}

    return {"students": roster.search(q, limit=limit)}
