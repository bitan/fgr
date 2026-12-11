"""Record types shared by every repository.

The in-memory and PostgreSQL implementations must return the same shapes,
otherwise the API layer starts guessing what it was handed - which is exactly
how a dict-key lookup ends up as a TypeError in production.
"""

from dataclasses import dataclass, field
from datetime import datetime, timezone


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class Person:
    id: str
    full_name: str
    person_type: str = "student"
    status: str = "active"


@dataclass
class Template:
    id: str
    person_id: str
    model_version: str
    embedding: list[float] = field(default_factory=list)
    status: str = "active"
    # The batch this vector was built from. The console uses it to revoke or
    # rebuild a template from the batch row rather than from an audit event.
    source_session_id: str | None = None


@dataclass
class Consent:
    id: str
    person_id: str
    policy_code: str
    purpose: str
    granted_at: datetime = field(default_factory=utcnow)
    withdrawn_at: datetime | None = None
    # How the consent was obtained and who took it down. An officer enrolling a
    # student from paper records is asserting a consent the student signed, so
    # that assertion has to be attributable - mirroring consent.method,
    # granted_by and evidence_ref in db/schema.sql.
    method: str = "portal"
    granted_by: str | None = None
    evidence_ref: str | None = None


@dataclass
class Sample:
    index: int
    quality: dict
    asset_key: str
    accepted: bool
    embedding: list[float] | None = None
    # Assigned by the store. The console names one photo by this when an officer
    # removes it from a batch that is already enrolled.
    id: str | None = None


@dataclass
class Session:
    id: str
    person_id: str
    consent_id: str
    state: str = "open"
    samples: list[Sample] = field(default_factory=list)
    opened_at: datetime = field(default_factory=utcnow)
    # The officer who ran the session, when it was not self-service. The subject
    # of the enrolment is always person_id, never the caller.
    officer_id: str | None = None
    # Why the session ended the way it did: the registrar's ruling on a flagged
    # batch, or the reason a reviewer threw it away.
    decision_note: str | None = None


@dataclass
class Review:
    """A batch the pipeline would not sign off, waiting for a human.

    ``detail`` is the evidence snapshot taken when the batch was refused: the
    scores that made the model hesitate. It is carried verbatim because the
    photos behind it purge after 30 days and the reviewer still has to be able
    to answer "why was this approved" months later.
    """

    id: str
    session_id: str
    person_id: str
    reason: str
    state: str = "open"
    detail: dict = field(default_factory=dict)
    raised_at: datetime = field(default_factory=utcnow)
    decided_at: datetime | None = None
    reviewer_id: str | None = None
    decision_note: str | None = None


@dataclass
class Event:
    id: str
    event_uuid: str
    person_id: str | None
    decision: str
    reason: str
    score: float | None
    offline: bool
    occurred_at: datetime = field(default_factory=utcnow)
