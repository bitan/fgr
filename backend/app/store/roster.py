"""The registrar's student register, backed by SQLite.

Why a second database: the biometric store answers "whose face is this". It is
empty on a fresh machine and can be reset between demos. The register is the
opposite - it is the list of students who *exist*, written by the registrar
before anyone stands in front of a camera, and it must not disappear when the
gallery does.

The two are joined by ``student.person_id``: roster rows carry the person id
the enrolment store assigned them, so the gate can show a name's year and
department, and the enrolment desk can tell "already enrolled" from "on the
register but never captured".

Location: ``db/roster.sqlite`` unless FACEGATE_ROSTER_DB says otherwise. The
schema and seed rows live in ``db/roster.sql`` and are applied on first use,
so a fresh checkout has a working register with no setup step.
"""

from __future__ import annotations

import os
import sqlite3
import threading
from pathlib import Path

from ..paths import REPO_ROOT

DEFAULT_DB = REPO_ROOT / "db" / "roster.sqlite"
SCHEMA_PATH = REPO_ROOT / "db" / "roster.sql"

_SELECT = """
SELECT s.student_no, s.full_name, s.year_of_study, s.status, s.person_id,
       s.enrolled_at, d.code AS department_code, d.name AS department_name
FROM student s
JOIN department d ON d.id = s.department_id
"""

_lock = threading.Lock()
_bootstrapped: set[str] = set()


def db_path() -> Path:
    raw = os.getenv("FACEGATE_ROSTER_DB")
    return Path(raw) if raw else DEFAULT_DB


def _connect() -> sqlite3.Connection:
    path = db_path()
    with _lock:
        if str(path) not in _bootstrapped:
            path.parent.mkdir(parents=True, exist_ok=True)
            conn = sqlite3.connect(path)
            try:
                conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
                conn.commit()
            finally:
                conn.close()
            _bootstrapped.add(str(path))
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _row(row: sqlite3.Row) -> dict:
    return {
        "student_no": row["student_no"],
        "full_name": row["full_name"],
        "year_of_study": row["year_of_study"],
        "status": row["status"],
        "department_code": row["department_code"],
        "department": row["department_name"],
        "person_id": row["person_id"],
        "enrolled": row["person_id"] is not None,
        "enrolled_at": row["enrolled_at"],
    }


def _score(row: sqlite3.Row, query: str, tokens: list[str]) -> int:
    """Lower is better: exact number, name prefix, word prefix, then substring."""
    name = row["full_name"].lower()
    if row["student_no"].lower().startswith(query):
        return 0
    if name.startswith(query):
        return 1
    words = name.split()
    if all(any(word.startswith(token) for word in words) for token in tokens):
        return 2
    return 3


def search(query: str, limit: int = 8) -> list[dict]:
    """Students matching what the officer has typed so far.

    Every typed token has to match somewhere: "hamdi jib" finds
    "Hamdi Mohammed Jibril", "tigabe" finds "Bitanya Tigabe", and a number
    prefix finds the student by number. Matching is per-word rather than a
    whole-string substring so a surname works without the given name.
    """
    query = " ".join(query.lower().split())
    if not query:
        return []
    tokens = query.split()
    where = " AND ".join("lower(s.full_name) LIKE ?" for _ in tokens)
    params: list[str] = [f"%{token}%" for token in tokens]
    sql = f"{_SELECT} WHERE ({where}) OR lower(s.student_no) LIKE ?"
    params.append(f"%{query}%")

    conn = _connect()
    try:
        rows = conn.execute(sql, params).fetchall()
    finally:
        conn.close()

    rows.sort(key=lambda row: (_score(row, query, tokens), row["full_name"].lower()))
    return [_row(row) for row in rows[: max(1, min(limit, 50))]]


def by_number(student_no: str) -> dict | None:
    conn = _connect()
    try:
        row = conn.execute(f"{_SELECT} WHERE lower(s.student_no) = lower(?)",
                           (student_no.strip(),)).fetchone()
    finally:
        conn.close()
    return _row(row) if row else None


def link(student_no: str, person_id: str) -> bool:
    """Record that a register row now has a person in the biometric store.

    Idempotent: enrolling the same student again keeps the original link, and
    an already-linked row cannot be stolen by a second person.
    """
    conn = _connect()
    try:
        cursor = conn.execute(
            "UPDATE student SET person_id = ?, "
            "enrolled_at = COALESCE(enrolled_at, datetime('now')) "
            "WHERE lower(student_no) = lower(?) AND (person_id IS NULL OR person_id = ?)",
            (person_id, student_no.strip(), person_id),
        )
        conn.commit()
        return cursor.rowcount > 0
    finally:
        conn.close()
