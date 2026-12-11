"""Settings are where a dangerous default has to fail loudly rather than run."""

import pytest

from app.config import Settings


def test_dev_liveness_bypass_is_refused_outside_dev(monkeypatch):
    monkeypatch.setenv("FACEGATE_ENV", "production")
    monkeypatch.setenv("FACEGATE_JWT_SECRET", "s" * 32)
    monkeypatch.setenv("FACEGATE_LIVENESS_MODE", "dev")
    with pytest.raises(RuntimeError, match="liveness dev bypass"):
        Settings().validate()


def test_unknown_liveness_mode_is_refused(monkeypatch):
    monkeypatch.setenv("FACEGATE_LIVENESS_MODE", "maybe")
    with pytest.raises(RuntimeError, match="FACEGATE_LIVENESS_MODE"):
        Settings().validate()


def test_missing_jwt_secret_is_refused_outside_dev(monkeypatch):
    monkeypatch.setenv("FACEGATE_ENV", "production")
    monkeypatch.setenv("FACEGATE_JWT_SECRET", "")
    with pytest.raises(RuntimeError, match="JWT_SECRET"):
        Settings().validate()


def test_dev_defaults_are_valid():
    Settings().validate()   # env=dev, store=memory, strict liveness
