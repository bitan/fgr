"""The active challenge is measured, not asserted by the client."""

import numpy as np

from vision.challenge import head_turn


def unit(seed: int, dim: int = 512) -> np.ndarray:
    rng = np.random.default_rng(seed)
    raw = rng.normal(size=dim)
    return raw / np.linalg.norm(raw)


def test_a_real_head_turn_passes():
    result = head_turn({"yaw_deg": 3.0}, {"yaw_deg": 22.0}, unit(1), unit(1))
    assert result.passed is True
    assert result.yaw_delta_deg == 19.0


def test_movement_in_either_direction_counts():
    result = head_turn({"yaw_deg": 12.0}, {"yaw_deg": -6.0}, unit(2), unit(2))
    assert result.passed is True


def test_a_held_up_photo_has_no_movement_and_fails():
    result = head_turn({"yaw_deg": 2.0}, {"yaw_deg": 3.5}, unit(3), unit(3))
    assert result.passed is False
    assert "no head movement" in result.detail


def test_two_different_faces_are_not_a_head_turn():
    result = head_turn({"yaw_deg": 0.0}, {"yaw_deg": 30.0}, unit(4), unit(5))
    assert result.passed is False
    assert "not the same face" in result.detail


def test_thresholds_are_parameters_not_magic_numbers():
    result = head_turn({"yaw_deg": 0.0}, {"yaw_deg": 6.0}, unit(6), unit(6),
                       min_yaw_delta=5.0)
    assert result.passed is True
