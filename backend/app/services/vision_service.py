"""Vision service: the API's single door to the recognition pipeline.

Three things are deliberately explicit here:

  * the pipeline is built lazily and its failure is reported, not swallowed -
    `/readyz` says "not ready" rather than serving frames from a half-built
    service;
  * quality measured on the real frame is mapped into the quality gate, with
    the occlusion check marked as *skipped* because no occlusion model exists
    in this build;
  * liveness is either measured by a PAD model or absent. It is never silently
    assumed. Without PAD the endpoint cannot return "allow" - it returns
    "review", and the operator decides. The only way around that is the
    explicitly named dev bypass, which is recorded in the audit trail.
"""

from __future__ import annotations

import logging
from pathlib import Path

from ..config import settings
from ..domain.quality import QualityReport, assess
from ..paths import ensure_repo_root_on_path

log = logging.getLogger("facegate.vision")

_pipeline = None
_build_error: str | None = None
_pad_model = None
_pad_error: str | None = None
_vision_importable = ensure_repo_root_on_path()


class VisionUnavailable(RuntimeError):
    """The pipeline cannot run: models missing, or the package is not importable."""


def _models():
    from vision import models
    return models


def model_status(verify_hash: bool = False) -> dict:
    if not _vision_importable:
        return {"importable": False, "ready": False}
    try:
        report = _models().available(verify_hash=verify_hash)
    except Exception as exc:  # noqa: BLE001 - status must never raise
        return {"importable": True, "ready": False, "error": str(exc)}
    return {"importable": True, "ready": _models().pipeline_ready(), "files": report,
            "directory": str(_models().models_dir())}


def get_pipeline():
    """Build (once) and return the real FacePipeline, or raise VisionUnavailable."""
    global _pipeline, _build_error
    if _pipeline is not None:
        return _pipeline
    if not settings.vision_enabled:
        raise VisionUnavailable("vision is disabled (FACEGATE_VISION=off)")
    if not _vision_importable:
        raise VisionUnavailable("the vision package is not importable from this process")

    from vision.pipeline import FacePipeline   # imported here so startup is cheap

    try:
        _pipeline = FacePipeline.from_models(det_size=settings.det_size,
                                             det_thresh=settings.det_threshold)
        timings = _pipeline.warmup()
        log.info("vision pipeline ready model=%s detector=%.0f ms embedder=%.0f ms",
                 timings["model_marker"], timings["detector_ms"], timings["embedder_ms"])
        _build_error = None
    except Exception as exc:  # noqa: BLE001 - reported through readiness and the API
        _build_error = str(exc)
        raise VisionUnavailable(_build_error) from exc
    return _pipeline


def reset_pipeline() -> None:
    """Drop the cached pipeline (tests, and after a model update)."""
    global _pipeline, _build_error, _pad_model, _pad_error
    _pipeline = None
    _build_error = None
    _pad_model = None
    _pad_error = None


def pipeline_status() -> dict:
    return {
        "enabled": settings.vision_enabled,
        "built": _pipeline is not None,
        "error": _build_error,
        **model_status(),
    }


def to_quality_report(quality: dict) -> QualityReport:
    """Map measured frame quality into the decision-quality gate."""
    return assess(
        face_count=int(quality.get("face_count", 1)),
        face_pixels=int(quality.get("face_pixels", 0)),
        blur_variance=float(quality.get("blur_variance", 0.0)),
        yaw_deg=float(quality.get("yaw_deg", 0.0)),
        pitch_deg=float(quality.get("pitch_deg", 0.0)),
        brightness=float(quality.get("brightness", 0.0)),
        occlusion=quality.get("occlusion"),          # None means "not measured"
    )


def pad_model_path() -> Path | None:
    """Where the PAD weights should come from, if anywhere.

    Explicit configuration wins; otherwise a MiniFASNet file dropped into the
    models directory is picked up. Absence is normal and means "unmeasured".
    """
    if settings.pad_model_path:
        return Path(settings.pad_model_path).expanduser()
    try:
        from vision import models
        return models.path_for("minifasnet_v2.onnx")
    except Exception:                       # noqa: BLE001 - optional model
        return None


def get_pad():
    """Build (once) the passive PAD model, or return None when unavailable."""
    global _pad_model, _pad_error
    if _pad_model is not None:
        return _pad_model
    path = pad_model_path()
    if path is None:
        _pad_error = None
        return None

    from vision.pad import PadModel, PadUnavailable

    try:
        _pad_model = PadModel(path, input_size=settings.pad_input_size,
                              real_index=settings.pad_real_index,
                              margin=settings.pad_margin)
        _pad_error = None
        log.info("PAD model ready %s", _pad_model.marker)
    except PadUnavailable as exc:
        # A configured-but-broken model must not turn into an allow. It is
        # reported through /readyz and every attempt still goes to review.
        _pad_error = str(exc)
        _pad_model = None
        log.warning("PAD unavailable: %s", exc)
    return _pad_model


def pad_status() -> dict:
    path = pad_model_path()
    return {
        "configured": path is not None,
        "path": str(path) if path is not None else None,
        "loaded": get_pad() is not None,
        "error": _pad_error,
        "source": _pad_model.source if _pad_model is not None else None,
    }


def liveness_status() -> dict:
    return {"mode": settings.liveness_mode, "pad": pad_status(),
            "pad_threshold": settings.default_pad_threshold,
            "challenge_required": settings.require_active_challenge,
            "challenge_min_yaw_deg": settings.challenge_min_yaw_deg}


def measure_liveness(analysis) -> tuple[float | None, str]:
    """Liveness for one analysed frame: a measured PAD score or an honest None.

    Any failure to measure is reported as a source the operator can read, and
    the policy turns an unmeasured score into review. There is no path here that
    invents a number.
    """
    path = pad_model_path()
    if path is None:
        return resolve_liveness()

    model = get_pad()
    if model is None:
        return None, f"pad_error:{_pad_error or 'unavailable'}"

    image = getattr(analysis, "image", None)
    if image is None:
        return None, "pad_no_frame"

    try:
        return round(model.score(image.bgr, analysis.detection.bbox), 4), model.source
    except Exception as exc:                # noqa: BLE001 - reported, never guessed
        log.warning("PAD inference failed: %s", exc)
        return None, f"pad_error:{type(exc).__name__}"


def resolve_liveness() -> tuple[float | None, str]:
    """Return (liveness score, source) when no frame is available.

    No PAD model configured means (None, "pad_not_configured") and the decision
    becomes review. The dev bypass exists so the pipeline can be demonstrated
    end to end; it is named, loud, and never the default outside dev.

    When a PAD model *is* configured, liveness needs the frame itself, so this
    no-frame entry point says exactly that instead of pretending to measure.
    """
    if pad_model_path() is not None:
        return None, "pad_requires_frame"

    if settings.liveness_mode == "dev" and settings.app_env == "dev":
        return 1.0, "dev_bypass"
    return None, "pad_not_configured"
