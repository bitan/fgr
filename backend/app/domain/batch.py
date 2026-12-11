"""Batch enrolment: coverage, duplicates and one robust template.

The gate path enrols a student from three live frames. This is the other case:
an enrolment officer supplies 20-30 photos of one person, deliberately varied by
angle and lighting. The count matters less than the spread, so the useful
feedback is "which angles are missing", not "how many were accepted".

Everything here is pure - lists and mappings in, lists and mappings out, no I/O
and no model. That keeps the rules testable without a camera, a database or ONNX,
the same convention `policy` and `quality` follow.

The thresholds are starting points. They are calibrated against the campus
dataset in week 4; until then they are deliberately not tuned to the sample
images in this repository.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Iterable, Mapping, Sequence

YAW_BINS = ("left", "centre", "right")
PITCH_BINS = ("down", "level", "up")
LIGHT_BINS = ("dark", "even", "bright")

# A head turned more than this counts as a side shot. Eight degrees is a tight
# call on purpose: three photos at -9, 0 and +9 degrees are still basically
# frontal, and a gallery built from them is no better than one frontal photo.
YAW_SPLIT_DEG = 8.0
PITCH_SPLIT_DEG = 6.0
DARK_BELOW = 90.0
BRIGHT_ABOVE = 180.0

# Two captures this close are the same picture twice. 0.995 is above the
# same-person range we measured (0.984 for a rotated, twice-recompressed copy),
# so a genuine re-shot is never called a duplicate.
NEAR_DUPLICATE_COSINE = 0.995

# Below this similarity to the batch centre the photo is not of the same person.
# The decision threshold for admitting someone is 0.42; this sits above it
# because we are comparing one face to its own centroid, which is always higher.
OUTLIER_COSINE = 0.50
MAX_DROPPED_RATIO = 0.4


def bin_labels(yaw_deg: float, pitch_deg: float, brightness: float) -> tuple[str, ...]:
    """The bins one accepted photo covers."""
    if yaw_deg < -YAW_SPLIT_DEG:
        yaw = "left"
    elif yaw_deg > YAW_SPLIT_DEG:
        yaw = "right"
    else:
        yaw = "centre"

    if pitch_deg < -PITCH_SPLIT_DEG:
        pitch = "down"
    elif pitch_deg > PITCH_SPLIT_DEG:
        pitch = "up"
    else:
        pitch = "level"

    if brightness < DARK_BELOW:
        light = "dark"
    elif brightness > BRIGHT_ABOVE:
        light = "bright"
    else:
        light = "even"

    return (f"yaw:{yaw}", f"pitch:{pitch}", f"light:{light}")


@dataclass(frozen=True)
class Requirement:
    """One group of bins that must be covered, optionally by several of them.

    ``min_hits=1`` means "any one of these labels", ``min_hits=2`` means "at
    least two lighting conditions", which is the honest minimum for a gallery
    that has to work in the morning and at dusk.
    """

    labels: tuple[str, ...]
    min_hits: int = 1

    def satisfied_by(self, have: Iterable[str]) -> bool:
        present = set(have)
        return sum(1 for label in self.labels if label in present) >= self.min_hits

    def describe(self) -> str:
        if self.min_hits == 1:
            return self.labels[0]
        return f"{self.min_hits} of {', '.join(self.labels)}"


# Both sides plus a frontal shot, and two lighting conditions. Pitch is reported
# but not required: forcing "look up" and "look down" photos makes the operator's
# job harder for very little gain, and the quality gate already rejects extreme
# pitch.
REQUIREMENTS: tuple[Requirement, ...] = (
    Requirement(("yaw:left",)),
    Requirement(("yaw:centre",)),
    Requirement(("yaw:right",)),
    Requirement(("light:dark", "light:even", "light:bright"), min_hits=2),
)


def coverage(reports: Sequence[Mapping[str, float]]) -> dict:
    """What the accepted photos so far cover, and what is still missing.

    ``reports`` are the per-photo quality mappings already stored on each
    sample, so this needs no extra bookkeeping: yaw, pitch and brightness come
    from the same measurement the quality gate used.
    """
    have: set[str] = set()
    counts = {prefix: {name: 0 for name in bins}
              for prefix, bins in (("yaw", YAW_BINS), ("pitch", PITCH_BINS),
                                   ("light", LIGHT_BINS))}

    for report in reports:
        labels = bin_labels(
            float(report.get("yaw_deg") or 0.0),
            float(report.get("pitch_deg") or 0.0),
            float(report.get("brightness") or 0.0),
        )
        for label in labels:
            prefix, name = label.split(":", 1)
            have.add(label)
            counts[prefix][name] += 1

    missing = [req.describe() for req in REQUIREMENTS if not req.satisfied_by(have)]

    return {
        "have": sorted(have),
        "missing": missing,
        "complete": not missing,
        "counts": counts,
    }


def _normalise(vector: Sequence[float]) -> list[float]:
    norm = math.sqrt(sum(v * v for v in vector))
    if norm == 0.0:
        raise ValueError("embedding has zero norm")
    return [v / norm for v in vector]


def _dot(a: Sequence[float], b: Sequence[float]) -> float:
    return sum(x * y for x, y in zip(a, b))


def cosine(a: Sequence[float], b: Sequence[float]) -> float:
    """Cosine similarity of two already-normalised-or-not vectors."""
    return _dot(_normalise(a), _normalise(b))


def near_duplicate_pairs(vectors: Sequence[Sequence[float]],
                         threshold: float = NEAR_DUPLICATE_COSINE) -> list[dict]:
    """Pairs of captures that are effectively the same photo.

    An operator dropping in a folder of 30 pictures will include bursts. Those
    are wasted slots - they add nothing to the template and they make the
    accepted count flatter the real coverage - so they are reported with both
    indices and the similarity that triggered it.
    """
    normalised = [_normalise(v) for v in vectors]
    pairs = []
    for i in range(len(normalised)):
        for j in range(i + 1, len(normalised)):
            score = _dot(normalised[i], normalised[j])
            if score >= threshold:
                pairs.append({"a": i, "b": j, "cosine": round(score, 4)})
    return pairs


class BatchInconsistent(ValueError):
    """The photos are not one person.

    Carries the evidence rather than only a message: a human has to rule on this
    batch later, and by then the photos themselves have been purged. Which photo
    the comparison was anchored on, and how close every other one was to it, is
    the whole case for or against enrolling from the agreeing group.
    """

    def __init__(self, message: str, similarities: Sequence[float],
                 kept: Sequence[int], dropped: Sequence[int], medoid_index: int):
        super().__init__(message)
        self.similarities = tuple(similarities)
        self.kept = tuple(kept)
        self.dropped = tuple(dropped)
        self.medoid_index = medoid_index

    def evidence(self) -> dict:
        """The detail a review row stores (photo numbers are 1-based)."""
        return {
            "anchor_photo": self.medoid_index + 1,
            "photos": [{"photo": i + 1, "cosine": round(score, 4)}
                       for i, score in enumerate(self.similarities)],
            "agreeing": [i + 1 for i in self.kept],
            "disagreeing": [i + 1 for i in self.dropped],
            "threshold": OUTLIER_COSINE,
        }


def similarities_to_medoid(vectors: Sequence[Sequence[float]]) -> tuple[int, tuple[float, ...]]:
    """The photo most similar to all the others, and every photo's score to it.

    The mean pairwise similarity picks a representative frontal shot rather than
    a vector that is the average of everyone in the batch - which is what makes
    the outlier test below work at all on a mixed upload.
    """
    normalised = [_normalise(v) for v in vectors]
    count = len(normalised)
    mean_similarity = [
        sum(_dot(normalised[i], normalised[j]) for j in range(count) if j != i) / (count - 1)
        for i in range(count)
    ]
    medoid_index = max(range(count), key=lambda i: mean_similarity[i])
    medoid = normalised[medoid_index]
    return medoid_index, tuple(_dot(v, medoid) for v in normalised)


@dataclass(frozen=True)
class BatchTemplate:
    template: list[float]
    kept: tuple[int, ...]
    dropped: tuple[int, ...]
    similarities: tuple[float, ...]
    medoid_index: int


def robust_template(vectors: Sequence[Sequence[float]],
                    floor: float = OUTLIER_COSINE,
                    max_dropped_ratio: float = MAX_DROPPED_RATIO) -> BatchTemplate:
    """Centroid of the photos that agree, with the disagreeing ones dropped.

    Agreement is measured against the *medoid* - the photo most similar to all
    the others - not against the average. That distinction matters for a mixed
    upload: comparing to the mean of two different people makes both groups look
    half-right (cosine ~0.7 for two equal clusters in high dimensions), so a
    midpoint centroid passes every check while matching nobody at the gate.
    Against a medoid, the half that is not the same person scores near zero and
    is dropped, which is what makes the guard below work at all.

    Raises BatchInconsistent rather than silently shipping a suspect template: a
    batch that is mostly outliers is a mixed-up upload, and a person enrolled
    from it would fail at the gate for months before anyone noticed. The
    exception carries the per-photo evidence, because the registrar who rules on
    it sees the photos only while they are still inside the retention window.
    """
    if len(vectors) < 3:
        raise ValueError("at least 3 accepted photos are required to build a template")

    normalised = [_normalise(v) for v in vectors]
    count = len(normalised)
    medoid_index, similarities = similarities_to_medoid(vectors)
    kept = tuple(i for i, score in enumerate(similarities) if score >= floor)
    dropped = tuple(i for i, score in enumerate(similarities) if score < floor)

    if len(kept) < 3:
        raise BatchInconsistent(
            f"only {len(kept)} of {count} photos look like the same person",
            similarities, kept, dropped, medoid_index)

    if len(dropped) > max_dropped_ratio * count:
        raise BatchInconsistent(
            f"{len(dropped)} of {count} photos disagree with the rest - "
            "this batch looks like more than one person",
            similarities, kept, dropped, medoid_index)

    template = _normalise([sum(normalised[i][dim] for i in kept) / len(kept)
                           for dim in range(len(normalised[0]))])

    return BatchTemplate(template=template, kept=kept, dropped=dropped,
                         similarities=tuple(round(s, 4) for s in similarities),
                         medoid_index=medoid_index)
