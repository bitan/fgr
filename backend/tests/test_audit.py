"""Audit chain tests.

The canonical payload format must match fn_audit_chain() in db/schema.sql. If
someone changes one side without the other, the first test here fails.
"""

from datetime import datetime, timezone

import pytest

from app.domain.audit import GENESIS_HASH, AuditChain, canonical_payload, record_hash


def test_canonical_payload_matches_the_sql_trigger():
    payload = canonical_payload(
        prev_hash="0" * 64,
        event_type="verification.decision",
        entity_id="3f0c1b7e-0000-4000-8000-000000000001",
        occurred_at=datetime(2026, 10, 18, 9, 15, 0, 123456, tzinfo=timezone.utc),
        detail_json='{"decision": "allow"}',
    )
    assert payload == (
        "0000000000000000000000000000000000000000000000000000000000000000"
        "|verification.decision"
        "|3f0c1b7e-0000-4000-8000-000000000001"
        "|2026-10-18 09:15:00.123456+00"
        '|{"decision": "allow"}'
    )


def test_first_record_links_to_genesis():
    chain = AuditChain()
    entry = chain.append("person.created", "person", "abc")
    assert entry.prev_hash == GENESIS_HASH
    assert entry.sequence_no == 1


def test_chain_links_and_verifies():
    chain = AuditChain()
    for i in range(5):
        chain.append("verification.decision", "verification_event", f"event-{i}")
    assert chain.verify() == (True, None)
    for previous, current in zip(chain.entries, chain.entries[1:]):
        assert current.prev_hash == previous.record_hash


def test_tampering_is_detected_at_the_edited_record():
    chain = AuditChain()
    for i in range(4):
        chain.append("verification.decision", "verification_event", f"event-{i}")

    tampered = chain.entries[2]
    chain.entries[2] = type(tampered)(
        sequence_no=tampered.sequence_no,
        event_type="verification.decision",
        entity_table=tampered.entity_table,
        entity_id="someone-else",          # the identity was swapped
        occurred_at=tampered.occurred_at,
        prev_hash=tampered.prev_hash,
        record_hash=tampered.record_hash,
        detail_json=tampered.detail_json,
    )
    intact, broken_at = chain.verify()
    assert intact is False
    assert broken_at == 3


def test_deleting_a_record_breaks_the_chain():
    chain = AuditChain()
    for i in range(4):
        chain.append("consent.granted", "consent", f"consent-{i}")
    del chain.entries[1]
    intact, broken_at = chain.verify()
    assert intact is False
    # sequence 2 is gone, so the first record that cannot link back is 3
    assert broken_at == 3


def test_hash_is_stable_for_the_same_input():
    when = datetime(2026, 1, 1, tzinfo=timezone.utc)
    a = record_hash(GENESIS_HASH, "consent.granted", "x", when, None)
    b = record_hash(GENESIS_HASH, "consent.granted", "x", when, None)
    assert a == b and len(a) == 64


def test_naive_datetimes_are_treated_as_utc():
    a = canonical_payload(GENESIS_HASH, "x", None, datetime(2026, 1, 1, 12, 0, 0), None)
    b = canonical_payload(GENESIS_HASH, "x", None,
                          datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc), None)
    assert a == b
