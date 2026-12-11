"""The decision function is the part that can refuse a student, so it gets the
most tests. Each rule has a passing case and a failing case.
"""

import pytest

from app.domain.policy import Candidate, Decision, Policy, Reason, decide

POLICY = Policy(threshold=0.45, margin=0.05, pad_threshold=0.6, require_active_challenge=True,
                min_quality=0.5)


def test_allows_a_clear_match():
    out = decide(POLICY, [Candidate("p1", 0.72), Candidate("p2", 0.30)], 0.95, 0.95, True)
    assert out.decision is Decision.ALLOW
    assert out.reason is Reason.OK
    assert out.person_id == "p1"
    assert out.margin == pytest.approx(0.42)


def test_denies_below_threshold():
    out = decide(POLICY, [Candidate("p1", 0.44), Candidate("p2", 0.10)], 0.9, 0.9, True)
    assert out.decision is Decision.DENY
    assert out.reason is Reason.BELOW_THRESHOLD


def test_reviews_an_ambiguous_match():
    # top-1 passes the threshold but is too close to top-2: lookalike risk.
    out = decide(POLICY, [Candidate("p1", 0.61), Candidate("p2", 0.59)], 0.9, 0.9, True)
    assert out.decision is Decision.REVIEW
    assert out.reason is Reason.AMBIGUOUS_MATCH


def test_margin_rule_does_not_block_a_single_candidate():
    out = decide(POLICY, [Candidate("p1", 0.61)], 0.9, 0.9, True)
    assert out.decision is Decision.ALLOW
    assert out.runner_up is None


def test_unmeasured_liveness_is_a_review_never_an_allow():
    # None means "not measured"; it must never read as "measured live".
    out = decide(POLICY, [Candidate("p1", 0.99)], 0.95, None, True)
    assert out.decision is Decision.REVIEW
    assert out.reason is Reason.LIVENESS_UNAVAILABLE
    assert out.person_id is None
    assert out.score is None


def test_denies_a_spoof_before_it_reaches_the_gallery():
    out = decide(POLICY, [Candidate("p1", 0.99)], 0.9, 0.20, True)
    assert out.decision is Decision.DENY
    assert out.reason is Reason.LIVENESS_FAILED
    assert out.score is None  # a reject must not leak a match score


def test_denies_when_the_active_challenge_fails():
    out = decide(POLICY, [Candidate("p1", 0.99)], 0.9, 0.95, False)
    assert out.decision is Decision.DENY
    assert out.reason is Reason.CHALLENGE_FAILED


def test_challenge_can_be_waived_by_policy():
    relaxed = Policy(threshold=0.45, margin=0.05, pad_threshold=0.6,
                     require_active_challenge=False)
    out = decide(relaxed, [Candidate("p1", 0.9)], 0.9, 0.9, None)
    assert out.decision is Decision.ALLOW


def test_poor_quality_goes_to_review_not_deny():
    # A blurry frame is not an attack; sending it to review keeps the student moving.
    out = decide(POLICY, [Candidate("p1", 0.9)], 0.30, 0.95, True)
    assert out.decision is Decision.REVIEW
    assert out.reason is Reason.POOR_QUALITY


def test_no_candidates_is_a_deny():
    out = decide(POLICY, [], 0.9, 0.9, True)
    assert out.decision is Decision.DENY
    assert out.reason is Reason.NO_MATCH


def test_boundary_scores_are_inclusive():
    out = decide(POLICY, [Candidate("p1", 0.45)], 0.5, 0.6, True)
    assert out.decision is Decision.ALLOW


@pytest.mark.parametrize("field,value", [("threshold", 1.5), ("margin", -0.1),
                                         ("pad_threshold", 2.0), ("min_quality", -1)])
def test_policy_rejects_impossible_values(field, value):
    kwargs = dict(threshold=0.45, margin=0.05, pad_threshold=0.6, min_quality=0.5)
    kwargs[field] = value
    with pytest.raises(ValueError):
        Policy(**kwargs)
