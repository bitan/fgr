"""FaceGate vision: detection, alignment, quality and embedding.

Layering: this package has no dependency on the API or the store. The API
imports vision, never the other way round, so the pipeline can be run from the
notebook, from a CLI on the gate machine, or from the server.

    from vision.pipeline import FacePipeline
    pipeline = FacePipeline.from_models()
    analysis = pipeline.analyse_path("samples/face.jpg")
    analysis.embedding.shape   # (512,)
"""

from .align import align_face, estimate_similarity, umeyama  # noqa: F401
from .arcface import EMBEDDING_DIM, ArcFaceEmbedder  # noqa: F401
from .imageops import DecodedImage, ImageRejected, decode_image  # noqa: F401
from .pipeline import Analysis, AmbiguousFrame, FacePipeline, NoFaceDetected  # noqa: F401
from .quality import measure, pose_proxy  # noqa: F401
from .scrfd import Detection, ScrfdDetector  # noqa: F401

__version__ = "0.1.0"
__all__ = [
    "Analysis", "AmbiguousFrame", "ArcFaceEmbedder", "DecodedImage", "Detection",
    "EMBEDDING_DIM", "FacePipeline", "ImageRejected", "NoFaceDetected", "ScrfdDetector",
    "align_face", "decode_image", "estimate_similarity", "measure", "pose_proxy", "umeyama",
]
