"""Build db/roster.sqlite from db/roster.sql.

Run from anywhere:

    python db/build_roster.py            # create or top up the register
    python db/build_roster.py --print    # show what is in it

The API applies the same script on first use, so this is only needed when the
file has to exist before the server starts (packaging, an inspection with any
SQLite browser) or when the seed rows were edited.
"""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCHEMA = HERE / "roster.sql"
DB = HERE / "roster.sqlite"


def build(db: Path = DB) -> Path:
    db.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(db)
    try:
        connection.executescript(SCHEMA.read_text(encoding="utf-8"))
        connection.commit()
    finally:
        connection.close()
    return db


def show(db: Path = DB) -> None:
    connection = sqlite3.connect(db)
    connection.row_factory = sqlite3.Row
    try:
        rows = connection.execute(
            "SELECT s.student_no, s.full_name, d.name AS department, "
            "s.year_of_study, s.status, s.person_id FROM student s "
            "JOIN department d ON d.id = s.department_id ORDER BY s.student_no"
        ).fetchall()
    finally:
        connection.close()
    print(f"{db} ({len(rows)} students)")
    for row in rows:
        enrolled = "enrolled" if row["person_id"] else "not enrolled"
        print(f"  {row['student_no']:<10} {row['full_name']:<24} "
              f"{row['department']} year {row['year_of_study']}  {enrolled}")


if __name__ == "__main__":
    path = build()
    print(f"built {path}")
    if "--print" in sys.argv:
        show(path)
