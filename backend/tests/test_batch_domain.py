"""Batch enrolment rules.

These are the decisions that need no camera and no database: which angles a
batch covers, which photos are the same shot twice, and which one is not the
person at all. The API tests then only have to prove the wiring.
"""

import math
import random

import pytest

from app.domain import batch


def unit(seed: int, dim: int = 512) -> list[float]:
    rng = random.Random(seed)
    raw = [rng.gauss(0, 1) for _ in range(dim)]
    norm = math.sqrt(sum(v * v for v in raw))
    return [v / norm for v in raw]


def blend(base, other, weight):
    return [b * (1 - weight) + o * weight for b, o in zip(base, other)]


def varied(seed: int, weight: float = 0.25):
    """The same face with a different pose/capture, close but not identical.

    Every capture shares one base vector (the person) and adds a different
    off-axis component (the pose), which is what an ordinary 30-photo batch looks
    like in embedding space.
    """
    return blend(unit(1), unit(seed + 5000), weight)


def report(yaw=0.0, pitch=0.0, brightness=130.0):
    return {"yaw_deg": yaw, "pitch_deg": pitch, "brightness": brightness}


# ---------------------------------------------------------------- bins
def test_yaw_bins_split_on_the_documented_angle():
    assert batch.bin_labels(-8.1, 0.0, 130.0)[0] == "yaw:left"
    assert batch.bin_labels(-8.0, 0.0, 130.0)[0] == "yaw:centre"
    assert batch.bin_labels(8.1, 0.0, 130.0)[0] == "yaw:right"


def test_pitch_and_light_bins():
    assert batch.bin_labels(0.0, -6.1, 130.0)[1] == "pitch:down"
    assert batch.bin_labels(0.0, 6.1, 130.0)[1] == "pitch:up"
    assert batch.bin_labels(0.0, 0.0, 130.0)[1] == "pitch:level"

    assert batch.bin_labels(0.0, 0.0, 89.9)[2] == "light:dark"
    assert batch.bin_labels(0.0, 0.0, 90.0)[2] == "light:even"
    assert batch.bin_labels(0.0, 0.0, 180.1)[2] == "light:bright"


# ---------------------------------------------------------------- coverage
def test_frontal_batch_only_is_reported_incomplete():
    coverage = batch.coverage([report() for _ in range(20)])

    assert coverage["complete"] is False
    assert "yaw:left" in coverage["missing"]
    assert "yaw:right" in coverage["missing"]
    assert coverage["counts"]["yaw"]["centre"] == 20


def test_turned_and_mixed_light_batch_is_complete():
    coverage = batch.coverage([
        report(yaw=-22.0, brightness=70.0),
        report(yaw=0.0, brightness=130.0),
        report(yaw=22.0, brightness=200.0),
    ])

    assert coverage["complete"] is True
    assert coverage["missing"] == []
    assert coverage["counts"]["yaw"] == {"left": 1, "centre": 1, "right": 1}
    assert coverage["counts"]["light"] == {"dark": 1, "even": 1, "bright": 1}


def test_single_lighting_condition_is_still_incomplete():
    coverage = batch.coverage([
        report(yaw=-22.0), report(yaw=0.0), report(yaw=22.0),
    ])

    assert coverage["complete"] is False
    assert any(m.startswith("2 of light:") for m in coverage["missing"])


# ---------------------------------------------------------------- duplicates
def test_identical_captures_are_reported_as_one_pair():
    vector = unit(1)
    pairs = batch.near_duplicate_pairs([vector, vector, unit(2)])

    assert len(pairs) == 1
    assert pairs[0] == {"a": 0, "b": 1, "cosine": 1.0}


def test_genuinely_different_captures_are_not_duplicates():
    vectors = [varied(i) for i in range(6)]
    assert batch.near_duplicate_pairs(vectors) == []


# ---------------------------------------------------------------- template
def test_outlier_photo_is_dropped_from_the_template():
    majority = [varied(i) for i in range(6)]
    impostor = unit(999)

    built = batch.robust_template(majority + [impostor])

    assert built.dropped == (6,)
    assert built.kept == tuple(range(6))
    assert built.medoid_index in range(6)
    assert batch.cosine(built.template, majority[0]) > 0.95


def test_template_is_a_unit_vector():
    built = batch.robust_template([varied(i) for i in range(5)])
    norm = math.sqrt(sum(v * v for v in built.template))
    assert norm == pytest.approx(1.0, abs=1e-9)


def test_template_of_one_person_centres_between_the_poses():
    poses = [varied(i) for i in range(8)]
    built = batch.robust_template(poses)

    # Every photo agrees with the medoid, so nothing is excluded.
    assert built.dropped == ()
    assert len(built.kept) == 8


# ---------------------------------------------------------------- refusals
def test_two_photos_are_not_a_template():
    with pytest.raises(ValueError, match="at least 3"):
        batch.robust_template([varied(1), varied(2)])


def test_batch_of_unrelated_photos_is_refused():
    """Three of one person and three of another is an operator mistake, not a gallery."""
    with pytest.raises(ValueError, match="more than one person"):
        batch.robust_template([varied(i) for i in range(3)] + [unit(500 + i) for i in range(3)])


def test_batch_with_nothing_in_common_is_refused():
    with pytest.raises(ValueError, match="same person"):
        batch.robust_template([unit(i) for i in range(5)])
