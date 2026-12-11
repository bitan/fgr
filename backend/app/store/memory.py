"""In-memory repository.

Same interface as the PostgreSQL repository, no database. It exists so the
API, the tests and the demo all run on a laptop, and so the decision path can
be exercised without infrastructure. Vectors are normalised on insert, so the
similarity search is a plain dot product, exactly like cosine distance in
pgvector.
"""

import math
import uuid
from datetime import datetime, timezone

from ..domain.audit import AuditChain, AuditEntry
from ..domain.policy import Candidate
from .records import Consent, Event, Person, Review, Sample, Session, Template, utcnow

__all__ = ["MemoryRepository", "get_repo", "reset_repo", "normalise", "dot",
           "Person", "Template", "Consent", "Sample", "Session", "Event", "Review"]


def normalise(vector: list[float]) -> list[float]:
    norm = math.sqrt(sum(v * v for v in vector))
    if norm == 0:
        raise ValueError("embedding has zero norm")
    return [v / norm for v in vector]


def dot(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b))


class MemoryRepository:
    name = "memory"

    def __init__(self, model_version: str = "arcface-w600k-r50@1.0.0"):
        self.model_version = model_version
        self.persons: dict[str, Person] = {}
        # (id_type, id_value) -> person_id, mirroring person_identifier's unique
        # key. A student number has to resolve to one person, not to the last
        # one imported.
        self.identifiers: dict[tuple[str, str], str] = {}
        self.templates: dict[str, Template] = {}
        self.consents: dict[str, Consent] = {}
        self.sessions: dict[str, Session] = {}
        self.events: dict[str, Event] = {}
        self.event_uuids: set[str] = set()
        self.overrides: dict[str, dict] = {}
        self.reviews: dict[str, Review] = {}
        self.audit = AuditChain()

    # ---------------- people ----------------
    def create_person(self, full_name: str, person_type: str = "student",
                      identifiers: dict[str, str] | None = None) -> Person:
        for id_type, id_value in (identifiers or {}).items():
            if (id_type, id_value) in self.identifiers:
                raise ValueError(f"{id_type} {id_value} already belongs to another person")
        person = Person(id=str(uuid.uuid4()), full_name=full_name, person_type=person_type)
        self.persons[person.id] = person
        for id_type, id_value in (identifiers or {}).items():
            self.identifiers[(id_type, id_value)] = person.id
        self.audit.append("person.created", "person", person.id, detail_json=full_name)
        return person

    def get_person(self, person_id: str) -> Person | None:
        return self.persons.get(person_id)

    def find_person_by_identifier(self, id_type: str, id_value: str) -> Person | None:
        person_id = self.identifiers.get((id_type, id_value))
        return self.persons.get(person_id) if person_id else None

    def identifiers_for(self, person_id: str) -> list[dict]:
        """Every identifier attached to one person, primary types first."""
        return [{"type": id_type, "value": id_value}
                for (id_type, id_value), owner in self.identifiers.items()
                if owner == person_id]

    def search_people(self, query: str | None = None, limit: int = 50) -> list[dict]:
        """Name or identifier lookup for the enrolment console."""
        needle = (query or "").strip().lower()
        by_person: dict[str, list[dict]] = {}
        for (id_type, id_value), person_id in self.identifiers.items():
            by_person.setdefault(person_id, []).append({"type": id_type, "value": id_value})

        found = []
        for person in self.persons.values():
            identifiers = by_person.get(person.id, [])
            if needle and needle not in person.full_name.lower() and not any(
                    needle in i["value"].lower() for i in identifiers):
                continue
            found.append({"person_id": person.id, "full_name": person.full_name,
                          "person_type": person.person_type, "status": person.status,
                          "identifiers": identifiers})
        return found[:limit]

    # ---------------- consent ----------------
    def record_consent(self, person_id: str, policy_code: str, purpose: str,
                       method: str = "portal", granted_by: str | None = None,
                       evidence_ref: str | None = None) -> Consent:
        consent = Consent(id=str(uuid.uuid4()), person_id=person_id,
                          policy_code=policy_code, purpose=purpose, granted_at=utcnow(),
                          method=method, granted_by=granted_by, evidence_ref=evidence_ref)
        self.consents[consent.id] = consent
        self.audit.append("consent.granted", "consent", consent.id,
                          detail_json=f"{policy_code}:{purpose}:{method}")
        return consent

    def withdraw_consent(self, person_id: str, purpose: str) -> int:
        revoked = 0
        for consent in self.consents.values():
            if consent.person_id == person_id and consent.purpose == purpose and consent.withdrawn_at is None:
                consent.withdrawn_at = utcnow()
                self.audit.append("consent.withdrawn", "consent", consent.id, detail_json=purpose)
        if purpose in {"enrolment", "gate_verification"}:
            for template in self.templates.values():
                if template.person_id == person_id and template.status == "active":
                    template.status = "revoked"
                    revoked += 1
                    self.audit.append("template.revoked", "face_template", template.id)
        return revoked

    # ---------------- enrolment ----------------
    def open_enrolment(self, person_id: str, consent_id: str,
                       officer_id: str | None = None) -> Session:
        consent = self.consents.get(consent_id)
        if consent is None or consent.withdrawn_at is not None:
            raise ValueError("enrolment requires an active consent record")
        if consent.person_id != person_id:
            raise ValueError("consent belongs to another person")
        session = Session(id=str(uuid.uuid4()), person_id=person_id, consent_id=consent_id,
                          officer_id=officer_id)
        self.sessions[session.id] = session
        self.audit.append("enrolment.opened", "enrolment_session", session.id,
                          detail_json=f"officer={officer_id}" if officer_id else None)
        return session

    def get_session(self, session_id: str) -> Session | None:
        return self.sessions.get(session_id)

    def list_sessions(self, limit: int = 100, state: str | None = None) -> list[Session]:
        found = [s for s in self.sessions.values() if state is None or s.state == state]
        found.sort(key=lambda s: s.opened_at, reverse=True)
        return found[:limit]

    def delete_session(self, session_id: str) -> Session:
        session = self.sessions.get(session_id)
        if session is None:
            raise ValueError("enrolment session not found")
        self.sessions.pop(session_id)
        self.reviews = {k: v for k, v in self.reviews.items() if v.session_id != session_id}
        self.audit.append("enrolment.deleted", "enrolment_session", session_id)
        return session

    def add_sample(self, session_id: str, sample: Sample) -> Session:
        session = self.sessions[session_id]
        if session.state != "open":
            raise ValueError(f"session is {session.state}")
        sample.id = sample.id or str(uuid.uuid4())
        session.samples.append(sample)
        return session

    def submit_enrolment(self, session_id: str, embedding: list[float]) -> Template:
        session = self.sessions[session_id]
        accepted = [s for s in session.samples if s.accepted]
        if len(accepted) < 3:
            raise ValueError("at least 3 accepted samples are required")
        for template in self.templates.values():
            if (template.person_id == session.person_id
                    and template.model_version == self.model_version
                    and template.status == "active"):
                template.status = "retired"
        template = Template(
            id=str(uuid.uuid4()),
            person_id=session.person_id,
            model_version=self.model_version,
            embedding=normalise(embedding),
            source_session_id=session.id,
        )
        self.templates[template.id] = template
        session.state = "submitted"
        self.audit.append("enrolment.submitted", "enrolment_session", session.id,
                          detail_json=f"samples={len(accepted)}")
        return template

    # ---------------- review queue ----------------
    def raise_review(self, session_id: str, person_id: str, reason: str,
                     detail: dict) -> Review:
        """Queue a batch for a human, or refresh the evidence if it is queued.

        The unique open index in db/schema.sql has one meaning: re-submitting a
        batch that is already waiting must update what the reviewer will read,
        not pile up identical tickets.
        """
        for review in self.reviews.values():
            if (review.session_id == session_id and review.reason == reason
                    and review.state == "open"):
                review.detail = detail
                return review
        review = Review(id=str(uuid.uuid4()), session_id=session_id, person_id=person_id,
                        reason=reason, detail=detail)
        self.reviews[review.id] = review
        self.audit.append("enrolment.review_raised", "enrolment_review", review.id,
                          detail_json=reason)
        return review

    def get_review(self, review_id: str) -> Review | None:
        return self.reviews.get(review_id)

    def open_review_for(self, session_id: str) -> Review | None:
        for review in self.reviews.values():
            if review.session_id == session_id and review.state == "open":
                return review
        return None

    def list_reviews(self, state: str | None = "open", limit: int = 50) -> list[Review]:
        found = [r for r in self.reviews.values() if state is None or r.state == state]
        found.sort(key=lambda r: r.raised_at, reverse=True)
        return found[:limit]

    def decide_review(self, review_id: str, reviewer_id: str, approve: bool,
                      note: str | None = None) -> Review:
        """Close a review. The caller has already applied the consequence."""
        review = self.reviews.get(review_id)
        if review is None:
            raise ValueError("review not found")
        if review.state != "open":
            raise ValueError(f"review is already {review.state}")
        review.state = "approved" if approve else "rejected"
        review.decided_at = utcnow()
        review.reviewer_id = reviewer_id
        review.decision_note = note
        self.audit.append("enrolment.reviewed", "enrolment_review", review.id,
                          detail_json=f"{review.state}:{reviewer_id}")
        return review

    def close_session(self, session_id: str, state: str,
                      note: str | None = None) -> None:
        session = self.sessions.get(session_id)
        if session is None:
            raise ValueError("enrolment session not found")
        session.state = state
        session.decision_note = note
        self.audit.append("enrolment.closed", "enrolment_session", session_id,
                          detail_json=state)

    def revoke_template(self, template_id: str) -> None:
        template = self.templates.get(template_id)
        if template is None:
            raise ValueError("template not found")
        template.status = "revoked"
        self.audit.append("template.revoked", "face_template", template_id)

    def templates_for_session(self, session_id: str) -> list[Template]:
        found = [t for t in self.templates.values() if t.source_session_id == session_id]
        return sorted(found, key=lambda t: t.id)

    # ---------------- correcting an enrolled batch ----------------
    def get_sample(self, sample_id: str) -> dict | None:
        for session in self.sessions.values():
            for sample in session.samples:
                if sample.id == sample_id:
                    return {"id": sample.id, "session_id": session.id,
                            "index": sample.index, "asset_id": None,
                            "asset_key": sample.asset_key, "accepted": sample.accepted,
                            "session_state": session.state}
        return None

    def delete_sample(self, sample_id: str) -> dict:
        found = self.get_sample(sample_id)
        if found is None:
            raise ValueError("sample not found")
        if found["session_state"] not in {"open", "submitted"}:
            raise ValueError(f"session is {found['session_state']}")
        session = self.sessions[found["session_id"]]
        session.samples = [s for s in session.samples if s.id != sample_id]
        self.audit.append("enrolment.photo_removed", "enrolment_session", session.id,
                          detail_json=f"photo={found['index']}")
        return found

    def resubmit_enrolment(self, session_id: str, embedding: list[float]) -> Template:
        session = self.sessions[session_id]
        if session.state != "submitted":
            raise ValueError(
                f"session is {session.state}; only an enrolled batch can be resubmitted")
        accepted = [s for s in session.samples if s.accepted]
        if len(accepted) < 3:
            raise ValueError("at least 3 accepted samples are required")

        previous = [t for t in self.templates.values()
                    if t.source_session_id == session_id and t.status == "active"]
        if not previous:
            raise ValueError("this batch has no active template - start a new enrolment")

        normalised = normalise(embedding)
        # Checked before anything is revoked: resubmitting twice with nothing
        # changed must fail loudly, not leave the person with no template.
        if any(t.embedding == normalised for t in previous):
            raise ValueError("this batch already builds that template - remove a "
                             "photo before resubmitting")

        for old in previous:
            old.status = "revoked"
            self.audit.append("template.revoked", "face_template", old.id,
                              detail_json="resubmitted")

        template = Template(id=str(uuid.uuid4()), person_id=session.person_id,
                            model_version=self.model_version, embedding=normalised,
                            source_session_id=session.id)
        self.templates[template.id] = template
        self.audit.append("enrolment.resubmitted", "enrolment_session", session.id,
                          detail_json=f"samples={len(accepted)}")
        return template

    # ---------------- matching ----------------
    def search(self, embedding: list[float], top_k: int = 5) -> list[Candidate]:
        probe = normalise(embedding)
        scored = [
            Candidate(person_id=t.person_id, score=dot(probe, t.embedding))
            for t in self.templates.values()
            if t.status == "active"
        ]
        scored.sort(key=lambda c: c.score, reverse=True)
        return scored[:top_k]

    # ---------------- events ----------------
    def record_event(self, event_uuid: str, person_id: str | None, decision: str,
                     reason: str, score: float | None, offline: bool,
                     device_id: str | None = None, latency_ms: int | None = None) -> Event:
        if event_uuid in self.event_uuids:
            raise ValueError("duplicate event_uuid - idempotency key already used")
        event = Event(id=str(uuid.uuid4()), event_uuid=event_uuid, person_id=person_id,
                      decision=decision, reason=reason, score=score, offline=offline,
                      occurred_at=utcnow())
        self.events[event.id] = event
        self.event_uuids.add(event_uuid)
        self.audit.append("verification.decision", "verification_event", event.id,
                          detail_json=f"{decision}:{reason}")
        return event

    def add_override(self, event_id: str, actor_id: str, reason_code: str,
                     note: str | None = None) -> None:
        """One override per event, as gate_override.event_id UNIQUE requires."""
        if event_id not in self.events:
            raise ValueError("event not found")
        if event_id in self.overrides:
            raise ValueError("this event already has an override")
        self.overrides[event_id] = {"actor_id": actor_id, "reason_code": reason_code,
                                    "note": note}
        self.audit.append("override.created", "verification_event", event_id,
                          detail_json=f"{reason_code}:{actor_id}")

    def list_events(self, limit: int = 100) -> list[Event]:
        return sorted(self.events.values(), key=lambda e: e.occurred_at, reverse=True)[:limit]

    def get_event(self, event_id: str) -> Event | None:
        return self.events.get(event_id)

    def record_gate_decision(self, event_id: str, actor_id: str, event_type: str,
                             note: str | None = None) -> None:
        """The gatekeeper's final allow/refuse, on the audit chain.

        Not a verification event: the model already produced one, and rewriting
        it would erase what the model actually decided. This is an append-only
        human action attached to that event.
        """
        if event_id not in self.events:
            raise ValueError("event not found")
        self.audit.append(event_type, "verification_event", event_id,
                          detail_json=f"{actor_id}:{note or ''}")

    # ---------------- subject access ----------------
    def active_templates(self, person_id: str) -> list[dict]:
        return [{"id": t.id, "model_version": t.model_version}
                for t in self.templates.values()
                if t.person_id == person_id and t.status == "active"]

    def list_consents(self, person_id: str) -> list[dict]:
        return [{"policy": c.policy_code, "purpose": c.purpose,
                 "withdrawn_at": c.withdrawn_at}
                for c in self.consents.values() if c.person_id == person_id]

    def audit_entries(self) -> list[AuditEntry]:
        return list(self.audit.entries)

    def recent_audit(self, limit: int = 50) -> list[dict]:
        """Audit tail for the console's live pane, newest first."""
        rows = self.audit.entries[-limit:]
        return [{
            "sequence_no": e.sequence_no,
            "event_type": e.event_type,
            "entity_table": e.entity_table,
            "entity_id": e.entity_id,
            "occurred_at": e.occurred_at.isoformat(),
            # Memory keeps the detail as the string it was handed, not JSON.
            "detail": e.detail_json,
        } for e in reversed(rows)]


_repo: MemoryRepository | None = None


def get_repo() -> MemoryRepository:
    global _repo
    if _repo is None:
        _repo = MemoryRepository()
    return _repo


def reset_repo() -> MemoryRepository:
    global _repo
    _repo = MemoryRepository()
    return _repo
