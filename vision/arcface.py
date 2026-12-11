"""ArcFace embedder (w600k_r50.onnx).

Interface: a 112x112 aligned BGR crop in, a 512-d L2-normalised vector out.
The normalisation matters - every distance in the system is cosine, and
pgvector's `<=>` operator is only cosine distance for normalised vectors.

Preprocessing matches InsightFace exactly (blobFromImage with 1/127.5 and mean
127.5, RGB swap) because a mismatch between training and inference
preprocessing silently costs several points of accuracy.
"""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

EMBEDDING_DIM = 512
INPUT_SIZE = (112, 112)


class EmbedderUnavailable(RuntimeError):
    pass


class ArcFaceEmbedder:
    def __init__(self, model_path: str | Path, providers: list[str] | None = None,
                 intra_op_threads: int = 0):
        try:
            import onnxruntime as ort
        except ImportError as exc:  # pragma: no cover - environment issue
            raise EmbedderUnavailable("onnxruntime is not installed") from exc

        self.model_path = Path(model_path)
        if not self.model_path.exists():
            raise EmbedderUnavailable(f"model not found: {self.model_path}")

        options = ort.SessionOptions()
        if intra_op_threads:
            options.intra_op_num_threads = intra_op_threads
        options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        options.log_severity_level = 3   # per-frame shape warnings are noise

        self.session = ort.InferenceSession(
            str(self.model_path), sess_options=options,
            providers=providers or ["CPUExecutionProvider"],
        )
        self.input_name = self.session.get_inputs()[0].name
        output_shape = self.session.get_outputs()[0].shape
        dim = output_shape[-1] if isinstance(output_shape[-1], int) else EMBEDDING_DIM
        self.dim = int(dim)

    # ---------------- preprocessing ----------------
    @staticmethod
    def _blob(aligned_bgr: np.ndarray) -> np.ndarray:
        if aligned_bgr.ndim == 3 and aligned_bgr.shape[:2] != INPUT_SIZE:
            aligned_bgr = cv2.resize(aligned_bgr, INPUT_SIZE, interpolation=cv2.INTER_LINEAR)
        blob = cv2.dnn.blobFromImage(aligned_bgr, 1.0 / 127.5, INPUT_SIZE,
                                     (127.5, 127.5, 127.5), swapRB=True)
        return blob.astype(np.float32)

    # ---------------- inference ----------------
    def embed(self, aligned_bgr: np.ndarray) -> np.ndarray:
        return self.embed_batch([aligned_bgr])[0]

    def embed_batch(self, crops: list[np.ndarray]) -> np.ndarray:
        if not crops:
            raise ValueError("no crops to embed")
        batch = np.concatenate([self._blob(c) for c in crops], axis=0)
        output = self.session.run(None, {self.input_name: batch})[0]
        output = np.asarray(output, dtype=np.float32).reshape(len(crops), -1)
        norms = np.linalg.norm(output, axis=1, keepdims=True)
        norms[norms == 0] = 1.0
        return output / norms

    def warmup(self) -> float:
        """Run one dummy batch and return the latency in milliseconds.

        Called at startup so the first student of the day does not pay for
        session initialisation (readiness probes should fail until this passes).
        """
        import time
        dummy = np.zeros((*INPUT_SIZE, 3), dtype=np.uint8)
        started = time.perf_counter()
        self.embed(dummy)
        return (time.perf_counter() - started) * 1000


def cosine_similarity(a: np.ndarray, b: np.ndarray) -> float:
    a = np.asarray(a, dtype=np.float64)
    b = np.asarray(b, dtype=np.float64)
    denominator = float(np.linalg.norm(a) * np.linalg.norm(b))
    return float(np.dot(a, b) / denominator) if denominator else 0.0
