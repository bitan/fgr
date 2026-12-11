"""Biometric evaluation metrics.

Kept as pure NumPy so the same code runs in the Colab notebook, in the week-8
evaluation script and in the unit tests. FRVT-style definitions:

    TAR at FAR = x   the true accept rate when the false accept rate is x
    EER              the operating point where FAR and FRR cross
    APCER/BPCER      attack presentation and bona fide presentation error rates

Everything works on a pair matrix:

    scores[i, j]  similarity between probe i and gallery template j
    labels        the identity of each probe
    gallery_ids   the identity of each gallery column

A genuine pair is (i, j) where labels[i] == gallery_ids[j]. Watch the
"closed set" trap: if every probe identity exists in the gallery, top-1
accuracy looks wonderful and tells you nothing about strangers.
"""

from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class OperatingPoint:
    threshold: float
    tar: float
    far: float
    frr: float


def roc(scores: np.ndarray, labels: np.ndarray, gallery_ids: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Return (thresholds, FAR, TAR) over every candidate operating point."""
    impostor = scores.copy()
    genuine = scores.copy()
    same = labels[:, None] == gallery_ids[None, :]
    genuine_scores = scores[same]
    impostor_scores = scores[~same]
    if genuine_scores.size == 0 or impostor_scores.size == 0:
        raise ValueError("need at least one genuine and one impostor pair")

    thresholds = np.unique(np.concatenate([genuine_scores, impostor_scores]))
    tar = np.array([(genuine_scores >= t).mean() for t in thresholds])
    far = np.array([(impostor_scores >= t).mean() for t in thresholds])

    # ascending FAR reads better on a DET/ROC plot
    order = np.argsort(far)
    return thresholds[order], far[order], tar[order]


def tar_at_far(scores: np.ndarray, labels: np.ndarray, gallery_ids: np.ndarray,
               far_target: float) -> OperatingPoint:
    """Operating point with FAR at or below the target, maximising TAR."""
    thresholds, far, tar = roc(scores, labels, gallery_ids)
    eligible = np.where(far <= far_target)[0]
    if eligible.size == 0:
        raise ValueError(f"no operating point reaches FAR <= {far_target}")
    best = eligible[np.argmax(tar[eligible])]
    return OperatingPoint(threshold=float(thresholds[best]), tar=float(tar[best]),
                          far=float(far[best]), frr=float(1.0 - tar[best]))


def eer(scores: np.ndarray, labels: np.ndarray, gallery_ids: np.ndarray) -> float:
    """Equal error rate: where FAR and FRR cross."""
    thresholds, far, tar = roc(scores, labels, gallery_ids)
    frr = 1.0 - tar
    # first index where FAR overtakes FRR, then interpolate
    crossings = np.where(far >= frr)[0]
    if crossings.size == 0:
        return float(frr[-1])
    i = int(crossings[0])
    if i == 0:
        return float(far[0])
    far0, far1, frr0, frr1 = far[i - 1], far[i], frr[i - 1], frr[i]
    if far1 == far0:
        return float(far1)
    t = (frr0 - far0) / ((far1 - far0) - (frr1 - frr0))
    return float(far0 + t * (far1 - far0))


def far_at_threshold(scores: np.ndarray, labels: np.ndarray, gallery_ids: np.ndarray,
                     threshold: float) -> float:
    same = labels[:, None] == gallery_ids[None, :]
    impostor = scores[~same]
    return float((impostor >= threshold).mean()) if impostor.size else 0.0


def frr_at_threshold(scores: np.ndarray, labels: np.ndarray, gallery_ids: np.ndarray,
                     threshold: float) -> float:
    same = labels[:, None] == gallery_ids[None, :]
    genuine = scores[same]
    return float((genuine < threshold).mean()) if genuine.size else 1.0


def top1(scores: np.ndarray, labels: np.ndarray, gallery_ids: np.ndarray) -> float:
    """Closed-set rank-1 accuracy. Always report it next to an open-set number."""
    best = np.argmax(scores, axis=1)
    return float((gallery_ids[best] == labels).mean())


def apcer_bpcer(bona_fide_scores: np.ndarray, attack_scores: np.ndarray,
                threshold: float) -> tuple[float, float]:
    """PAD errors at a fixed threshold (ISO/IEC 30107-3).

    APCER: attacks accepted as bona fide (attack score >= threshold).
    BPCER: bona fide presentations rejected (bona fide score < threshold).
    """
    apcer = float((attack_scores >= threshold).mean()) if attack_scores.size else 0.0
    bpcer = float((bona_fide_scores < threshold).mean()) if bona_fide_scores.size else 0.0
    return apcer, bpcer


def pad_threshold_at_bpcer(bona_fide_scores: np.ndarray, attack_scores: np.ndarray,
                           bpcer_target: float) -> tuple[float, float]:
    """Highest threshold whose BPCER is inside the target, then report APCER."""
    candidates = np.unique(np.concatenate([bona_fide_scores, attack_scores]))
    best = None
    for t in candidates:
        apcer, bpcer = apcer_bpcer(bona_fide_scores, attack_scores, float(t))
        if bpcer <= bpcer_target:
            if best is None or apcer < best[1]:
                best = (float(t), apcer, bpcer)
    if best is None:
        return float("nan"), float("nan")
    return best[0], best[1]


def cohort_gap(report: dict[str, OperatingPoint], metric: str = "tar") -> float:
    """Largest difference between any two cohorts - the fairness number."""
    values = [getattr(point, metric) for point in report.values()]
    return float(max(values) - min(values)) if values else 0.0
