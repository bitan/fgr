"""Liveness resolution: the one place that decides whether PAD ran.

These tests pin the promised behaviour: unmeasured liveness stays unmeasured,
the dev bypass only fires when both the mode and the environment say dev, and a
configured PAD model without a frame is reported as needing one - never as a
made-up score.
"""

from types import SimpleNamespace

import pytest

pytest.importorskip("numpy")

from app.services import vision_service  # noqa: E402


def fake_settings(**overrides):
    base = dict(pad_model_path="", liveness_mode="strict", app_env="dev")
    return SimpleNamespace(**{**base, **overrides})


def test_without_a_pad_model_liveness_is_reported_as_unmeasured(monkeypatch):
    monkeypatch.setattr(vision_service, "settings", fake_settings())
    assert vision_service.resolve_liveness() == (None, "pad_not_configured")


def test_a_dev_environment_alone_does_not_bypass(monkeypatch):
    monkeypatch.setattr(vision_service, "settings",
                        fake_settings(liveness_mode="strict", app_env="dev"))
    assert vision_service.resolve_liveness() == (None, "pad_not_configured")


def test_the_dev_bypass_fires_only_when_the_mode_and_env_both_say_dev(monkeypatch):
    monkeypatch.setattr(vision_service, "settings",
                        fake_settings(liveness_mode="dev", app_env="dev"))
    score, source = vision_service.resolve_liveness()
    assert score == 1.0
    assert source == "dev_bypass"          # named in the audit detail, not hidden


def test_the_bypass_does_not_fire_outside_dev(monkeypatch):
    monkeypatch.setattr(vision_service, "settings",
                        fake_settings(liveness_mode="dev", app_env="staging"))
    assert vision_service.resolve_liveness() == (None, "pad_not_configured")


def test_a_configured_pad_path_needs_a_frame_not_a_guess(monkeypatch):
    monkeypatch.setattr(vision_service, "settings",
                        fake_settings(pad_model_path="models/minifasnet.onnx"))
    score, source = vision_service.resolve_liveness()
    assert score is None
    assert source == "pad_requires_frame"


def test_quality_report_marks_occlusion_as_skipped():
    report = vision_service.to_quality_report({
        "face_count": 1, "face_pixels": 250, "blur_variance": 300.0,
        "yaw_deg": 3.0, "pitch_deg": 2.0, "brightness": 128.0, "occlusion": None,
    })
    assert report.accepted is True
    assert report.skipped == ("occlusion",)
