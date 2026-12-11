-- =====================================================================
-- FaceGate enrolment register - SQLite
--
-- The register answers "who is supposed to be enrolled", not "whose face is
-- this". It exists before anybody is photographed and must survive the
-- biometric store being wiped, so it is its own small relational database
-- rather than a table in the operational store.
--
-- Apply:  python db/build_roster.py       (writes db/roster.sqlite)
--
-- Two tables, no repeating groups: a student has exactly one department and
-- one year of study, and the department name lives once in `department`
-- instead of on every row.
-- =====================================================================

PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS department (
    id    INTEGER PRIMARY KEY,
    code  TEXT NOT NULL UNIQUE,
    name  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS student (
    -- The number on the student card, e.g. 0248/15. It is the natural key:
    -- two rows with the same number would split one student's face across
    -- two identities.
    student_no     TEXT PRIMARY KEY CHECK (length(trim(student_no)) > 0),
    full_name      TEXT NOT NULL CHECK (length(trim(full_name)) > 0),
    department_id  INTEGER NOT NULL REFERENCES department(id) ON DELETE RESTRICT,
    year_of_study  INTEGER NOT NULL CHECK (year_of_study BETWEEN 1 AND 7),
    status         TEXT NOT NULL DEFAULT 'active'
                   CHECK (status IN ('active', 'suspended', 'graduated', 'withdrawn')),
    -- Filled in when the registrar enrols the student: the person id in the
    -- biometric store (memory or PostgreSQL). Null means "on the register,
    -- not yet photographed", which is exactly what the enrolment desk wants
    -- to know. Deliberately not a foreign key - it points into another
    -- database.
    person_id      TEXT UNIQUE,
    enrolled_at    TEXT,
    created_at     TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS student_name_idx       ON student (full_name COLLATE NOCASE);
CREATE INDEX IF NOT EXISTS student_department_idx ON student (department_id);

-- ---------------------------------------------------------------------
-- Reference data
-- ---------------------------------------------------------------------
INSERT OR IGNORE INTO department (id, code, name) VALUES
    (1, 'SWE', 'Software Engineering');

-- ---------------------------------------------------------------------
-- Fifth-year Software Engineering students
-- ---------------------------------------------------------------------
INSERT OR IGNORE INTO student (student_no, full_name, department_id, year_of_study) VALUES
    ('0248/15', 'Bitanya Tigabe',        1, 5),
    ('0766/15', 'Mohammed Elias',        1, 5),
    ('0178/15', 'Awel Husen',            1, 5),
    ('5307/16', 'Raeey Nega',            1, 5),
    ('0505/15', 'Hamdi Mohammed Jibril', 1, 5),
    ('0546/15', 'Heyru Jemal',           1, 5);
