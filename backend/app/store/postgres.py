"""PostgreSQL repository.

Implements the same surface as MemoryRepository against db/schema.sql. Sync
SQLAlchemy on purpose: at gate volumes (3 requests/second measured peak, 50
designed) a threadpool and a connection pool are simpler than async, and the
endpoints stay ordinary functions.

The audit hash chain is owned by the fn_audit_chain() trigger, so this layer
writes empty prev_hash/record_hash values and the database fills them in. An
application bug must never be able to write a plausible-looking chain.

Reference data (consent policies, keys, model versions, the decision policy,
override reasons, gate 1) lives in db/seed.sql. Every INSERT ... SELECT that
resolves a foreign key from that data checks its row count, so a missing seed
row fails loudly instead of silently dropping a template.
"""

import hashlib
import json
import os
import pathlib
import uuid
from datetime import datetime, timezone

from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from ..domain.policy import Candidate
from .records import Consent, Event, Person, Review, Sample, Session, Template

DEFAULT_DEVICE = os.getenv("FACEGATE_DEFAULT_DEVICE", "gate-1")

# The chain's prev_hash and record_hash are filled by the trg_audit_chain trigger;
# the empty strings are placeholders it overwrites. Shared so a caller that has to
# write several rows in one transaction can append to the chain inside it.
_AUDIT_INSERT = """
    INSERT INTO audit_record
        (event_type, entity_table, entity_id, occurred_at, prev_hash, record_hash, detail)
    VALUES (:event, :table, :entity, :when, '', '', CAST(:detail AS jsonb))
"""

# backend/app/store/postgres.py -> repository root -> db/seed.sql
SEED_SQL = str(pathlib.Path(__file__).resolve().parents[3] / "db" / "seed.sql")

# Tables that hold operational data. Reference tables (consent_policy,
# crypto_key, model_version, decision_policy, override_reason, role, device,
# gate, site) survive a reset, which is what tests and demos want.
#
# Every table that references one of these is listed too, so the TRUNCATE needs
# no CASCADE: CASCADE would follow the foreign keys the other way and empty the
# reference tables as well (consent points at consent_policy, face_template at
# crypto_key, verification_event at decision_policy).
# Tables emptied by reset(), in delete order: children before the rows they
# point at. Everything the API can produce is here; the tables that only hold
# configuration (consent_policy, crypto_key, model_version, override_reason,
# role, site, gate, device, metric_definition, notification_template) are not.
#
# decision_policy and device_assignment are the two that hold data and name an
# account, so they are emptied too and restored from db/seed.sql.
OPERATIONAL_TABLES = (
    "gate_override", "incident_event", "incident", "notification",
    "data_subject_request", "model_deployment", "edge_gallery",
    "enrolment_review", "enrolment_sample", "image_asset", "face_template",
    "enrolment_session",
    # Decisions before the policy and the person they point at: verification_event
    # references decision_policy, person, device and sync_batch, and leaving it
    # behind made the first reset after any event fail on a foreign key.
    "verification_event",
    "consent", "refresh_token", "user_role", "person_identifier",
    "person_contact", "user_account", "person", "sync_batch",
    "decision_policy", "device_assignment", "audit_record",
)


def vector_literal(vector: list[float]) -> str:
    """pgvector input literal: psycopg cannot bind a list to a vector."""
    return "[" + ",".join(f"{x:.6f}" for x in vector) + "]"


def parse_vector(value: str | None) -> list[float] | None:
    """Read a vector back as floats. No pgvector adapter is registered, so a
    read returns pgvector's text form: '[0.1,0.2,...]'."""
    if not value:
        return None
    return [float(part) for part in value.strip().lstrip("[").rstrip("]").split(",") if part]


def template_digest(person_id: str, session_id: str, vec: str) -> str:
    """Integrity value for a stored template (face_template.template_sha256).

    Covers who the vector belongs to as well as the vector itself, so
    re-enrolling the same face produces a distinct value while an edited
    embedding is still detectable by recomputing this from the row.
    """
    return hashlib.sha256(f"{person_id}|{session_id}|{vec}".encode("utf-8")).hexdigest()


class PostgresRepository:
    name = "postgres"

    def __init__(self, database_url: str, model_version: str, echo: bool = False,
                 seed_sql: str = SEED_SQL):
        self.engine = create_engine(database_url, pool_pre_ping=True, pool_size=5,
                                    max_overflow=5, future=True, echo=echo)
        self.session_factory = sessionmaker(bind=self.engine, expire_on_commit=False)
        self.model_version = model_version
        self.seed_sql = seed_sql

    # ---------------- plumbing ----------------
    def _run(self, sql: str, **params) -> int:
        """Execute and commit, returning the number of affected rows."""
        with self.session_factory() as session:
            result = session.execute(text(sql), params)
            affected = result.rowcount
            session.commit()
            return affected

    def _one(self, sql: str, **params):
        with self.session_factory() as session:
            return session.execute(text(sql), params).first()

    def _one_write(self, sql: str, **params):
        """Like _one, but for a statement that must take effect (RETURNING)."""
        with self.session_factory() as session:
            row = session.execute(text(sql), params).first()
            session.commit()
            return row

    def _all(self, sql: str, **params):
        with self.session_factory() as session:
            return session.execute(text(sql), params).fetchall()

    def health(self) -> dict:
        row = self._one(
            """SELECT current_setting('server_version') AS version,
                      (SELECT count(*) FROM information_schema.tables
                        WHERE table_schema = 'public') AS tables,
                      (SELECT count(*) FROM consent_policy WHERE effective_to IS NULL) AS consent_policies,
                      (SELECT count(*) FROM model_version) AS models,
                      (SELECT count(*) FROM decision_policy WHERE effective_to IS NULL) AS policies,
                      (SELECT count(*) FROM crypto_key WHERE status = 'active') AS keys,
                      (SELECT count(*) FROM override_reason WHERE active) AS reasons"""
        )
        counts = {
            "consent_policies": int(row.consent_policies),
            "models": int(row.models),
            "decision_policies": int(row.policies),
            "active_keys": int(row.keys),
            "override_reasons": int(row.reasons),
        }
        missing = [name for name, count in counts.items() if count == 0]
        return {
            "server_version": row.version,
            "tables": int(row.tables),
            "reference_data": counts,
            "seeded": not missing,
            "missing_reference": missing,
        }

    def reset(self) -> None:
        """Empty the operational tables and re-apply db/seed.sql.

        For tests and demos, not for production: it throws away every person,
        consent, template, event and audit record. Afterwards the store holds
        exactly what a fresh installation holds - reference data and nothing
        else - which is what makes a test independent of the one before it.

        DELETE rather than TRUNCATE: the audit ledger's append-only trigger is
        disabled for the duration of the transaction that empties it, and the
        whole reset stays cheap (TRUNCATE re-creates a file per table and index,
        which costs seconds on a container backed by a Windows filesystem).
        Disabling the trigger is safe here because ALTER TABLE takes an
        exclusive lock: no other session can write to the ledger until this
        transaction commits, and a rollback restores the trigger as well.
        """
        # One round trip: a gate and a database on opposite sides of a network
        # pay for every statement separately, and there are two dozen here.
        script = "\n".join([
            "BEGIN;",
            "ALTER TABLE audit_record DISABLE TRIGGER trg_audit_no_update;",
            *[f"DELETE FROM {table};" for table in OPERATIONAL_TABLES],
            "ALTER TABLE audit_record ENABLE TRIGGER trg_audit_no_update;",
            "COMMIT;",
        ])
        with self.engine.connect() as connection:
            connection.execution_options(isolation_level="AUTOCOMMIT")
            connection.exec_driver_sql(script)
        self.apply_seed()

    def apply_seed(self) -> None:
        """Apply db/seed.sql (idempotent: every statement upserts)."""
        seed = pathlib.Path(self.seed_sql)
        if not seed.is_file():
            return
        with self.engine.connect() as connection:
            connection.execution_options(isolation_level="AUTOCOMMIT")
            connection.exec_driver_sql(seed.read_text(encoding="utf-8"))

    def _audit(self, event_type: str, entity_table: str, entity_id: str | None,
               detail: str | dict | None = None, session=None) -> None:
        """Append to the chain, in its own transaction unless one is supplied."""
        params = dict(
            event=event_type, table=entity_table, entity=entity_id,
            when=datetime.now(timezone.utc),
            detail=json.dumps(detail) if detail is not None else None,
        )
        if session is not None:
            session.execute(text(_AUDIT_INSERT), params)
            return
        self._run(_AUDIT_INSERT, **params)

    def _person_exists(self, person_id: str) -> bool:
        return self._one("SELECT 1 AS ok FROM person WHERE id = :id", id=person_id) is not None

    def _require_person(self, person_id: str) -> None:
        if not self._person_exists(person_id):
            raise ValueError(f"unknown person: {person_id} (people come from the registrar sync)")

    def _account_for(self, person_id: str) -> str:
        """Map an IdP subject to a local user_account row.

        The identity provider is the source of truth for people; the local
        account exists so overrides can name an actor. Just-in-time provisioning
        uses a reserved .invalid address - it is a placeholder, not a mailbox.
        """
        self._require_person(person_id)
        row = self._one("SELECT id FROM user_account WHERE person_id = :p "
                        "ORDER BY created_at LIMIT 1", p=person_id)
        if row is not None:
            return str(row.id)
        row = self._one_write(
            """INSERT INTO user_account (person_id, email) VALUES (:p, :email)
               ON CONFLICT (email) DO UPDATE SET person_id = EXCLUDED.person_id
               RETURNING id""",
            p=person_id, email=f"principal-{person_id}@principals.invalid")
        return str(row.id)

    # ---------------- people ----------------
    def create_person(self, full_name: str, person_type: str = "student",
                      identifiers: dict[str, str] | None = None) -> Person:
        person_id = str(uuid.uuid4())
        self._run("INSERT INTO person (id, full_name, person_type) VALUES (:id, :name, :type)",
                  id=person_id, name=full_name, type=person_type)
        for id_type, id_value in (identifiers or {}).items():
            self._run(
                """INSERT INTO person_identifier (id, person_id, id_type, id_value,
                                                   is_primary)
                   VALUES (:id, :person, :type, :value, true)""",
                id=str(uuid.uuid4()), person=person_id, type=id_type, value=id_value)
        self._audit("person.created", "person", person_id, full_name)
        return Person(id=person_id, full_name=full_name, person_type=person_type)

    def find_person_by_identifier(self, id_type: str, id_value: str) -> Person | None:
        row = self._one(
            """SELECT p.id, p.full_name, p.person_type, p.status
               FROM person p JOIN person_identifier i ON i.person_id = p.id
               WHERE i.id_type = :type AND i.id_value = :value""",
            type=id_type, value=id_value)
        if row is None:
            return None
        return Person(id=str(row.id), full_name=row.full_name,
                      person_type=row.person_type, status=row.status)

    def search_people(self, query: str | None = None, limit: int = 50) -> list[dict]:
        """Name or identifier lookup for the enrolment console."""
        needle = (query or "").strip()
        rows = self._all(
            """SELECT p.id, p.full_name, p.person_type, p.status,
                      COALESCE(jsonb_agg(jsonb_build_object('type', i.id_type,
                                                            'value', i.id_value))
                               FILTER (WHERE i.id IS NOT NULL), '[]'::jsonb) AS identifiers
               FROM person p
               LEFT JOIN person_identifier i ON i.person_id = p.id
               WHERE :needle = ''
                  OR p.full_name ILIKE '%' || :needle || '%'
                  OR EXISTS (SELECT 1 FROM person_identifier x
                             WHERE x.person_id = p.id
                               AND x.id_value ILIKE '%' || :needle || '%')
               GROUP BY p.id, p.full_name, p.person_type, p.status
               ORDER BY p.full_name
               LIMIT :limit""",
            needle=needle, limit=limit)
        return [{"person_id": str(r.id), "full_name": r.full_name,
                 "person_type": r.person_type, "status": r.status,
                 "identifiers": list(r.identifiers)} for r in rows]

    def get_person(self, person_id: str) -> Person | None:
        row = self._one("SELECT id, full_name, person_type, status FROM person WHERE id = :id",
                        id=person_id)
        if row is None:
            return None
        return Person(id=str(row.id), full_name=row.full_name,
                      person_type=row.person_type, status=row.status)

    def identifiers_for(self, person_id: str) -> list[dict]:
        rows = self._all(
            """SELECT id_type, id_value FROM person_identifier
               WHERE person_id = :person ORDER BY is_primary DESC, id_type""",
            person=person_id)
        return [{"type": r.id_type, "value": r.id_value} for r in rows]

    # ---------------- consent ----------------
    def record_consent(self, person_id: str, policy_code: str, purpose: str,
                       method: str = "portal", granted_by: str | None = None,
                       evidence_ref: str | None = None):
        self._require_person(person_id)
        policy = self._one(
            """SELECT id, version FROM consent_policy
               WHERE code = :code AND purpose = :purpose AND effective_to IS NULL
               ORDER BY version DESC LIMIT 1""",
            code=policy_code, purpose=purpose)
        if policy is None:
            raise ValueError(f"no active consent policy {policy_code}/{purpose}")

        # One row per (person, policy). Re-consenting after a withdrawal
        # restores the row rather than hiding the earlier withdrawal in a new
        # one; granted_at then reflects the latest grant.
        existing = self._one(
            """SELECT id, granted_at, withdrawn_at FROM consent
               WHERE person_id = :person AND consent_policy_id = :policy""",
            person=person_id, policy=policy.id)
        if existing is not None and existing.withdrawn_at is None:
            return Consent(id=str(existing.id), person_id=person_id, policy_code=policy_code,
                           purpose=purpose, granted_at=existing.granted_at)

        if existing is not None:
            consent_id = str(existing.id)
            granted_at = self._one_write(
                """UPDATE consent SET withdrawn_at = NULL, granted_at = now()
                   WHERE id = :id RETURNING granted_at""",
                id=consent_id).granted_at
        else:
            consent_id = str(uuid.uuid4())
            self._run(
                """INSERT INTO consent (id, person_id, consent_policy_id, method,
                                         granted_by, evidence_ref)
                   VALUES (:id, :person, :policy, :method, :granted_by, :evidence)""",
                id=consent_id, person=person_id, policy=policy.id, method=method,
                granted_by=self._account_for(granted_by) if granted_by else None,
                evidence=evidence_ref)
            granted_at = datetime.now(timezone.utc)

        self._audit("consent.granted", "consent", consent_id, f"{policy_code}:{purpose}")
        return Consent(id=consent_id, person_id=person_id, policy_code=policy_code,
                       purpose=purpose, granted_at=granted_at)

    def withdraw_consent(self, person_id: str, purpose: str) -> int:
        # fn_withdraw_consent writes, so it must be executed on a committing
        # session: reading its return value through _one would roll it back.
        row = self._one_write(
            "SELECT fn_withdraw_consent(CAST(:person AS uuid), :purpose) AS revoked",
            person=person_id, purpose=purpose)
        revoked = int(row.revoked) if row else 0
        self._audit("consent.withdrawn", "person", person_id, purpose)
        return revoked

    # ---------------- enrolment ----------------
    def open_enrolment(self, person_id: str, consent_id: str,
                       officer_id: str | None = None):
        row = self._one(
            """SELECT id, withdrawn_at FROM consent
               WHERE id = :id AND person_id = :person""",
            id=consent_id, person=person_id)
        if row is None:
            raise ValueError("consent not found for this person")
        if row.withdrawn_at is not None:
            raise ValueError("consent has been withdrawn")
        session_id = str(uuid.uuid4())
        self._run(
            """INSERT INTO enrolment_session (id, person_id, consent_id, officer_id)
               VALUES (:id, :person, :consent, :officer)""",
            id=session_id, person=person_id, consent=consent_id,
            officer=self._account_for(officer_id) if officer_id else None)
        self._audit("enrolment.opened", "enrolment_session", session_id,
                    f"officer={officer_id}" if officer_id else None)
        return Session(id=session_id, person_id=person_id, consent_id=consent_id,
                       officer_id=officer_id)

    def get_session(self, session_id: str):
        """The session with its samples, including the per-photo vectors.

        Batch templates are built from every accepted photo, so the vectors have
        to come back out of the database rather than out of a process-local
        cache - otherwise a restart between capture and submit loses the batch.
        """
        rows = self._all(
            """SELECT s.id, s.person_id, s.consent_id, s.state,
                      (SELECT u.person_id FROM user_account u
                        WHERE u.id = s.officer_id) AS officer_person_id,
                      es.id AS sample_id, es.sample_index, es.quality_score, es.blur_score,
                      es.pose_yaw_deg, es.pose_pitch_deg, es.brightness,
                      es.occlusion_score, es.accepted, es.reject_reason,
                      ia.object_key, es.embedding::text AS embedding_text
               FROM enrolment_session s
               LEFT JOIN enrolment_sample es ON es.session_id = s.id
               LEFT JOIN image_asset ia ON ia.id = es.image_asset_id
               WHERE s.id = :id
               ORDER BY es.sample_index""",
            id=session_id)
        if not rows:
            return None

        head = rows[0]
        samples = []
        for row in rows:
            if row.sample_index is None:
                continue
            samples.append(Sample(
                index=int(row.sample_index),
                quality={
                    "score": float(row.quality_score) if row.quality_score is not None else 0.0,
                    "blur_variance": float(row.blur_score) if row.blur_score is not None else 0.0,
                    "yaw_deg": float(row.pose_yaw_deg) if row.pose_yaw_deg is not None else 0.0,
                    "pitch_deg": float(row.pose_pitch_deg) if row.pose_pitch_deg is not None else 0.0,
                    "brightness": float(row.brightness) if row.brightness is not None else 0.0,
                    "occlusion": float(row.occlusion_score) if row.occlusion_score is not None else None,
                    "reasons": [r for r in (row.reject_reason or "").split(",") if r],
                },
                asset_key=row.object_key or "",
                accepted=bool(row.accepted),
                embedding=parse_vector(row.embedding_text),
                id=str(row.sample_id) if row.sample_id else None,
            ))

        return Session(id=str(head.id), person_id=str(head.person_id),
                       consent_id=str(head.consent_id), state=head.state,
                       samples=samples,
                       officer_id=str(head.officer_person_id) if head.officer_person_id else None)

    def list_sessions(self, limit: int = 100, state: str | None = None) -> list[Session]:
        rows = self._all(
            """SELECT s.id, s.person_id, s.consent_id, s.state, s.opened_at,
                      s.decision_note,
                      (SELECT u.person_id FROM user_account u
                        WHERE u.id = s.officer_id) AS officer_person_id
               FROM enrolment_session s
               WHERE (CAST(:state AS text) IS NULL OR s.state = :state)
               ORDER BY s.opened_at DESC
               LIMIT :limit""",
            state=state, limit=limit)
        return [Session(id=str(r.id), person_id=str(r.person_id),
                        consent_id=str(r.consent_id), state=r.state,
                        opened_at=r.opened_at,
                        decision_note=r.decision_note,
                        officer_id=(str(r.officer_person_id)
                                    if r.officer_person_id else None))
                for r in rows]

    def delete_session(self, session_id: str) -> None:
        row = self._one(
            """SELECT id, person_id, consent_id, state, opened_at
               FROM enrolment_session WHERE id = :id""",
            id=session_id)
        if row is None:
            raise ValueError("enrolment session not found")
        assets = self._all(
            "SELECT image_asset_id FROM enrolment_sample WHERE session_id = :id",
            id=session_id)
        self._run("DELETE FROM enrolment_session WHERE id = :id", id=session_id)
        for asset in assets:
            self._run(
                """DELETE FROM image_asset
                   WHERE id = :id
                     AND NOT EXISTS (SELECT 1 FROM enrolment_sample
                                     WHERE image_asset_id = :id)""",
                id=asset.image_asset_id)
        self._audit("enrolment.deleted", "enrolment_session", session_id)
        return Session(id=str(row.id), person_id=str(row.person_id),
                       consent_id=str(row.consent_id), state=row.state,
                       opened_at=row.opened_at)

    def add_sample(self, session_id: str, sample) -> None:
        row = self._one("SELECT state FROM enrolment_session WHERE id = :id", id=session_id)
        if row is None:
            raise ValueError("enrolment session not found")
        if row.state != "open":
            raise ValueError(f"session is {row.state}")

        quality = sample.quality
        next_index = self._one(
            """SELECT COALESCE(max(sample_index), 0) + 1 AS idx
               FROM enrolment_sample WHERE session_id = :session""",
            session=session_id).idx

        asset_id = str(uuid.uuid4())
        inserted = self._run(
            """INSERT INTO image_asset (id, object_key, sha256, byte_size, key_id, purge_after)
               SELECT :id, :key, :sha, :size, k.id, now() + interval '30 days'
               FROM crypto_key k
               WHERE k.purpose = 'image' AND k.status = 'active'
               ORDER BY k.created_at DESC LIMIT 1""",
            id=asset_id, key=sample.asset_key,
            sha=quality.get("sha256") or "0" * 64,
            size=max(1, int(quality.get("byte_size") or 1)))
        if inserted != 1:
            raise RuntimeError("no active image key - apply db/seed.sql")

        inserted = self._run(
            """INSERT INTO enrolment_sample
                   (id, session_id, sample_index, image_asset_id, quality_score, blur_score,
                    pose_yaw_deg, pose_pitch_deg, brightness, occlusion_score, accepted,
                    reject_reason, embedding)
               VALUES (:id, :session, :idx, :asset, :quality, :blur, :yaw, :pitch, :bright,
                       :occ, :accepted, :reason, CAST(:embedding AS vector))""",
            id=str(uuid.uuid4()), session=session_id, idx=next_index, asset=asset_id,
            quality=quality.get("score"), blur=quality.get("blur_variance"),
            yaw=quality.get("yaw_deg"), pitch=quality.get("pitch_deg"),
            bright=quality.get("brightness"), occ=quality.get("occlusion"),
            accepted=sample.accepted,
            reason=",".join(quality.get("reasons", [])) or None,
            embedding=vector_literal(sample.embedding) if sample.embedding else None)
        if inserted != 1:
            raise RuntimeError("enrolment sample was not stored")

    def count_accepted(self, session_id: str) -> int:
        row = self._one(
            "SELECT count(*) AS n FROM enrolment_sample WHERE session_id = :id AND accepted",
            id=session_id)
        return int(row.n) if row else 0

    def submit_enrolment(self, session_id: str, embedding: list[float]):
        row = self._one("SELECT person_id, state FROM enrolment_session WHERE id = :id",
                        id=session_id)
        if row is None:
            raise ValueError("enrolment session not found")
        if row.state != "open":
            raise ValueError(f"session is {row.state}")
        accepted = self.count_accepted(session_id)
        if accepted < 3:
            raise ValueError(f"need 3 accepted samples, have {accepted}")

        template_id = str(uuid.uuid4())
        vec = vector_literal(embedding)
        self._run(
            """UPDATE face_template SET status = 'retired', retired_at = now()
               WHERE person_id = :person AND status = 'active'""",
            person=row.person_id)
        inserted = self._run(
            """INSERT INTO face_template
                   (id, person_id, model_version_id, key_id, source_session_id, embedding,
                    template_sha256, status)
               SELECT :id, :person, mv.id, k.id, :session, CAST(:vec AS vector),
                      :digest, 'active'
               FROM model_version mv, crypto_key k
               WHERE mv.kind = 'recognizer' AND mv.version = :model
                 AND k.purpose = 'template' AND k.status = 'active'
               LIMIT 1""",
            id=template_id, person=row.person_id, session=session_id, vec=vec,
            digest=template_digest(str(row.person_id), session_id, vec),
            model=self.model_version)
        if inserted != 1:
            raise RuntimeError(
                f"no recognizer model_version '{self.model_version}' with an active "
                "template key - apply db/seed.sql")

        self._run("UPDATE enrolment_session SET state = 'submitted', closed_at = now() "
                  "WHERE id = :id", id=session_id)
        self._audit("enrolment.submitted", "enrolment_session", session_id,
                    f"samples={accepted}")
        return Template(id=template_id, person_id=str(row.person_id),
                        model_version=self.model_version, status="active",
                        source_session_id=session_id)

    def close_session(self, session_id: str, state: str, note: str | None = None) -> None:
        affected = self._run(
            """UPDATE enrolment_session
               SET state = :state, closed_at = now(), decision_note = :note
               WHERE id = :id""",
            state=state, note=note, id=session_id)
        if affected == 0:
            raise ValueError("enrolment session not found")
        self._audit("enrolment.closed", "enrolment_session", session_id, state)

    def revoke_template(self, template_id: str) -> None:
        affected = self._run(
            """UPDATE face_template SET status = 'revoked', retired_at = now()
               WHERE id = :id AND status <> 'revoked'""",
            id=template_id)
        if affected == 0:
            raise ValueError("template not found or already revoked")
        self._audit("template.revoked", "face_template", template_id, None)

    def templates_for_session(self, session_id: str) -> list[Template]:
        rows = self._all(
            """SELECT id, person_id, status FROM face_template
               WHERE source_session_id = :id ORDER BY created_at DESC""",
            id=session_id)
        return [Template(id=str(r.id), person_id=str(r.person_id),
                         model_version="", status=r.status,
                         source_session_id=session_id)
                for r in rows]

    # ---------------- correcting an enrolled batch ----------------
    _SAMPLE_SELECT = """
        SELECT es.id, es.session_id, es.sample_index, es.image_asset_id, es.accepted,
               ia.object_key, s.state AS session_state
        FROM enrolment_sample es
        JOIN enrolment_session s ON s.id = es.session_id
        LEFT JOIN image_asset ia ON ia.id = es.image_asset_id
    """

    def get_sample(self, sample_id: str) -> dict | None:
        """One photo, with the key the bytes are filed under and the batch state."""
        row = self._one(self._SAMPLE_SELECT + " WHERE es.id = :id", id=sample_id)
        if row is None:
            return None
        return {
            "id": str(row.id),
            "session_id": str(row.session_id),
            "index": int(row.sample_index),
            "asset_id": str(row.image_asset_id) if row.image_asset_id else None,
            "asset_key": row.object_key,
            "accepted": bool(row.accepted),
            "session_state": row.session_state,
        }

    def delete_sample(self, sample_id: str) -> dict:
        """Drop one photo from a batch, and its asset row with it.

        Allowed while the batch is open and after it is enrolled. A batch that
        turned out to hold the wrong picture is corrected by removing that photo
        and resubmitting, not by enrolling the person a second time - a second
        session would leave two templates that agree with each other.
        """
        sample = self.get_sample(sample_id)
        if sample is None:
            raise ValueError("sample not found")
        if sample["session_state"] not in {"open", "submitted"}:
            raise ValueError(f"session is {sample['session_state']}")

        self._run("DELETE FROM enrolment_sample WHERE id = :id", id=sample_id)
        if sample["asset_id"]:
            self._run(
                """DELETE FROM image_asset
                   WHERE id = :id
                     AND NOT EXISTS (SELECT 1 FROM enrolment_sample
                                     WHERE image_asset_id = :id)""",
                id=sample["asset_id"])
        self._audit("enrolment.photo_removed", "enrolment_session", sample["session_id"],
                    f"photo={sample['index']}")
        return sample

    def resubmit_enrolment(self, session_id: str, embedding: list[float]):
        """Rebuild the template of an enrolled batch from its remaining photos.

        The old vector is revoked rather than retired: a correction is a
        revocation with a reason, and the live pane shows it beside the
        enrolment that replaced it.
        """
        row = self._one("SELECT person_id, state FROM enrolment_session WHERE id = :id",
                        id=session_id)
        if row is None:
            raise ValueError("enrolment session not found")
        if row.state != "submitted":
            raise ValueError(
                f"session is {row.state}; only an enrolled batch can be resubmitted")
        accepted = self.count_accepted(session_id)
        if accepted < 3:
            raise ValueError(f"need 3 accepted samples, have {accepted}")

        previous = self._one(
            """SELECT id, template_sha256 FROM face_template
               WHERE source_session_id = :session AND status = 'active'""",
            session=session_id)
        if previous is None:
            raise ValueError("this batch has no active template - start a new enrolment")

        template_id = str(uuid.uuid4())
        vec = vector_literal(embedding)
        digest = template_digest(str(row.person_id), session_id, vec)
        # Checked before anything is revoked: resubmitting twice with nothing
        # changed must fail loudly, not leave the person with no template.
        if digest == previous.template_sha256:
            raise ValueError("this batch already builds that template - remove a "
                             "photo before resubmitting")

        # One transaction: the old template must not stop matching unless the
        # replacement is stored. A half-applied rebuild leaves the person unable
        # to get through the gate at all.
        with self.session_factory() as session:
            session.execute(text(
                "UPDATE face_template SET status = 'revoked', retired_at = now() "
                "WHERE id = :id"), {"id": previous.id})
            self._audit("template.revoked", "face_template", str(previous.id),
                        "resubmitted", session=session)
            try:
                inserted = session.execute(text(
                    """INSERT INTO face_template
                           (id, person_id, model_version_id, key_id, source_session_id,
                            embedding, template_sha256, status)
                       SELECT :id, :person, mv.id, k.id, :session, CAST(:vec AS vector),
                              :digest, 'active'
                       FROM model_version mv, crypto_key k
                       WHERE mv.kind = 'recognizer' AND mv.version = :model
                         AND k.purpose = 'template' AND k.status = 'active'
                       LIMIT 1"""),
                    {"id": template_id, "person": row.person_id, "session": session_id,
                     "vec": vec, "digest": digest, "model": self.model_version}).rowcount
            except IntegrityError as exc:
                raise ValueError("the rebuilt template collided with one already on "
                                 "file - start a new enrolment") from exc
            if inserted != 1:
                raise RuntimeError(
                    f"no recognizer model_version '{self.model_version}' with an active "
                    "template key - apply db/seed.sql")
            self._audit("enrolment.resubmitted", "enrolment_session", session_id,
                        f"samples={accepted}", session=session)
            session.commit()

        return Template(id=template_id, person_id=str(row.person_id),
                        model_version=self.model_version, status="active",
                        source_session_id=session_id)

    # ---------------- review queue ----------------
    def raise_review(self, session_id: str, person_id: str, reason: str,
                     detail: dict) -> Review:
        """Queue a batch for a human, or refresh the evidence if it is queued.

        The partial unique index (session_id, reason) WHERE state = 'open' is what
        this ON CONFLICT infers against: re-submitting a batch that is already
        waiting replaces the evidence a reviewer will read instead of queueing a
        duplicate ticket.
        """
        row = self._one_write(
            """INSERT INTO enrolment_review (id, session_id, person_id, reason, detail)
               VALUES (:id, :session, :person, :reason, CAST(:detail AS jsonb))
               ON CONFLICT (session_id, reason) WHERE state = 'open'
               DO UPDATE SET detail = EXCLUDED.detail, raised_at = now()
               RETURNING id, raised_at""",
            id=str(uuid.uuid4()), session=session_id, person=person_id, reason=reason,
            detail=json.dumps(detail))
        self._audit("enrolment.review_raised", "enrolment_review", str(row.id), reason)
        return Review(id=str(row.id), session_id=session_id, person_id=person_id,
                      reason=reason, detail=detail, raised_at=row.raised_at)

    def _review_from_row(self, r) -> Review:
        detail = r.detail if isinstance(r.detail, dict) else json.loads(r.detail or "{}")
        return Review(id=str(r.id), session_id=str(r.session_id),
                      person_id=str(r.person_id), reason=r.reason, state=r.state,
                      detail=detail, raised_at=r.raised_at, decided_at=r.decided_at,
                      reviewer_id=str(r.reviewer_person_id) if r.reviewer_person_id else None,
                      decision_note=r.decision_note)

    _REVIEW_SELECT = """
        SELECT r.id, r.session_id, r.person_id, r.reason, r.state, r.detail,
               r.raised_at, r.decided_at, r.decision_note,
               (SELECT u.person_id FROM user_account u WHERE u.id = r.reviewer_id)
                   AS reviewer_person_id
        FROM enrolment_review r
    """

    def get_review(self, review_id: str) -> Review | None:
        row = self._one(self._REVIEW_SELECT + " WHERE r.id = :id", id=review_id)
        return self._review_from_row(row) if row is not None else None

    def open_review_for(self, session_id: str) -> Review | None:
        row = self._one(
            self._REVIEW_SELECT
            + " WHERE r.session_id = :id AND r.state = 'open' ORDER BY r.raised_at DESC LIMIT 1",
            id=session_id)
        return self._review_from_row(row) if row is not None else None

    def list_reviews(self, state: str | None = "open", limit: int = 50) -> list[Review]:
        rows = self._all(
            self._REVIEW_SELECT
            # CAST: "parameter IS NULL" has no type for the planner to infer, so
            # a bare :state makes psycopg fail before the query runs.
            + " WHERE (CAST(:state AS text) IS NULL OR r.state = :state)"
              " ORDER BY r.raised_at DESC LIMIT :limit",
            state=state, limit=limit)
        return [self._review_from_row(r) for r in rows]

    def decide_review(self, review_id: str, reviewer_id: str, approve: bool,
                      note: str | None = None) -> Review:
        """Close a review. The caller has already applied the consequence."""
        state = "approved" if approve else "rejected"
        affected = self._run(
            """UPDATE enrolment_review
               SET state = :state, decided_at = now(), reviewer_id = :reviewer,
                   decision_note = :note
               WHERE id = :id AND state = 'open'""",
            state=state, reviewer=self._account_for(reviewer_id), note=note, id=review_id)
        if affected == 0:
            existing = self.get_review(review_id)
            if existing is None:
                raise ValueError("review not found")
            raise ValueError(f"review is already {existing.state}")
        self._audit("enrolment.reviewed", "enrolment_review", review_id,
                    f"{state}:{reviewer_id}")
        return self.get_review(review_id)

    # ---------------- matching ----------------
    def search(self, embedding: list[float], top_k: int = 5) -> list[Candidate]:
        rows = self._all(
            """SELECT person_id, 1 - (embedding <=> CAST(:vec AS vector)) AS score
               FROM face_template
               WHERE status = 'active'
               ORDER BY embedding <=> CAST(:vec AS vector)
               LIMIT :k""",
            vec=vector_literal(embedding), k=top_k)
        return [Candidate(person_id=str(r.person_id), score=float(r.score)) for r in rows]

    # ---------------- subject access ----------------
    def active_templates(self, person_id: str) -> list[dict]:
        rows = self._all(
            """SELECT ft.id, mv.name, mv.version
               FROM face_template ft JOIN model_version mv ON mv.id = ft.model_version_id
               WHERE ft.person_id = :person AND ft.status = 'active'""",
            person=person_id)
        return [{"id": str(r.id), "model_version": f"{r.name}@{r.version}"} for r in rows]

    def list_consents(self, person_id: str) -> list[dict]:
        rows = self._all(
            """SELECT cp.code, cp.purpose, c.withdrawn_at
               FROM consent c JOIN consent_policy cp ON cp.id = c.consent_policy_id
               WHERE c.person_id = :person ORDER BY c.granted_at""",
            person=person_id)
        return [{"policy": r.code, "purpose": r.purpose, "withdrawn_at": r.withdrawn_at}
                for r in rows]

    # ---------------- events ----------------
    def _device_id(self, label: str | None) -> str:
        serial = label or DEFAULT_DEVICE
        row = self._one("SELECT id FROM device WHERE serial = :serial AND status <> 'retired'",
                        serial=serial)
        if row is None and label:
            # A synced event may carry the device uuid rather than the serial.
            try:
                uuid.UUID(label)
            except ValueError:
                row = None
            else:
                row = self._one("SELECT id FROM device WHERE id = CAST(:id AS uuid)", id=label)
        if row is None:
            raise ValueError(f"unknown device: {serial} (register it before sending events)")
        return str(row.id)

    def record_event(self, event_uuid: str, person_id: str | None, decision: str,
                     reason: str, score: float | None, offline: bool,
                     device_id: str | None = None, latency_ms: int | None = None) -> Event:
        device = self._device_id(device_id)
        policy = self._one(
            """SELECT id FROM decision_policy WHERE effective_to IS NULL
               ORDER BY effective_from DESC LIMIT 1""")
        if policy is None:
            raise RuntimeError("no active decision_policy - apply db/seed.sql")

        event_id = str(uuid.uuid4())
        try:
            self._run(
                """INSERT INTO verification_event
                       (id, event_uuid, person_id, device_id, policy_id, decision, reason,
                        score, offline, latency_ms, occurred_at)
                   VALUES (:id, CAST(:uuid AS uuid), :person, :device, :policy, :decision,
                           :reason, :score, :offline, :latency, now())""",
                id=event_id, uuid=event_uuid, person=person_id, device=device,
                policy=policy.id, decision=decision, reason=reason, score=score,
                offline=offline, latency=latency_ms)
        except IntegrityError as exc:
            raise ValueError("duplicate event_uuid - idempotency key already used") from exc

        self._audit("verification.decision", "verification_event", event_id,
                    {"decision": decision, "reason": reason})
        return Event(id=event_id, event_uuid=event_uuid, person_id=person_id,
                     decision=decision, reason=reason, score=score, offline=offline)

    def add_override(self, event_id: str, actor_id: str, reason_code: str, note: str | None):
        if self._one("SELECT 1 AS ok FROM verification_event WHERE id = :id",
                     id=event_id) is None:
            raise ValueError("event not found")
        reason = self._one("SELECT id FROM override_reason WHERE code = :code AND active",
                           code=reason_code)
        if reason is None:
            raise ValueError("unknown reason code")

        inserted = self._run(
            """INSERT INTO gate_override (id, event_id, actor_id, reason_id, note)
               VALUES (:id, :event, :actor, :reason, :note)
               ON CONFLICT (event_id) DO NOTHING""",
            id=str(uuid.uuid4()), event=event_id, actor=self._account_for(actor_id),
            reason=reason.id, note=note)
        if inserted == 0:
            raise ValueError("this event already has an override")
        self._audit("override.created", "verification_event", event_id, reason_code)

    def list_events(self, limit: int = 100) -> list[Event]:
        rows = self._all(
            """SELECT id, event_uuid, person_id, decision, reason, score, offline, occurred_at
               FROM verification_event ORDER BY occurred_at DESC LIMIT :limit""",
            limit=limit)
        return [Event(id=str(r.id), event_uuid=str(r.event_uuid),
                      person_id=str(r.person_id) if r.person_id else None,
                      decision=r.decision, reason=r.reason,
                      score=float(r.score) if r.score is not None else None,
                      offline=bool(r.offline), occurred_at=r.occurred_at) for r in rows]

    def get_event(self, event_id: str) -> Event | None:
        row = self._one(
            """SELECT id, event_uuid, person_id, decision, reason, score, offline, occurred_at
               FROM verification_event WHERE id = :id""",
            id=event_id)
        if row is None:
            return None
        return Event(id=str(row.id), event_uuid=str(row.event_uuid),
                     person_id=str(row.person_id) if row.person_id else None,
                     decision=row.decision, reason=row.reason,
                     score=float(row.score) if row.score is not None else None,
                     offline=bool(row.offline), occurred_at=row.occurred_at)

    def record_gate_decision(self, event_id: str, actor_id: str, event_type: str,
                             note: str | None = None) -> None:
        """Append the gatekeeper's final allow/refuse to the audit chain."""
        if self._one("SELECT 1 AS ok FROM verification_event WHERE id = :id",
                     id=event_id) is None:
            raise ValueError("event not found")
        self._audit(event_type, "verification_event", event_id,
                    {"actor": actor_id, "note": note})

    def audit_entries(self, limit: int = 200):
        rows = self._all(
            """SELECT sequence_no, event_type, entity_table, entity_id, occurred_at,
                      prev_hash, record_hash
               FROM audit_record ORDER BY sequence_no DESC LIMIT :limit""",
            limit=limit)
        return [{
            "sequence_no": int(r.sequence_no),
            "event_type": r.event_type,
            "entity_table": r.entity_table,
            "entity_id": str(r.entity_id) if r.entity_id else None,
            "occurred_at": r.occurred_at.isoformat(),
            "prev_hash": r.prev_hash,
            "record_hash": r.record_hash,
        } for r in rows]

    def recent_audit(self, limit: int = 50) -> list[dict]:
        """Audit tail for the console's live pane, newest first.

        Carries the decoded detail, not the hashes: an operator watching this
        needs to see what happened and why, and the hashes are what /audit is
        for.
        """
        rows = self._all(
            """SELECT sequence_no, event_type, entity_table, entity_id, occurred_at, detail
               FROM audit_record ORDER BY sequence_no DESC LIMIT :limit""",
            limit=limit)
        return [{
            "sequence_no": int(r.sequence_no),
            "event_type": r.event_type,
            "entity_table": r.entity_table,
            "entity_id": str(r.entity_id) if r.entity_id else None,
            "occurred_at": r.occurred_at.isoformat(),
            "detail": r.detail,
        } for r in rows]

    def verify_audit_chain(self) -> tuple[bool, int | None]:
        rows = self._all(
            """SELECT sequence_no, prev_hash, record_hash FROM audit_record
               ORDER BY sequence_no""")
        prev = "0" * 64
        for row in rows:
            if row.prev_hash != prev:
                return False, int(row.sequence_no)
            prev = row.record_hash
        return True, None
