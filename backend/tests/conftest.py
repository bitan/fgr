"""Shared test setup.

The API tests are written once and run against both repositories:

  FACEGATE_STORE=memory    (default) nothing to install
  FACEGATE_STORE=postgres  a real database, db/schema.sql applied

Both modes get an empty store before every test. In postgres mode the reset also
re-applies db/seed.sql, so reference data (policies, keys, model versions, the
decision policy, gate 1) is present whatever ran before.

The identities the dev auth headers name are created in postgres mode only: the
schema has real foreign keys, and a consent cannot exist without a person.
"""

import pytest
from sqlalchemy import text

from app.config import settings
from app.store import get_store, reset_store

# The three principal ids the tests use: a student, a gatekeeper, an auditor.
TEST_PEOPLE = (
    ("11111111-1111-4111-8111-111111111111", "Student One", "student"),
    ("22222222-2222-4222-8222-222222222222", "Gatekeeper Two", "staff"),
    ("33333333-3333-4333-8333-333333333333", "Auditor Three", "staff"),
)


def _seed_people() -> None:
    store = get_store()
    with store.engine.begin() as connection:
        for person_id, name, person_type in TEST_PEOPLE:
            connection.execute(
                text("""INSERT INTO person (id, full_name, person_type)
                        VALUES (CAST(:id AS uuid), :name, :type)
                        ON CONFLICT (id) DO NOTHING"""),
                {"id": person_id, "name": name, "type": person_type},
            )


@pytest.fixture(autouse=True)
def clean_store():
    reset_store()
    if settings.store == "postgres":
        _seed_people()
    yield
    reset_store()
