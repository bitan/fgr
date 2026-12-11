"""The gate decision, as a pure function.

Pure means: no database, no clock, no network, no randomness. It is the one
piece of logic that decides whether a student is let in, so it is kept small,
explicit and fully unit tested (backend/tests/test_policy.py).

Rules, in order:
  1. quality gate      - an unusable frame never reaches the model
  2. liveness missing  - without a PAD score the answer is review, never allow
  3. liveness          - a spoof is a deny, not a review
  4. active challenge  - when policy requires it and it did not pass
  5. threshold         - best match must be good enough
  6. margin            - best match must beat the runner-up, which is what
                         stops lookalike false accepts
  anything else        - allow

`liveness_score=None` means "not measured", which is a different statement
from "measured as live". Treating the two the same is how a system ends up
auto-admitting photos, so None routes to review.
"""

from dataclasses import dataclass
from enum import Enum


class Decision(str, Enum):
    ALLOW = "allow"
    DENY = "deny"
    REVIEW = "review"


class Reason(str, Enum):
    OK = "ok"
    POOR_QUALITY = "poor_quality"
    LIVENESS_UNAVAILABLE = "liveness_unavailable"
    LIVENESS_FAILED = "liveness_failed"
    CHALLENGE_FAILED = "challenge_failed"
    LOW_LIVENESS = "low_liveness"
    BELOW_THRESHOLD = "below_threshold"
    AMBIGUOUS_MATCH = "ambiguous_match"
    NO_MATCH = "no_match"


@dataclass(frozen=True)
class Policy:
    """The operating point, mirrored by the decision_policy table."""

    threshold: float
    margin: float
    pad_threshold: float
    require_active_challenge: bool = True
    min_quality: float = 0.50

    def __post_init__(self):
        for name in ("threshold", "margin", "pad_threshold", "min_quality"):
            value = getattr(self, name)
            if not 0.0 <= value <= 1.0:
                raise ValueError(f"{name} must be between 0 and 1, got {value}")


@dataclass(frozen=True)
class Candidate:
    person_id: str
    score: float


@dataclass(frozen=True)
class Outcome:
    decision: Decision
    reason: Reason
    person_id: str | None
    score: float | None
    runner_up: float | None
    margin: float | None

    @property
    def allowed(self) -> bool:
        return self.decision is Decision.ALLOW


def decide(
    policy: Policy,
    candidates: list[Candidate],
    quality_score: float,
    liveness_score: float | None,
    challenge_passed: bool | None = None,
) -> Outcome:
    """Return the gate decision for one verification attempt."""

    if quality_score < policy.min_quality:
        return Outcome(Decision.REVIEW, Reason.POOR_QUALITY, None, None, None, None)

    if liveness_score is None:
        # Not measured is not the same as measured live.
        return Outcome(Decision.REVIEW, Reason.LIVENESS_UNAVAILABLE, None, None, None, None)

    if liveness_score < policy.pad_threshold:
        return Outcome(Decision.DENY, Reason.LIVENESS_FAILED, None, None, None, None)

    if policy.require_active_challenge and challenge_passed is False:
        return Outcome(Decision.DENY, Reason.CHALLENGE_FAILED, None, None, None, None)

    if not candidates:
        return Outcome(Decision.DENY, Reason.NO_MATCH, None, None, None, None)

    ranked = sorted(candidates, key=lambda c: c.score, reverse=True)
    best = ranked[0]
    runner_up = ranked[1].score if len(ranked) > 1 else None
    gap = (best.score - runner_up) if runner_up is not None else None

    if best.score < policy.threshold:
        return Outcome(Decision.DENY, Reason.BELOW_THRESHOLD, best.person_id,
                       best.score, runner_up, gap)

    if gap is not None and gap < policy.margin:
        return Outcome(Decision.REVIEW, Reason.AMBIGUOUS_MATCH, best.person_id,
                       best.score, runner_up, gap)

    return Outcome(Decision.ALLOW, Reason.OK, best.person_id, best.score, runner_up, gap)
