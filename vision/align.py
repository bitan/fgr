"""Face alignment.

ArcFace expects a 112x112 crop where the five landmarks sit at fixed
positions. Getting this wrong is the single most common reason a model that
scores 99% in a paper performs badly in a corridor: the embedding is sensitive
to translation and scale, and the reference points are part of the training
recipe.

The reference points below are the standard ArcFace template (left eye, right
eye, nose, left mouth corner, right mouth corner) for a 112x112 crop.
"""

from __future__ import annotations

import cv2
import numpy as np

ARCFACE_REFERENCE = np.array([
    [38.2946, 51.6963],   # left eye
    [73.5318, 51.5014],   # right eye
    [56.0252, 71.7366],   # nose tip
    [41.5493, 92.3655],   # left mouth corner
    [70.7299, 92.2041],   # right mouth corner
], dtype=np.float32)


def reference_for(size: int) -> np.ndarray:
    """The template scaled to another output size (112 is the trained size)."""
    return ARCFACE_REFERENCE * (size / 112.0)


def umeyama(src: np.ndarray, dst: np.ndarray) -> np.ndarray:
    """Similarity transform (rotation + uniform scale + translation), 2x3.

    Used when OpenCV's estimator cannot find a solution, which happens with
    degenerate landmarks (all points nearly collinear, e.g. a profile shot
    that SCRFD accepted anyway).
    """
    src = np.asarray(src, dtype=np.float64)
    dst = np.asarray(dst, dtype=np.float64)
    if src.shape != dst.shape or src.shape[1] != 2 or src.shape[0] < 2:
        raise ValueError("umeyama needs two matching Nx2 point sets")

    mean_src, mean_dst = src.mean(axis=0), dst.mean(axis=0)
    src_c, dst_c = src - mean_src, dst - mean_dst
    covariance = dst_c.T @ src_c / src.shape[0]

    u, singular, vt = np.linalg.svd(covariance)
    sign = np.ones(2)
    if np.linalg.det(u) * np.linalg.det(vt) < 0:
        sign[-1] = -1
    rotation = u @ np.diag(sign) @ vt
    variance = (src_c ** 2).sum() / src.shape[0]
    scale = float((singular * sign).sum() / variance) if variance > 0 else 1.0

    matrix = np.zeros((2, 3), dtype=np.float64)
    matrix[:, :2] = scale * rotation
    matrix[:, 2] = mean_dst - scale * rotation @ mean_src
    return matrix


def estimate_similarity(src: np.ndarray, dst: np.ndarray) -> np.ndarray:
    """OpenCV estimateAffinePartial2D first (robust to one bad point), umeyama second."""
    src32 = np.asarray(src, dtype=np.float32)
    dst32 = np.asarray(dst, dtype=np.float32)
    matrix, _ = cv2.estimateAffinePartial2D(src32, dst32, method=cv2.LMEDS)
    if matrix is None or not np.all(np.isfinite(matrix)):
        matrix = umeyama(src32, dst32)
    return np.asarray(matrix, dtype=np.float32)


def align_face(bgr: np.ndarray, landmarks: np.ndarray, size: int = 112) -> tuple[np.ndarray, np.ndarray]:
    """Warp a face to the canonical frame. Returns (aligned, 2x3 matrix)."""
    if landmarks is None or np.asarray(landmarks).shape != (5, 2):
        raise ValueError(f"expected 5 landmarks, got {None if landmarks is None else np.shape(landmarks)}")
    matrix = estimate_similarity(landmarks, reference_for(size))
    aligned = cv2.warpAffine(bgr, matrix, (size, size), flags=cv2.INTER_LINEAR,
                             borderMode=cv2.BORDER_CONSTANT, borderValue=0)
    return aligned, matrix


def landmark_landing_error(aligned_landmarks: np.ndarray, size: int = 112) -> float:
    """Mean distance between warped landmarks and the template, in pixels.

    A cheap health check: if this is over a couple of pixels the crop is not
    the frame the model was trained on.
    """
    return float(np.linalg.norm(np.asarray(aligned_landmarks) - reference_for(size), axis=1).mean())
