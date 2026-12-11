"""Repository tests. The same invariants are expected of the PostgreSQL
implementation, which is why the interface is shared.
"""

import math
import random

import pytest

from app.store.memory import MemoryRepository, Sample


def unit(seed: int, dim: int = 512) -> list[float]:
    rng = random.Random(seed)
    raw = [rng.gauss(0, 1) for _ in range(dim)]
    norm = math.sqrt(sum(v * v for v in raw))
    return [v / norm for v in raw]


@pytest.fixture()
def repo():
    return MemoryRepository()


def enrol(repo, name="Student One"):
    person = repo.create_person(name)
    consent = repo.record_consent(person.id, "enrolment-v1", "enrolment")
    session = repo.open_enrolment(person.id, consent.id)
    for i in range(3):
        repo.add_sample(session.id, Sample(index=i + 1, quality={"score": 1.0},
                                           asset_key=f"k{i}", accepted=True))
    template = repo.submit_enrolment(session.id, unit(1))
    return person, template


def test_enrolment_stores_one_active_template(repo):
    person, template = enrol(repo)
    assert template.person_id == person.id
    assert template.status == "active"
    assert repo.search(unit(1), top_k=1)[0].person_id == person.id


def test_search_ranks_similar_embeddings_first(repo):
    enrol(repo)
    other = repo.create_person("Student Two")
    consent = repo.record_consent(other.id, "enrolment-v1", "enrolment")
    session = repo.open_enrolment(other.id, consent.id)
    for i in range(3):
        repo.add_sample(session.id, Sample(index=i + 1, quality={}, asset_key=f"m{i}",
                                           accepted=True))
    repo.submit_enrolment(session.id, unit(2))

    noisy_probe = [0.99 * a + 0.01 * b for a, b in zip(unit(2), unit(99))]
    results = repo.search(noisy_probe, top_k=2)
    assert results[0].person_id == other.id
    assert results[0].score > 0.95


def test_no_templates_means_no_candidates(repo):
    assert repo.search(unit(7), top_k=5) == []


def test_re_enrolment_retires_the_previous_template(repo):
    person, first = enrol(repo)
    consent = repo.record_consent(person.id, "enrolment-v1", "enrolment")
    session = repo.open_enrolment(person.id, consent.id)
    for i in range(3):
        repo.add_sample(session.id, Sample(index=i + 1, quality={}, asset_key=f"n{i}",
                                           accepted=True))
    second = repo.submit_enrolment(session.id, unit(3))

    active = [t for t in repo.templates.values() if t.status == "active"]
    assert len(active) == 1
    assert active[0].id == second.id
    assert repo.templates[first.id].status == "retired"


def test_too_few_accepted_samples_is_refused(repo):
    person = repo.create_person("Sparse Enrolment")
    consent = repo.record_consent(person.id, "enrolment-v1", "enrolment")
    session = repo.open_enrolment(person.id, consent.id)
    repo.add_sample(session.id, Sample(index=1, quality={}, asset_key="a", accepted=True))
    with pytest.raises(ValueError, match="3 accepted samples"):
        repo.submit_enrolment(session.id, unit(4))


def test_enrolment_requires_live_consent(repo):
    person = repo.create_person("No Consent")
    with pytest.raises(ValueError, match="active consent"):
        repo.open_enrolment(person.id, "00000000-0000-0000-0000-000000000000")


def test_consent_belongs_to_one_person(repo):
    a = repo.create_person("A")
    b = repo.create_person("B")
    consent = repo.record_consent(a.id, "enrolment-v1", "enrolment")
    with pytest.raises(ValueError, match="another person"):
        repo.open_enrolment(b.id, consent.id)


def test_withdrawal_revokes_templates(repo):
    person, template = enrol(repo)
    repo.record_consent(person.id, "gate-v1", "gate_verification")
    revoked = repo.withdraw_consent(person.id, "gate_verification")
    assert revoked == 1
    assert repo.templates[template.id].status == "revoked"
    assert repo.search(unit(1), top_k=5) == []


def test_event_uuids_are_idempotency_keys(repo):
    repo.record_event("uuid-1", None, "deny", "no_match", None, offline=False)
    with pytest.raises(ValueError, match="duplicate event_uuid"):
        repo.record_event("uuid-1", None, "deny", "no_match", None, offline=False)


def test_every_action_lands_in_the_audit_chain(repo):
    person, _ = enrol(repo)
    repo.record_event("uuid-2", person.id, "allow", "ok", 0.9, offline=False)
    intact, broken = repo.audit.verify()
    assert intact and broken is None
    assert [e.event_type for e in repo.audit.entries][:2] == ["person.created", "consent.granted"]
    assert repo.audit.entries[-1].event_type == "verification.decision"
