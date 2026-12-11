-- =====================================================================
-- FaceGate - reference data
--
-- schema.sql creates 36 empty tables. The API needs a few rows to exist
-- before it can record a consent, store a template or write a decision:
--
--   consent_policy   which consent text a person agreed to
--   crypto_key       which key encrypts templates and images
--   model_version    which recogniser produced a template
--   decision_policy  threshold / margin / PAD that a gate runs under
--   override_reason  the codes a gatekeeper may use
--   site/gate/device gate 1, so an event knows where it happened
--
-- Idempotent: apply it after schema.sql and after every schema change.
--   psql "$DATABASE_URL" -f db/schema.sql -f db/seed.sql
--
-- The model hashes below are the real SHA-256 values of the weights in
-- models/manifest.json, so /readyz and the database agree about what ran.
-- =====================================================================

BEGIN;

-- ---------------------------------------------------------------- keys
-- key_ref points at the KMS entry; no key material lives in the database.
INSERT INTO crypto_key (id, purpose, algorithm, key_ref, status) VALUES
    ('00000000-0000-4000-8000-000000000001', 'template', 'AES-256-GCM', 'kms://facegate/template-v1', 'active'),
    ('00000000-0000-4000-8000-000000000002', 'image',    'AES-256-GCM', 'kms://facegate/image-v1',    'active'),
    ('00000000-0000-4000-8000-000000000003', 'audit',    'AES-256-GCM', 'kms://facegate/audit-v1',    'active')
ON CONFLICT (key_ref) DO NOTHING;

-- -------------------------------------------------------------- models
INSERT INTO model_version (id, kind, name, version, sha256, source, licence, embedding_dim) VALUES
    ('00000000-0000-4000-8000-000000000010', 'recognizer', 'arcface-w600k-r50', '1.0.0',
     '4c06341c33c2ca1f86781dab0e829f88ad5b64be9fba56e56bc9ebdefc619e43',
     'insightface buffalo_l', 'non-commercial research', 512),
    ('00000000-0000-4000-8000-000000000011', 'detector', 'scrfd-det-10g', '1.0.0',
     '5838f7fe053675b1c7a08b633df49e7af5495cee0493c7dcf6697200b85b5b91',
     'insightface buffalo_l', 'non-commercial research', NULL)
ON CONFLICT (name, version) DO NOTHING;

-- -------------------------------------------------------------- consent
-- text_sha256 is the digest of the text the person actually read. Replace
-- both the text and the digest when the local-language version is approved.
INSERT INTO consent_policy (id, code, version, purpose, locale, text_sha256, effective_from)
VALUES
    ('00000000-0000-4000-8000-000000000020', 'enrolment-v1', 1, 'enrolment', 'en',
     encode(digest('FaceGate enrolment consent v1 (en)', 'sha256'), 'hex'),
     '2026-01-01T00:00:00Z'),
    ('00000000-0000-4000-8000-000000000021', 'gate_verification-v1', 1, 'gate_verification', 'en',
     encode(digest('FaceGate gate verification consent v1 (en)', 'sha256'), 'hex'),
     '2026-01-01T00:00:00Z')
ON CONFLICT (code, version) DO NOTHING;

-- --------------------------------------------------------------- policy
INSERT INTO decision_policy (id, name, site_id, model_version_id, threshold, margin,
                             pad_threshold, require_active_challenge, effective_from)
VALUES ('00000000-0000-4000-8000-000000000030', 'gate-default-v1', NULL,
        '00000000-0000-4000-8000-000000000010', 0.4200, 0.0500, 0.6000, true,
        '2026-01-01T00:00:00Z')
ON CONFLICT DO NOTHING;

-- ------------------------------------------------------- override reasons
-- Must stay in step with OVERRIDE_REASONS in backend/app/api/admin.py.
INSERT INTO override_reason (code, label, requires_note) VALUES
    ('forgot_id',            'Student forgot their ID',            false),
    ('camera_fault',         'Gate camera or network fault',       false),
    ('liveness_false_reject','Liveness rejected a genuine attempt', true),
    ('appeal_granted',       'Appeal granted by registrar',         true)
ON CONFLICT (code) DO NOTHING;

-- ------------------------------------------------- gate 1 and its device
INSERT INTO site (id, code, name, timezone) VALUES
    ('00000000-0000-4000-8000-000000000040', 'main', 'Main campus', 'Africa/Nairobi')
ON CONFLICT (code) DO NOTHING;

INSERT INTO gate (id, site_id, code, name, mode) VALUES
    ('00000000-0000-4000-8000-000000000041', '00000000-0000-4000-8000-000000000040',
     'gate-1', 'Main gate 1', 'shadow')
ON CONFLICT (code) DO NOTHING;

-- The serial is what the gate sends as device_id. Registering the device is
-- an operational step; an event from an unknown serial is refused rather
-- than silently attributed to some other gate.
INSERT INTO device (id, serial, kind, status, attestation_state) VALUES
    ('00000000-0000-4000-8000-000000000042', 'gate-1', 'kiosk', 'active', 'attested')
ON CONFLICT (serial) DO NOTHING;

INSERT INTO device_assignment (device_id, gate_id, assigned_from) VALUES
    ('00000000-0000-4000-8000-000000000042', '00000000-0000-4000-8000-000000000041',
     '2026-01-01T00:00:00Z')
ON CONFLICT DO NOTHING;

COMMIT;
