"""Alignment tests.

The reference template and the warp are the difference between a 99% model and
a 90% deployment, so the maths is pinned here rather than eyeballed on a photo.
"""

import numpy as np
import pytest

from vision.align import (
    ARCFACE_REFERENCE, align_face, estimate_similarity, landmark_landing_error,
    reference_for, umeyama,
)


def test_umeyama_recovers_a_known_similarity_transform():
    src = np.array([[0, 0], [10, 0], [10, 10], [0, 10], [5, 5]], dtype=np.float64)
    angle = np.radians(30.0)
    scale = 1.3
    rotation = np.array([[np.cos(angle), -np.sin(angle)],
                         [np.sin(angle), np.cos(angle)]])
    translation = np.array([10.0, -5.0])
    dst = (scale * rotation @ src.T).T + translation

    matrix = umeyama(src, dst)
    expected = np.hstack([scale * rotation, translation.reshape(2, 1)])
    assert np.allclose(matrix, expected, atol=1e-8)


def test_umeyama_rejects_mismatched_point_sets():
    with pytest.raises(ValueError):
        umeyama(np.zeros((5, 2)), np.zeros((4, 2)))


def test_align_face_lands_the_landmarks_on_the_template():
    image = np.full((240, 240, 3), 128, dtype=np.uint8)
    landmarks = (ARCFACE_REFERENCE * 1.5 + np.array([40.0, 30.0])).astype(np.float32)

    aligned, matrix = align_face(image, landmarks)
    warped = np.array([matrix[:, :2] @ point + matrix[:, 2] for point in landmarks])

    assert aligned.shape == (112, 112, 3)
    assert landmark_landing_error(warped) < 1e-3


def test_align_face_is_invariant_to_translation_and_scale():
    image = np.zeros((400, 400, 3), dtype=np.uint8)
    first = (ARCFACE_REFERENCE + np.array([100.0, 100.0])).astype(np.float32)
    second = (ARCFACE_REFERENCE * 2.0 + np.array([150.0, 60.0])).astype(np.float32)

    _, matrix_a = align_face(image, first)
    _, matrix_b = align_face(image, second)

    # The scale factor is encoded in the linear part: doubling the face halves
    # the scale needed to bring it back to 112x112.
    scale_a = float(np.linalg.norm(matrix_a[:, 0]))
    scale_b = float(np.linalg.norm(matrix_b[:, 0]))
    assert scale_a == pytest.approx(2 * scale_b, rel=1e-3)


def test_align_face_rejects_wrong_number_of_landmarks():
    image = np.zeros((112, 112, 3), dtype=np.uint8)
    with pytest.raises(ValueError):
        align_face(image, np.zeros((4, 2), dtype=np.float32))


def test_reference_template_scales_with_the_output_size():
    assert np.allclose(reference_for(224), ARCFACE_REFERENCE * 2.0)
    assert np.allclose(reference_for(112), ARCFACE_REFERENCE)


def test_estimate_similarity_falls_back_for_degenerate_landmarks():
    collinear = np.array([[0, 0], [10, 0], [20, 0], [30, 0], [40, 0]], dtype=np.float32)
    matrix = estimate_similarity(collinear, ARCFACE_REFERENCE)
    assert matrix.shape == (2, 3)
    assert np.all(np.isfinite(matrix))
