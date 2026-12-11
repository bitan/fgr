"""Metric tests on hand-computable matrices.

Each case is small enough to verify by hand, which is the point: if these
numbers are wrong, every result in the report is wrong.
"""

import numpy as np
import pytest

from training.metrics import (
    apcer_bpcer, eer, far_at_threshold, frr_at_threshold, pad_threshold_at_bpcer,
    tar_at_far, top1,
)


def test_perfect_separation_gives_full_tar_and_zero_far():
    # two probes, two gallery columns: each probe matches only its own column
    scores = np.array([[0.9, 0.1], [0.2, 0.8]])
    labels = np.array([0, 1])
    gallery = np.array([0, 1])
    point = tar_at_far(scores, labels, gallery, far_target=0.0)
    assert point.tar == 1.0
    assert point.far == 0.0
    assert top1(scores, labels, gallery) == 1.0


def test_top1_detects_a_swapped_match():
    scores = np.array([[0.4, 0.8]])   # probe of identity 0 closest to identity 1
    assert top1(scores, np.array([0]), np.array([0, 1])) == 0.0


def test_tar_at_far_picks_the_best_eligible_threshold():
    # genuine 0.8, impostor 0.3: any threshold in (0.3, 0.8] gives TAR 1, FAR 0
    scores = np.array([[0.8, 0.3], [0.75, 0.28]])
    labels = np.array([0, 0])
    gallery = np.array([0, 1])
    point = tar_at_far(scores, labels, gallery, far_target=0.0)
    assert point.tar == 1.0 and point.far == 0.0
    assert 0.3 < point.threshold <= 0.75


def test_threshold_helpers_agree_with_the_matrix():
    scores = np.array([[0.9, 0.4], [0.6, 0.2]])
    labels = np.array([0, 0])
    gallery = np.array([0, 1])
    # genuine: 0.9 and 0.6; impostor: 0.4 and 0.2
    assert frr_at_threshold(scores, labels, gallery, 0.5) == 0.0
    assert frr_at_threshold(scores, labels, gallery, 0.7) == 0.5
    assert far_at_threshold(scores, labels, gallery, 0.5) == 0.0
    assert far_at_threshold(scores, labels, gallery, 0.3) == 0.5


def test_eer_is_zero_for_separable_data_and_high_for_overlap():
    separated = np.array([[0.9, 0.1], [0.8, 0.2]])
    labels = np.array([0, 0])
    gallery = np.array([0, 1])
    assert eer(separated, labels, gallery) == pytest.approx(0.0, abs=0.01)

    overlapping = np.array([[0.5, 0.5], [0.5, 0.5]])
    assert eer(overlapping, labels, gallery) > 0.4


def test_metrics_refuse_a_degenerate_matrix():
    with pytest.raises(ValueError):
        tar_at_far(np.array([[0.5]]), np.array([0]), np.array([0]), far_target=0.0)


def test_pad_errors_are_the_two_failure_modes():
    bona = np.array([0.9, 0.85, 0.4])
    attack = np.array([0.2, 0.3, 0.95])
    apcer, bpcer = apcer_bpcer(bona, attack, threshold=0.6)
    assert apcer == pytest.approx(1 / 3)   # one attack got through
    assert bpcer == pytest.approx(1 / 3)   # one genuine user was rejected


def test_pad_threshold_respects_the_bpcer_budget():
    bona = np.array([0.9, 0.8, 0.7])
    attack = np.array([0.2, 0.3, 0.75])
    threshold, apcer = pad_threshold_at_bpcer(bona, attack, bpcer_target=0.0)
    assert threshold > 0.3
    assert apcer == pytest.approx(1 / 3)
