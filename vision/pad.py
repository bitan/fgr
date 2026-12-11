"""Passive presentation-attack detection (PAD).

Silent-Face-Anti-Spoofing's MiniFASNet is a small CNN that classifies a face
crop as live or as an attack: a printed photo, a phone screen, a replayed video.
It is the passive half of liveness - the person does nothing and one frame is
enough.

This module is only the inference contract. The weights are not committed:
`FACEGATE_PAD_MODEL` points at an ONNX export (MiniFASNetV2 at 80x80 is the
usual one) and `FACEGATE_PAD_REAL_INDEX` names the logit that means "live",
because exports disagree about class order. With no model configured the caller
must treat liveness as *unmeasured*, never as live - see
`vision_service.measure_liveness`.

Preprocessing follows the reference implementation: a square crop of the
detected box expanded 2.7x, resized to the model's input, scaled to [-1, 1].
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import cv2
import numpy as np

DEFAULT_INPUT = 80
DEFAULT_MARGIN = 2.7
DEFAULT_REAL_INDEX = 1


class PadUnavailable(RuntimeError):
    """The PAD model cannot be loaded; liveness stays unmeasured."""


def _softmax(values: np.ndarray) -> np.ndarray:
    shifted = values - np.max(values)
    exps = np.exp(shifted)
    return exps / np.sum(exps)


class PadModel:
    """One ONNX MiniFASNet. `score()` is the probability that a crop is live."""

    def __init__(self, path: str | Path, input_size: int = DEFAULT_INPUT,
                 real_index: int = DEFAULT_REAL_INDEX, margin: float = DEFAULT_MARGIN,
                 providers: list[str] | None = None, session=None):
        self.path = Path(path)
        self.margin = float(margin)
        self.real_index = int(real_index)

        if session is None:
            try:
                import onnxruntime as ort
            except ImportError as exc:          # pragma: no cover - install-time
                raise PadUnavailable("onnxruntime is not installed") from exc
            if not self.path.exists():
                raise PadUnavailable(f"PAD model not found: {self.path}")
            try:
                self._session = ort.InferenceSession(
                    str(self.path), providers=providers or ort.get_available_providers())
            except Exception as exc:            # noqa: BLE001 - reported, not raised raw
                raise PadUnavailable(f"cannot load {self.path.name}: {exc}") from exc
        else:
            # Injected session: lets the contract be tested without weights.
            self._session = session

        self._input_name = self._session.get_inputs()[0].name
        shape = self._session.get_inputs()[0].shape
        # A static NCHW input tells us the real crop size; a dynamic axis falls
        # back to the configured default. Getting this wrong only costs accuracy,
        # but it is better to read it than to guess.
        if (len(shape) == 4 and isinstance(shape[2], int) and isinstance(shape[3], int)):
            self.input_size = (int(shape[3]), int(shape[2]))       # (width, height)
        else:
            self.input_size = (int(input_size), int(input_size))

        if session is None:
            digest = hashlib.sha256(self.path.read_bytes()).hexdigest()[:12]
            self.marker = f"{self.path.stem}@{digest}"
        else:
            self.marker = f"{self.path.stem}@test"

    @property
    def source(self) -> str:
        return f"pad:{self.marker}"

    def crop(self, bgr: np.ndarray, bbox) -> np.ndarray:
        """Square crop around the detection, clipped to the frame."""
        x1, y1, x2, y2 = (float(v) for v in bbox)
        centre_x, centre_y = (x1 + x2) / 2.0, (y1 + y2) / 2.0
        half = max(x2 - x1, y2 - y1) * self.margin / 2.0
        height, width = bgr.shape[:2]
        left = int(round(np.clip(centre_x - half, 0, width - 1)))
        right = int(round(np.clip(centre_x + half, 0, width - 1)))
        top = int(round(np.clip(centre_y - half, 0, height - 1)))
        bottom = int(round(np.clip(centre_y + half, 0, height - 1)))
        if right <= left:
            right = min(width, left + 1)
        if bottom <= top:
            bottom = min(height, top + 1)
        return bgr[top:bottom, left:right]

    def preprocess(self, bgr: np.ndarray, bbox) -> np.ndarray:
        crop = self.crop(bgr, bbox)
        width, height = self.input_size
        resized = cv2.resize(crop, (width, height), interpolation=cv2.INTER_LINEAR)
        tensor = resized.astype(np.float32) / 127.5 - 1.0
        return np.transpose(tensor, (2, 0, 1))[None, ...]        # 1x3xHxW, BGR

    def score(self, bgr: np.ndarray, bbox) -> float:
        """Probability that the face in this box is live (0..1)."""
        output = self._session.run(None, {self._input_name: self.preprocess(bgr, bbox)})[0]
        logits = np.asarray(output, dtype=np.float64).reshape(-1)
        if logits.size == 0:
            raise PadUnavailable("PAD model returned an empty output")
        if logits.size == 1:
            probability = 1.0 / (1.0 + np.exp(-logits[0]))
        else:
            probabilities = _softmax(logits)
            index = self.real_index if 0 <= self.real_index < probabilities.size \
                else int(np.argmax(probabilities))
            probability = probabilities[index]
        return float(np.clip(probability, 0.0, 1.0))
