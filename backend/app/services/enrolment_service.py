"""Enrolment orchestration.

Three decisions live here, all of them testable without a database:

  * a sample is only remembered if the quality gate accepted it, so one bad
    photo cannot drag the averaged template towards the wrong identity;
  * the template is the mean of the accepted embeddings, re-normalised, which
    is the cheapest way to buy robustness;
  * a 1:N duplicate check runs before a registrar ever sees the record, and
    the outcome is a review, never an automatic reject - siblings and twins
    exist and a false reject at enrolment is a support ticket for a month.

Embeddings for open sessions are held in a bounded in-process cache. In the
deployed system they are written to the sample row at capture time; this keeps
the scaffold runnable while the schema stays the source of truth.
"""

from collections import OrderedDict

from ..domain.policy import Candidate, Policy, decide
from ..domain.quality import QualityThresholds, QualityReport, assess
from ..store.memory import normalise


class EnrolmentService:
    def __init__(self, thresholds: QualityThresholds | None = None, max_open: int = 500,
                 duplicate_threshold: float = 0.50):
        self.thresholds = thresholds or QualityThresholds()
        self.max_open = max_open
        self.duplicate_threshold = duplicate_threshold
        self._embeddings: "OrderedDict[str, list[list[float]]]" = OrderedDict()

    # ---------------- capture ----------------
    def assess_capture(self, **kwargs) -> QualityReport:
        return assess(thresholds=self.thresholds, **kwargs)

    def remember(self, session_id: str, embedding: list[float]) -> int:
        embeddings = self._embeddings.setdefault(session_id, [])
        embeddings.append(normalise(embedding))
        while len(self._embeddings) > self.max_open:
            self._embeddings.popitem(last=False)
        return len(embeddings)

    def accepted_count(self, session_id: str) -> int:
        return len(self._embeddings.get(session_id, []))

    def average(self, session_id: str) -> list[float]:
        embeddings = self._embeddings.get(session_id, [])
        if not embeddings:
            raise ValueError("no accepted samples for this session")
        width = len(embeddings[0])
        if any(len(e) != width for e in embeddings):
            raise ValueError("inconsistent embedding dimensions")
        mean = [sum(e[i] for e in embeddings) / len(embeddings) for i in range(width)]
        return normalise(mean)

    def forget(self, session_id: str) -> None:
        self._embeddings.pop(session_id, None)

    # ---------------- duplicate check ----------------
    def duplicate_check(self, candidates: list[Candidate]) -> dict:
        if not candidates:
            return {"duplicate": False, "person_id": None, "score": None}
        best = max(candidates, key=lambda c: c.score)
        if best.score >= self.duplicate_threshold:
            return {"duplicate": True, "person_id": best.person_id, "score": best.score,
                    "action": "registrar_review"}
        return {"duplicate": False, "person_id": best.person_id, "score": best.score}

    @staticmethod
    def policy(settings) -> Policy:
        return Policy(threshold=settings.default_threshold,
                      margin=settings.default_margin,
                      pad_threshold=settings.default_pad_threshold,
                      require_active_challenge=settings.require_active_challenge,
                      min_quality=settings.min_quality)
