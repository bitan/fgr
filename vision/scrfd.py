"""SCRFD detector (det_10g.onnx).

SCRFD is anchor-based with three feature strides (8, 16, 32) and produces, per
anchor: a classification score, a 4-value box distance and a 10-value landmark
distance (5 points). The 9 outputs of the ONNX graph are unnamed in a useful
way, so this decoder identifies each tensor by its shape rather than by a
hard-coded output name:

    last dimension 1  -> scores            (N, 1)
    last dimension 4  -> box distances     (N, 4)
    last dimension 10 -> landmark distances (N, 10)

The three levels are then matched by equal N and ordered from the largest N
(finest stride) down, which is stable across the buffalo_l and buffalo_s packs
and survives a re-export from PyTorch.

Everything here except `detect()` is pure NumPy and unit tested without a model
file (vision/tests/test_scrfd.py).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

DEFAULT_DET_SIZE = (640, 640)     # det_10g is trained at 640x640
FEATURE_STRIDES = (8, 16, 32)
NUM_ANCHORS = 2                   # det_10g uses 2 anchors per location


class DetectorUnavailable(RuntimeError):
    pass


@dataclass(frozen=True)
class Detection:
    bbox: np.ndarray      # x1, y1, x2, y2 in original image pixels
    kps: np.ndarray       # 5x2 landmarks in original image pixels
    score: float

    @property
    def width(self) -> float:
        return float(self.bbox[2] - self.bbox[0])

    @property
    def height(self) -> float:
        return float(self.bbox[3] - self.bbox[1])

    @property
    def area(self) -> float:
        return max(0.0, self.width) * max(0.0, self.height)

    @property
    def inter_ocular(self) -> float:
        return float(np.linalg.norm(self.kps[1] - self.kps[0]))


# --------------------------------------------------------------------------- #
# pure geometry
# --------------------------------------------------------------------------- #

def distance2bbox(points: np.ndarray, distances: np.ndarray) -> np.ndarray:
    """Anchor centre plus predicted distances -> x1, y1, x2, y2."""
    x1 = points[:, 0] - distances[:, 0]
    y1 = points[:, 1] - distances[:, 1]
    x2 = points[:, 0] + distances[:, 2]
    y2 = points[:, 1] + distances[:, 3]
    return np.stack([x1, y1, x2, y2], axis=-1)


def distance2kps(points: np.ndarray, distances: np.ndarray) -> np.ndarray:
    """Anchor centre plus predicted landmark distances -> Nx10 (x, y pairs)."""
    predictions = []
    for index in range(0, distances.shape[1], 2):
        predictions.append(points[:, 0] + distances[:, index])
        predictions.append(points[:, 1] + distances[:, index + 1])
    return np.stack(predictions, axis=-1)


def generate_anchors(height: int, width: int, stride: int, num_anchors: int = NUM_ANCHORS) -> np.ndarray:
    """Anchor centres for one feature level, repeated per anchor."""
    grid_y, grid_x = np.mgrid[:height, :width]
    centres = np.stack([grid_x, grid_y], axis=-1).astype(np.float32) * stride
    centres = centres.reshape(-1, 2)
    if num_anchors > 1:
        centres = np.repeat(centres, num_anchors, axis=0)
    return centres


def iou(box: np.ndarray, boxes: np.ndarray) -> np.ndarray:
    x1 = np.maximum(box[0], boxes[:, 0])
    y1 = np.maximum(box[1], boxes[:, 1])
    x2 = np.minimum(box[2], boxes[:, 2])
    y2 = np.minimum(box[3], boxes[:, 3])
    inter = np.maximum(0.0, x2 - x1) * np.maximum(0.0, y2 - y1)
    area_box = max(0.0, box[2] - box[0]) * max(0.0, box[3] - box[1])
    area_boxes = np.maximum(0.0, boxes[:, 2] - boxes[:, 0]) * np.maximum(0.0, boxes[:, 3] - boxes[:, 1])
    union = area_box + area_boxes - inter
    return np.where(union > 0, inter / np.maximum(union, 1e-9), 0.0)


def nms(boxes: np.ndarray, scores: np.ndarray, threshold: float = 0.4) -> list[int]:
    """Greedy non-maximum suppression. Returns the kept indices, best first."""
    if len(boxes) == 0:
        return []
    order = scores.argsort()[::-1]
    keep: list[int] = []
    while order.size > 0:
        best = int(order[0])
        keep.append(best)
        if order.size == 1:
            break
        overlaps = iou(boxes[best], boxes[order[1:]])
        order = order[1:][overlaps <= threshold]
    return keep


# --------------------------------------------------------------------------- #
# output grouping
# --------------------------------------------------------------------------- #

def group_outputs(outputs: list[np.ndarray]) -> list[dict[str, np.ndarray]]:
    """Turn the graph's 9 tensors into one dict per feature level.

    Grouping is by anchor count, and the channel count says what the tensor is.
    Raises ValueError when the shapes do not look like SCRFD at all, because a
    silent mis-grouping would produce plausible-looking garbage boxes.
    """
    levels: dict[int, dict[str, np.ndarray]] = {}
    for tensor in outputs:
        tensor = np.asarray(tensor)
        # The buffalo_l export has no batch dimension: (anchors, channels).
        # Some re-exports keep it as (1, anchors, channels); accept both, and
        # reject anything else rather than guessing.
        if tensor.ndim == 3:
            if tensor.shape[0] != 1:
                raise ValueError(f"SCRFD output with batch size {tensor.shape[0]}")
            tensor = tensor[0]
        if tensor.ndim != 2:
            raise ValueError(f"unexpected SCRFD output rank {tensor.ndim}")
        anchors, channels = tensor.shape
        if channels not in (1, 4, 10):
            raise ValueError(f"unexpected SCRFD output channels {channels}")
        levels.setdefault(anchors, {})[channels] = tensor

    grouped = []
    for anchors in sorted(levels, reverse=True):     # largest anchor count = stride 8
        level = levels[anchors]
        if 1 not in level:
            raise ValueError("SCRFD output without a score tensor")
        if 4 not in level:
            raise ValueError("SCRFD output without a box tensor")
        grouped.append({"scores": level[1], "bbox": level[4], "kps": level.get(10)})

    if len(grouped) != len(FEATURE_STRIDES):
        raise ValueError(f"expected {len(FEATURE_STRIDES)} feature levels, found {len(grouped)}")
    return grouped


def decode(outputs: list[np.ndarray], feature_size: tuple[int, int], det_thresh: float,
           det_scale: float, num_anchors: int = NUM_ANCHORS) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Decode raw graph outputs into (boxes, landmark sets, scores), scaled back."""
    height, width = feature_size[1], feature_size[0]
    boxes, keypoints, scores = [], [], []

    for stride, level in zip(FEATURE_STRIDES, group_outputs(outputs)):
        score_tensor = level["scores"].reshape(-1)
        if score_tensor.shape[0] != (height // stride) * (width // stride) * num_anchors:
            raise ValueError(
                f"stride {stride}: {score_tensor.shape[0]} anchors does not match the "
                f"{height}x{width} input at this level"
            )
        anchors = generate_anchors(height // stride, width // stride, stride, num_anchors)
        keep = np.where(score_tensor >= det_thresh)[0]
        if keep.size == 0:
            continue

        box_distances = level["bbox"].reshape(-1, 4) * stride
        boxes.append(distance2bbox(anchors, box_distances)[keep])
        scores.append(score_tensor[keep])
        if level["kps"] is not None:
            kps_distances = level["kps"].reshape(-1, 10) * stride
            keypoints.append(distance2kps(anchors, kps_distances)[keep].reshape(-1, 5, 2))

    if not boxes:
        return (np.zeros((0, 4), dtype=np.float32), np.zeros((0, 5, 2), dtype=np.float32),
                np.zeros((0,), dtype=np.float32))

    all_boxes = np.concatenate(boxes, axis=0) / det_scale
    all_scores = np.concatenate(scores, axis=0)
    all_kps = (np.concatenate(keypoints, axis=0) / det_scale) if keypoints else np.zeros((len(all_boxes), 5, 2))
    return all_boxes.astype(np.float32), all_kps.astype(np.float32), all_scores.astype(np.float32)


# --------------------------------------------------------------------------- #
# detector
# --------------------------------------------------------------------------- #

class ScrfdDetector:
    def __init__(self, model_path: str | Path, det_size: tuple[int, int] = DEFAULT_DET_SIZE,
                 det_thresh: float = 0.5, nms_thresh: float = 0.4, max_faces: int = 20,
                 providers: list[str] | None = None, intra_op_threads: int = 0):
        try:
            import onnxruntime as ort
        except ImportError as exc:  # pragma: no cover
            raise DetectorUnavailable("onnxruntime is not installed") from exc

        self.model_path = Path(model_path)
        if not self.model_path.exists():
            raise DetectorUnavailable(f"model not found: {self.model_path}")

        options = ort.SessionOptions()
        if intra_op_threads:
            options.intra_op_num_threads = intra_op_threads
        options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        # The export declares static output shapes per stride; ORT warns about
        # every other input size. Shape consistency is checked in group_outputs,
        # so the warning is noise on every frame (and on stderr, where it buries
        # real errors).
        options.log_severity_level = 3

        self.session = ort.InferenceSession(str(self.model_path), sess_options=options,
                                            providers=providers or ["CPUExecutionProvider"])
        self.input_name = self.session.get_inputs()[0].name
        self.det_size = det_size
        self.det_thresh = det_thresh
        self.nms_thresh = nms_thresh
        self.max_faces = max_faces

    # ---------------- preprocessing ----------------
    def _prepare(self, bgr: np.ndarray) -> tuple[np.ndarray, float]:
        """Letterbox to the network input, keeping aspect ratio.

        Returns the padded canvas and det_scale, the factor that maps network
        coordinates back to the original image.
        """
        target_w, target_h = self.det_size
        image_h, image_w = bgr.shape[:2]
        ratio = image_h / image_w
        model_ratio = target_h / target_w
        if ratio > model_ratio:
            new_h = target_h
            new_w = int(new_h / ratio)
        else:
            new_w = target_w
            new_h = int(new_w * ratio)
        det_scale = new_h / image_h

        resized = cv2.resize(bgr, (new_w, new_h), interpolation=cv2.INTER_LINEAR)
        canvas = np.zeros((target_h, target_w, 3), dtype=np.uint8)
        canvas[:new_h, :new_w] = resized
        return canvas, det_scale

    # ---------------- inference ----------------
    def detect(self, bgr: np.ndarray) -> list[Detection]:
        if bgr is None or bgr.size == 0:
            raise ValueError("empty image")
        canvas, det_scale = self._prepare(bgr)
        blob = cv2.dnn.blobFromImage(canvas, 1.0 / 128.0, self.det_size,
                                     (127.5, 127.5, 127.5), swapRB=True)
        outputs = self.session.run(None, {self.input_name: blob.astype(np.float32)})

        boxes, kps, scores = decode(outputs, (self.det_size[1], self.det_size[0]),
                                    self.det_thresh, det_scale)
        if len(boxes) == 0:
            return []

        image_h, image_w = bgr.shape[:2]
        boxes[:, 0::2] = np.clip(boxes[:, 0::2], 0, image_w - 1)
        boxes[:, 1::2] = np.clip(boxes[:, 1::2], 0, image_h - 1)

        keep = nms(boxes, scores, self.nms_thresh)
        if self.max_faces:
            keep = keep[:self.max_faces]

        detections = []
        for index in keep:
            detections.append(Detection(
                bbox=boxes[index].astype(np.float32),
                kps=kps[index].astype(np.float32) if kps.size else np.zeros((5, 2), dtype=np.float32),
                score=float(scores[index]),
            ))
        # largest face first: at a gate, the person in front of the camera is
        # the one nearest the lens, not the passer-by in the background.
        detections.sort(key=lambda d: d.area, reverse=True)
        return detections

    def warmup(self) -> float:
        import time
        dummy = np.zeros((self.det_size[1], self.det_size[0], 3), dtype=np.uint8)
        started = time.perf_counter()
        self.detect(dummy)
        return (time.perf_counter() - started) * 1000
