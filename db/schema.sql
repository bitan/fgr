-- =====================================================================
-- FaceGate - PostgreSQL 16 schema (third normal form)
-- University gate identity verification: enrolment, verification,
-- liveness, consent, audit and edge synchronisation.
--
-- Conventions
--   * surrogate uuid primary keys; every natural key is enforced by UNIQUE
--   * CHECK constraints for closed value sets; lookup tables where the set
--     has attributes of its own (roles, reasons, metric definitions)
--   * no repeating groups: samples, metrics, identifiers, assignments and
--     consents are all rows, never columns
--   * no transitive dependencies: see db/schema_check.py FD catalogue and
--     the "Why this is 3NF" section of FaceGate-Database-Design.docx
--
-- Apply:  psql "$DATABASE_URL" -f db/schema.sql
-- =====================================================================

CREATE EXTENSION IF NOT EXISTS pgcrypto;          -- gen_random_uuid()
CREATE EXTENSION IF NOT EXISTS citext;            -- case-insensitive email
CREATE EXTENSION IF NOT EXISTS vector;            -- pgvector: 512-d templates
CREATE EXTENSION IF NOT EXISTS btree_gist;        -- EXCLUDE on uuid + range

-- ---------------------------------------------------------------------
-- Organisation reference data
-- ---------------------------------------------------------------------
CREATE TABLE faculty (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    code        text NOT NULL UNIQUE,
    name        text NOT NULL,
    created_at  timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE department (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    faculty_id  uuid NOT NULL REFERENCES faculty(id) ON DELETE RESTRICT,
    code        text NOT NULL UNIQUE,
    name        text NOT NULL,
    created_at  timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE site (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    code        text NOT NULL UNIQUE,
    name        text NOT NULL,
    address     text,
    timezone    text NOT NULL DEFAULT 'Africa/Nairobi',
    created_at  timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE gate (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    site_id     uuid NOT NULL REFERENCES site(id) ON DELETE RESTRICT,
    code        text NOT NULL UNIQUE,
    name        text NOT NULL,
    mode        text NOT NULL DEFAULT 'shadow'
                CHECK (mode IN ('shadow', 'enforce', 'closed')),
    created_at  timestamptz NOT NULL DEFAULT now()
);

-- ---------------------------------------------------------------------
-- People and identifiers
-- ---------------------------------------------------------------------
CREATE TABLE person (
    id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    department_id  uuid REFERENCES department(id) ON DELETE SET NULL,
    full_name      text NOT NULL,
    person_type    text NOT NULL DEFAULT 'student'
                   CHECK (person_type IN ('student', 'staff', 'contractor', 'visitor')),
    status         text NOT NULL DEFAULT 'active'
                   CHECK (status IN ('active', 'suspended', 'graduated', 'withdrawn')),
    photo_url      text,
    created_at     timestamptz NOT NULL DEFAULT now(),
    updated_at     timestamptz NOT NULL DEFAULT now()
);

-- A person may hold several identifiers (student number, staff number,
-- library card). One row per identifier - not four nullable columns.
CREATE TABLE person_identifier (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    person_id    uuid NOT NULL REFERENCES person(id) ON DELETE CASCADE,
    id_type      text NOT NULL
                 CHECK (id_type IN ('student_no', 'staff_no', 'national_id', 'library_card')),
    id_value     citext NOT NULL,
    issued_at    date,
    is_primary   boolean NOT NULL DEFAULT false,
    created_at   timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT person_identifier_type_value_key UNIQUE (id_type, id_value)
);
CREATE UNIQUE INDEX person_identifier_one_primary
    ON person_identifier (person_id, id_type) WHERE is_primary;

-- Contact points, one row per channel. Notifications need a destination, and
-- phone_1 / phone_2 columns are the classic repeating group.
CREATE TABLE person_contact (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    person_id   uuid NOT NULL REFERENCES person(id) ON DELETE CASCADE,
    channel     text NOT NULL CHECK (channel IN ('email', 'sms')),
    value       citext NOT NULL,
    is_primary  boolean NOT NULL DEFAULT false,
    verified_at timestamptz,
    created_at  timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT person_contact_value_key UNIQUE (channel, value)
);

CREATE UNIQUE INDEX person_contact_one_primary
    ON person_contact (person_id, channel) WHERE is_primary;

-- ---------------------------------------------------------------------
-- Accounts, roles and sessions
-- ---------------------------------------------------------------------
CREATE TABLE user_account (
    id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    person_id      uuid REFERENCES person(id) ON DELETE SET NULL,
    email          citext NOT NULL UNIQUE,
    password_hash  text,                                   -- null for SSO-only
    mfa_enabled    boolean NOT NULL DEFAULT false,
    status         text NOT NULL DEFAULT 'active'
                   CHECK (status IN ('active', 'locked', 'disabled')),
    last_login_at  timestamptz,
    created_at     timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE role (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    code         text NOT NULL UNIQUE,
    name         text NOT NULL,
    description  text
);

-- Many-to-many with an attribute of its own (the site scope).
CREATE TABLE user_role (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_account_id uuid NOT NULL REFERENCES user_account(id) ON DELETE CASCADE,
    role_id         uuid NOT NULL REFERENCES role(id) ON DELETE RESTRICT,
    scope_site_id   uuid REFERENCES site(id) ON DELETE CASCADE,   -- null = all sites
    granted_at      timestamptz NOT NULL DEFAULT now(),
    granted_by      uuid REFERENCES user_account(id) ON DELETE SET NULL,
    CONSTRAINT user_role_unique UNIQUE NULLS NOT DISTINCT (user_account_id, role_id, scope_site_id)
);

CREATE TABLE refresh_token (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_account_id uuid NOT NULL REFERENCES user_account(id) ON DELETE CASCADE,
    token_hash      text NOT NULL UNIQUE,
    issued_at       timestamptz NOT NULL DEFAULT now(),
    expires_at      timestamptz NOT NULL,
    revoked_at      timestamptz,
    rotated_from_id uuid REFERENCES refresh_token(id) ON DELETE SET NULL,
    device_id       uuid,
    CONSTRAINT refresh_token_expiry_after_issue CHECK (expires_at > issued_at)
);

-- ---------------------------------------------------------------------
-- Consent
-- ---------------------------------------------------------------------
CREATE TABLE consent_policy (
    id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    code              text NOT NULL,
    version           integer NOT NULL CHECK (version > 0),
    purpose           text NOT NULL
                      CHECK (purpose IN ('enrolment', 'gate_verification', 'analytics', 'support')),
    locale            text NOT NULL DEFAULT 'en',
    text_sha256       text NOT NULL,
    effective_from    timestamptz NOT NULL DEFAULT now(),
    effective_to      timestamptz,
    requires_reconsent boolean NOT NULL DEFAULT false,
    CONSTRAINT consent_policy_code_version_key UNIQUE (code, version),
    CONSTRAINT consent_policy_window CHECK (effective_to IS NULL OR effective_to > effective_from)
);

CREATE TABLE consent (
    id                 uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    person_id          uuid NOT NULL REFERENCES person(id) ON DELETE CASCADE,
    consent_policy_id  uuid NOT NULL REFERENCES consent_policy(id) ON DELETE RESTRICT,
    granted_at         timestamptz NOT NULL DEFAULT now(),
    withdrawn_at       timestamptz,
    method             text NOT NULL DEFAULT 'portal'
                       CHECK (method IN ('portal', 'in_person', 'paper')),
    granted_by         uuid REFERENCES user_account(id) ON DELETE SET NULL,
    evidence_ref       text,
    CONSTRAINT consent_person_policy_key UNIQUE (person_id, consent_policy_id),
    CONSTRAINT consent_window CHECK (withdrawn_at IS NULL OR withdrawn_at >= granted_at)
);

-- ---------------------------------------------------------------------
-- Key custody and stored images
-- ---------------------------------------------------------------------
CREATE TABLE crypto_key (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    purpose     text NOT NULL
                CHECK (purpose IN ('template', 'image', 'audit', 'backup')),
    algorithm   text NOT NULL DEFAULT 'AES-256-GCM',
    key_ref     text NOT NULL UNIQUE,             -- KMS / Vault reference
    status      text NOT NULL DEFAULT 'active'
                CHECK (status IN ('active', 'rotating', 'retired')),
    created_at  timestamptz NOT NULL DEFAULT now(),
    rotates_at  timestamptz,
    retired_at  timestamptz
);

CREATE TABLE image_asset (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    object_key   text NOT NULL UNIQUE,
    sha256       text NOT NULL,
    byte_size    bigint NOT NULL CHECK (byte_size > 0),
    mime_type    text NOT NULL DEFAULT 'image/jpeg',
    width_px     integer CHECK (width_px > 0),
    height_px    integer CHECK (height_px > 0),
    key_id       uuid NOT NULL REFERENCES crypto_key(id) ON DELETE RESTRICT,
    created_at   timestamptz NOT NULL DEFAULT now(),
    purge_after  timestamptz NOT NULL,
    purged_at    timestamptz
);

-- ---------------------------------------------------------------------
-- Models: version, measurements and live deployment
-- ---------------------------------------------------------------------
CREATE TABLE model_version (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    kind        text NOT NULL
                CHECK (kind IN ('detector', 'aligner', 'recognizer', 'pad')),
    name        text NOT NULL,               -- e.g. arcface-w600k-r50
    version     text NOT NULL,               -- e.g. 1.3.0-custom
    sha256      text NOT NULL UNIQUE,
    source      text,
    licence     text,
    embedding_dim integer,                   -- 512 for ArcFace, null for pad
    created_at  timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT model_version_name_version_key UNIQUE (name, version)
);

-- Metric names live once, values live once per measurement.
CREATE TABLE metric_definition (
    id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    code             text NOT NULL UNIQUE,   -- tar_at_far_1e3, eer, apcer, latency_p95
    name             text NOT NULL,
    unit             text NOT NULL DEFAULT 'percent',
    higher_is_better boolean NOT NULL DEFAULT true
);

CREATE TABLE model_metric (
    id                   uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    model_version_id     uuid NOT NULL REFERENCES model_version(id) ON DELETE CASCADE,
    metric_definition_id uuid NOT NULL REFERENCES metric_definition(id) ON DELETE RESTRICT,
    dataset              text NOT NULL,      -- campus-holdout-v1, lfw, test-set
    value                numeric(8, 5) NOT NULL,
    measured_at          timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT model_metric_unique UNIQUE (model_version_id, metric_definition_id, dataset, measured_at)
);

CREATE TABLE model_deployment (
    id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    model_version_id uuid NOT NULL REFERENCES model_version(id) ON DELETE RESTRICT,
    target           text NOT NULL CHECK (target IN ('server', 'edge', 'kiosk', 'handheld')),
    rollout_pct      smallint NOT NULL DEFAULT 100 CHECK (rollout_pct BETWEEN 0 AND 100),
    started_at       timestamptz NOT NULL DEFAULT now(),
    ended_at         timestamptz,
    deployed_by      uuid REFERENCES user_account(id) ON DELETE SET NULL,
    CONSTRAINT model_deployment_window CHECK (ended_at IS NULL OR ended_at > started_at)
);

-- ---------------------------------------------------------------------
-- Devices and where they were installed
-- ---------------------------------------------------------------------
CREATE TABLE device (
    id                 uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    serial             text NOT NULL UNIQUE,
    kind               text NOT NULL
                       CHECK (kind IN ('kiosk', 'handheld', 'edge_node', 'phone')),
    model_name         text,
    attestation_state  text NOT NULL DEFAULT 'unknown'
                       CHECK (attestation_state IN ('attested', 'unattested', 'unknown')),
    cert_fingerprint   text UNIQUE,
    status             text NOT NULL DEFAULT 'active'
                       CHECK (status IN ('active', 'retired', 'lost')),
    enrolled_at        timestamptz NOT NULL DEFAULT now(),
    last_seen_at       timestamptz,
    local_model_version_id uuid REFERENCES model_version(id) ON DELETE SET NULL
);

-- A device moves between gates, so the gate is time-scoped. The current
-- gate is the row with assigned_to IS NULL (see v_device_current_gate).
CREATE TABLE device_assignment (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    device_id     uuid NOT NULL REFERENCES device(id) ON DELETE CASCADE,
    gate_id       uuid NOT NULL REFERENCES gate(id) ON DELETE RESTRICT,
    assigned_from timestamptz NOT NULL DEFAULT now(),
    assigned_to   timestamptz,
    assigned_by   uuid REFERENCES user_account(id) ON DELETE SET NULL,
    CONSTRAINT device_assignment_window CHECK (assigned_to IS NULL OR assigned_to > assigned_from),
    CONSTRAINT device_assignment_no_overlap
        EXCLUDE USING gist (device_id WITH =, tstzrange(assigned_from, assigned_to) WITH &&)
);

-- ---------------------------------------------------------------------
-- Enrolment
-- ---------------------------------------------------------------------
CREATE TABLE enrolment_session (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    person_id    uuid NOT NULL REFERENCES person(id) ON DELETE CASCADE,
    consent_id   uuid NOT NULL REFERENCES consent(id) ON DELETE RESTRICT,
    officer_id   uuid REFERENCES user_account(id) ON DELETE SET NULL,
    state        text NOT NULL DEFAULT 'open'
                 CHECK (state IN ('open', 'submitted', 'approved', 'rejected', 'expired')),
    opened_at    timestamptz NOT NULL DEFAULT now(),
    closed_at    timestamptz,
    decision_note text
);

CREATE TABLE enrolment_sample (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    session_id      uuid NOT NULL REFERENCES enrolment_session(id) ON DELETE CASCADE,
    sample_index    smallint NOT NULL CHECK (sample_index > 0),
    image_asset_id  uuid NOT NULL REFERENCES image_asset(id) ON DELETE RESTRICT,
    device_id       uuid REFERENCES device(id) ON DELETE SET NULL,
    captured_at     timestamptz NOT NULL DEFAULT now(),
    face_count      smallint NOT NULL DEFAULT 1 CHECK (face_count >= 0),
    quality_score   numeric(4, 3) CHECK (quality_score BETWEEN 0 AND 1),
    blur_score      numeric(6, 2),
    pose_yaw_deg    numeric(5, 2),
    pose_pitch_deg  numeric(5, 2),
    brightness      numeric(5, 2),
    occlusion_score numeric(4, 3) CHECK (occlusion_score BETWEEN 0 AND 1),
    -- The per-photo vector, kept so a batch template can be rebuilt after a
    -- restart instead of living in a process cache. Nullable: a rejected photo
    -- never gets embedded.
    embedding       vector(512),
    accepted        boolean NOT NULL DEFAULT false,
    reject_reason   text,
    CONSTRAINT enrolment_sample_index_key UNIQUE (session_id, sample_index)
);

-- Batches the pipeline will not sign off on its own: the photos disagree about
-- who they are (the operator dropped in the wrong folder), or the person
-- already has a template (siblings, or the same student enrolled twice).
-- Neither is safe to decide automatically - the first would enrol half a
-- stranger, the second would create a gallery that cannot tell two people
-- apart - so both become a row a human has to close.
CREATE TABLE enrolment_review (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    session_id    uuid NOT NULL REFERENCES enrolment_session(id) ON DELETE CASCADE,
    person_id     uuid NOT NULL REFERENCES person(id) ON DELETE CASCADE,
    reason        text NOT NULL
                  CHECK (reason IN ('inconsistent_batch', 'possible_duplicate')),
    state         text NOT NULL DEFAULT 'open'
                  CHECK (state IN ('open', 'approved', 'rejected')),
    raised_at     timestamptz NOT NULL DEFAULT now(),
    -- What the model reported at the moment the batch was refused: cosine to the
    -- medoid per photo, or the near-matching people and their scores. An
    -- evidence snapshot, not queryable business data - the same reason
    -- audit_record.detail is jsonb. A reviewer decides from it weeks later, when
    -- the photos have been purged, so it has to be self-contained.
    detail        jsonb NOT NULL DEFAULT '{}'::jsonb,
    decided_at    timestamptz,
    reviewer_id   uuid REFERENCES user_account(id) ON DELETE SET NULL,
    decision_note text
);

-- One open review per session and reason. Re-submitting a flagged batch updates
-- the evidence in place instead of queueing a second copy of the same problem.
CREATE UNIQUE INDEX enrolment_review_one_open
    ON enrolment_review (session_id, reason) WHERE state = 'open';

CREATE INDEX enrolment_review_queue
    ON enrolment_review (state, raised_at DESC);

CREATE TABLE face_template (
    id                 uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    person_id          uuid NOT NULL REFERENCES person(id) ON DELETE CASCADE,
    model_version_id   uuid NOT NULL REFERENCES model_version(id) ON DELETE RESTRICT,
    key_id             uuid NOT NULL REFERENCES crypto_key(id) ON DELETE RESTRICT,
    source_session_id  uuid REFERENCES enrolment_session(id) ON DELETE SET NULL,
    embedding          vector(512) NOT NULL,
    template_sha256    text NOT NULL UNIQUE,   -- integrity of the stored vector
    status             text NOT NULL DEFAULT 'active'
                       CHECK (status IN ('active', 'retired', 'revoked')),
    created_at         timestamptz NOT NULL DEFAULT now(),
    retired_at         timestamptz
);

-- Only one active template per person and model; retired rows are history.
CREATE UNIQUE INDEX face_template_one_active
    ON face_template (person_id, model_version_id) WHERE status = 'active';

CREATE INDEX face_template_embedding_hnsw
    ON face_template USING hnsw (embedding vector_cosine_ops);

-- Which templates are loaded on which edge device (many-to-many).
CREATE TABLE edge_gallery (
    device_id        uuid NOT NULL REFERENCES device(id) ON DELETE CASCADE,
    face_template_id uuid NOT NULL REFERENCES face_template(id) ON DELETE CASCADE,
    model_version_id uuid NOT NULL REFERENCES model_version(id) ON DELETE RESTRICT,
    pushed_at        timestamptz NOT NULL DEFAULT now(),
    state            text NOT NULL DEFAULT 'current'
                     CHECK (state IN ('current', 'stale', 'removed')),
    PRIMARY KEY (device_id, face_template_id, model_version_id)
);

-- ---------------------------------------------------------------------
-- Policy and verification
-- ---------------------------------------------------------------------
CREATE TABLE decision_policy (
    id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    name             text NOT NULL,
    site_id          uuid REFERENCES site(id) ON DELETE CASCADE,   -- null = default
    model_version_id uuid NOT NULL REFERENCES model_version(id) ON DELETE RESTRICT,
    threshold        numeric(5, 4) NOT NULL CHECK (threshold BETWEEN 0 AND 1),
    margin           numeric(5, 4) NOT NULL DEFAULT 0.05 CHECK (margin BETWEEN 0 AND 1),
    pad_threshold    numeric(5, 4) NOT NULL DEFAULT 0.5 CHECK (pad_threshold BETWEEN 0 AND 1),
    require_active_challenge boolean NOT NULL DEFAULT true,
    effective_from   timestamptz NOT NULL DEFAULT now(),
    effective_to     timestamptz,
    created_by       uuid REFERENCES user_account(id) ON DELETE SET NULL,
    CONSTRAINT decision_policy_unique UNIQUE NULLS NOT DISTINCT (name, site_id, effective_from)
);

CREATE TABLE sync_batch (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    device_id   uuid NOT NULL REFERENCES device(id) ON DELETE CASCADE,
    opened_at   timestamptz NOT NULL DEFAULT now(),
    closed_at   timestamptz,
    event_count integer NOT NULL DEFAULT 0 CHECK (event_count >= 0),
    byte_size   bigint CHECK (byte_size >= 0),
    state       text NOT NULL DEFAULT 'open'
                CHECK (state IN ('open', 'sent', 'acked', 'failed')),
    error_text  text,
    received_at timestamptz
);

CREATE TABLE verification_event (
    id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    event_uuid       uuid NOT NULL UNIQUE,      -- idempotency key from the device
    person_id        uuid REFERENCES person(id) ON DELETE SET NULL,   -- null = unknown face
    device_id        uuid NOT NULL REFERENCES device(id) ON DELETE RESTRICT,
    policy_id        uuid NOT NULL REFERENCES decision_policy(id) ON DELETE RESTRICT,
    sync_batch_id    uuid REFERENCES sync_batch(id) ON DELETE SET NULL,
    image_asset_id   uuid REFERENCES image_asset(id) ON DELETE SET NULL,  -- only when retention was consented
    decision         text NOT NULL CHECK (decision IN ('allow', 'deny', 'review')),
    reason           text NOT NULL,      -- policy reason code: ok, liveness_failed, below_threshold, ambiguous_match, poor_quality, no_match
    score            numeric(5, 4),
    runner_up_score  numeric(5, 4),
    margin           numeric(5, 4),
    liveness_score   numeric(5, 4),
    quality_score    numeric(5, 4),
    offline          boolean NOT NULL DEFAULT false,
    latency_ms       integer CHECK (latency_ms >= 0),
    occurred_at      timestamptz NOT NULL,
    received_at      timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE override_reason (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    code          text NOT NULL UNIQUE,       -- forgot_id, camera_fault, appeal_granted
    label         text NOT NULL,
    requires_note boolean NOT NULL DEFAULT false,
    active        boolean NOT NULL DEFAULT true
);

CREATE TABLE gate_override (
    id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    event_id   uuid NOT NULL UNIQUE REFERENCES verification_event(id) ON DELETE CASCADE,
    actor_id   uuid NOT NULL REFERENCES user_account(id) ON DELETE RESTRICT,
    reason_id  uuid NOT NULL REFERENCES override_reason(id) ON DELETE RESTRICT,
    note       text,
    created_at timestamptz NOT NULL DEFAULT now()
);

-- ---------------------------------------------------------------------
-- Audit ledger (append-only, hash chained)
-- ---------------------------------------------------------------------
CREATE TABLE audit_record (
    sequence_no  bigserial PRIMARY KEY,
    event_type   text NOT NULL,               -- verification.decision, override.created, consent.withdrawn
    entity_table text NOT NULL,
    entity_id    uuid,
    actor_id     uuid REFERENCES user_account(id) ON DELETE SET NULL,
    occurred_at  timestamptz NOT NULL DEFAULT now(),
    prev_hash    text NOT NULL,
    record_hash  text NOT NULL UNIQUE,
    detail       jsonb
);

-- ---------------------------------------------------------------------
-- Notifications, requests and incidents
-- ---------------------------------------------------------------------
CREATE TABLE notification_template (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    code         text NOT NULL UNIQUE,
    channel      text NOT NULL CHECK (channel IN ('email', 'sms', 'push')),
    subject      text,
    body         text NOT NULL,
    active       boolean NOT NULL DEFAULT true
);

CREATE TABLE notification (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    person_id    uuid NOT NULL REFERENCES person(id) ON DELETE CASCADE,
    template_id  uuid NOT NULL REFERENCES notification_template(id) ON DELETE RESTRICT,
    state        text NOT NULL DEFAULT 'queued'
                 CHECK (state IN ('queued', 'sent', 'failed')),
    created_at   timestamptz NOT NULL DEFAULT now(),
    sent_at      timestamptz,
    error_text   text,
    payload_ref  text
);

CREATE TABLE data_subject_request (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    person_id    uuid NOT NULL REFERENCES person(id) ON DELETE CASCADE,
    kind         text NOT NULL
                 CHECK (kind IN ('access', 'erase', 'rectify', 'withdraw_consent', 'restrict')),
    state        text NOT NULL DEFAULT 'received'
                 CHECK (state IN ('received', 'in_progress', 'completed', 'rejected')),
    received_at  timestamptz NOT NULL DEFAULT now(),
    due_at       timestamptz NOT NULL,
    completed_at timestamptz,
    handled_by   uuid REFERENCES user_account(id) ON DELETE SET NULL,
    notes        text
);

CREATE TABLE incident (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    kind        text NOT NULL,                -- spoof_attempt, device_tamper, outage
    severity    text NOT NULL CHECK (severity IN ('low', 'medium', 'high', 'critical')),
    state       text NOT NULL DEFAULT 'open'
                CHECK (state IN ('open', 'contained', 'closed')),
    opened_at   timestamptz NOT NULL DEFAULT now(),
    closed_at   timestamptz,
    summary     text NOT NULL,
    reported_by uuid REFERENCES user_account(id) ON DELETE SET NULL
);

CREATE TABLE incident_event (
    incident_id uuid NOT NULL REFERENCES incident(id) ON DELETE CASCADE,
    event_id    uuid NOT NULL REFERENCES verification_event(id) ON DELETE CASCADE,
    linked_at   timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (incident_id, event_id)
);

-- ---------------------------------------------------------------------
-- Indexes for the access patterns in the design
-- ---------------------------------------------------------------------
CREATE INDEX person_department_idx       ON person (department_id);
CREATE INDEX person_status_idx           ON person (status);
CREATE INDEX person_identifier_person_idx ON person_identifier (person_id);
CREATE INDEX person_contact_person_idx   ON person_contact (person_id);
CREATE INDEX consent_person_idx          ON consent (person_id);
CREATE INDEX consent_active_idx          ON consent (consent_policy_id) WHERE withdrawn_at IS NULL;
CREATE INDEX enrolment_session_person_idx ON enrolment_session (person_id, opened_at DESC);
CREATE INDEX enrolment_sample_session_idx ON enrolment_sample (session_id);
CREATE INDEX image_asset_purge_idx       ON image_asset (purge_after) WHERE purged_at IS NULL;
CREATE INDEX verification_event_person_idx ON verification_event (person_id, occurred_at DESC);
CREATE INDEX verification_event_device_idx ON verification_event (device_id, occurred_at DESC);
CREATE INDEX verification_event_decision_idx ON verification_event (decision, occurred_at DESC);
CREATE INDEX verification_event_offline_idx ON verification_event (occurred_at) WHERE offline;
CREATE INDEX audit_record_occurred_idx   ON audit_record (occurred_at DESC);
CREATE INDEX audit_record_entity_idx     ON audit_record (entity_table, entity_id);
CREATE INDEX notification_state_idx      ON notification (state, created_at);
CREATE INDEX dsr_state_idx               ON data_subject_request (state, due_at);

-- ---------------------------------------------------------------------
-- Views: derived facts are computed, never stored
-- ---------------------------------------------------------------------
CREATE VIEW v_device_current_gate AS
SELECT d.id AS device_id, d.serial, d.kind, g.id AS gate_id, g.code AS gate_code,
       g.site_id, a.assigned_from
FROM device d
JOIN device_assignment a ON a.device_id = d.id AND a.assigned_to IS NULL
JOIN gate g ON g.id = a.gate_id
WHERE d.status = 'active';

CREATE VIEW v_person_active_template AS
SELECT p.id AS person_id, p.full_name, p.status AS person_status,
       ft.id AS template_id, ft.embedding, ft.created_at AS template_created_at,
       mv.id AS model_version_id, mv.name AS model_name, mv.version AS model_version
FROM person p
JOIN face_template ft ON ft.person_id = p.id AND ft.status = 'active'
JOIN model_version mv ON mv.id = ft.model_version_id;

CREATE VIEW v_person_consent AS
SELECT p.id AS person_id, cp.purpose, cp.code AS policy_code, cp.version AS policy_version,
       c.granted_at, c.withdrawn_at
FROM person p
JOIN consent c ON c.person_id = p.id
JOIN consent_policy cp ON cp.id = c.consent_policy_id;

-- ---------------------------------------------------------------------
-- Triggers and functions
-- ---------------------------------------------------------------------

-- The audit ledger is append-only: no updates, no deletes.
CREATE OR REPLACE FUNCTION fn_audit_append_only() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'audit_record is append-only';
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_audit_no_update BEFORE UPDATE OR DELETE ON audit_record
FOR EACH ROW EXECUTE FUNCTION fn_audit_append_only();

-- Each record links to the previous one by hash, so tampering is detectable.
CREATE OR REPLACE FUNCTION fn_audit_chain() RETURNS trigger AS $$
DECLARE
    last_hash text;
BEGIN
    SELECT record_hash INTO last_hash FROM audit_record ORDER BY sequence_no DESC LIMIT 1;
    NEW.prev_hash := COALESCE(last_hash, repeat('0', 64));
    NEW.record_hash := encode(digest(
        NEW.prev_hash || '|' || NEW.event_type || '|' ||
        COALESCE(NEW.entity_id::text, '') || '|' || NEW.occurred_at::text || '|' ||
        COALESCE(NEW.detail::text, ''), 'sha256'), 'hex');
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_audit_chain BEFORE INSERT ON audit_record
FOR EACH ROW EXECUTE FUNCTION fn_audit_chain();

-- Retention: purge images whose retention window has closed.
CREATE OR REPLACE FUNCTION fn_purge_due_images(batch_size integer DEFAULT 500)
RETURNS integer AS $$
DECLARE
    purged integer;
BEGIN
    WITH due AS (
        SELECT id FROM image_asset
        WHERE purged_at IS NULL AND purge_after <= now()
        ORDER BY purge_after
        LIMIT batch_size
        FOR UPDATE SKIP LOCKED
    )
    UPDATE image_asset a SET purged_at = now()
    FROM due WHERE a.id = due.id;
    GET DIAGNOSTICS purged = ROW_COUNT;
    RETURN purged;
END;
$$ LANGUAGE plpgsql;

-- Withdrawal: revoke the templates that were built under this consent.
CREATE OR REPLACE FUNCTION fn_withdraw_consent(p_person uuid, p_purpose text)
RETURNS integer AS $$
DECLARE
    revoked integer := 0;
BEGIN
    UPDATE consent c SET withdrawn_at = now()
    FROM consent_policy cp
    WHERE c.consent_policy_id = cp.id
      AND c.person_id = p_person
      AND cp.purpose = p_purpose
      AND c.withdrawn_at IS NULL;

    IF p_purpose IN ('enrolment', 'gate_verification') THEN
        UPDATE face_template ft SET status = 'revoked', retired_at = now()
        WHERE ft.person_id = p_person AND ft.status = 'active';
        GET DIAGNOSTICS revoked = ROW_COUNT;
    END IF;
    RETURN revoked;
END;
$$ LANGUAGE plpgsql;

-- ---------------------------------------------------------------------
-- Row-level security (example: the app role only sees its own person row)
-- ---------------------------------------------------------------------
ALTER TABLE person            ENABLE ROW LEVEL SECURITY;
ALTER TABLE consent           ENABLE ROW LEVEL SECURITY;
ALTER TABLE face_template     ENABLE ROW LEVEL SECURITY;
ALTER TABLE verification_event ENABLE ROW LEVEL SECURITY;

-- NULLIF guards against an unset session variable, which would raise
-- 'invalid input syntax for type uuid' rather than filtering rows.
CREATE OR REPLACE FUNCTION current_person_id() RETURNS uuid AS $$
    SELECT NULLIF(current_setting('app.current_person_id', true), '')::uuid;
$$ LANGUAGE sql STABLE;

CREATE OR REPLACE FUNCTION current_app_role() RETURNS text AS $$
    SELECT COALESCE(NULLIF(current_setting('app.role', true), ''), 'none');
$$ LANGUAGE sql STABLE;

CREATE POLICY person_self ON person
    USING (id = current_person_id()
           OR current_app_role() IN ('registrar', 'security_admin', 'auditor'));

CREATE POLICY consent_self ON consent
    USING (person_id = current_person_id()
           OR current_app_role() IN ('registrar', 'security_admin', 'auditor'));

CREATE POLICY template_self ON face_template
    USING (person_id = current_person_id()
           OR current_app_role() IN ('registrar', 'security_admin'));

CREATE POLICY event_scope ON verification_event
    USING (person_id = current_person_id()
           OR current_app_role() IN ('security_admin', 'auditor'));
