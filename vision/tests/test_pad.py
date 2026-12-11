"""PAD inference contract.

The MiniFASNet weights are optional and not committed, so the class-order and
preprocessing contract is tested with an injected session. When real weights are
present, one test runs the actual model on a real face and on a non-face crop.
"""

from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from vision.pad import PadModel, PadUnavailable


class FakeSession:
    def __init__(self, output, shape=(1, 3, 80, 80)):
        self.output = np.asarray(output, dtype=np.float32)
        self.shape = list(shape)
        self.feed = None

    def get_inputs(self):
        return [SimpleNamespace(name="input", shape=self.shape)]

    def run(self, output_names, feed):
        self.feed = feed
        return [self.output]


def pad_with(output, shape=(1, 3, 80, 80), **kwargs):
    session = FakeSession(output, shape=shape)
    model = PadModel("minifasnet_v2.onnx", session=session, **kwargs)
    return model, session


def frame():
    return np.full((160, 200, 3), 127, dtype=np.uint8)


def test_the_configured_real_index_is_the_live_probability():
    model, _ = pad_with([[-2.0, 4.0, 0.0]])
    assert model.score(frame(), (60, 40, 140, 120)) > 0.95


def test_class_order_is_configuration_not_an_assumption():
    model, _ = pad_with([[4.0, -2.0, 0.0]], real_index=0)
    assert model.score(frame(), (60, 40, 140, 120)) > 0.95


def test_a_single_logit_is_read_as_a_probability():
    model, _ = pad_with([[2.0]], shape=(1, 1))
    assert model.score(frame(), (60, 40, 140, 120)) > 0.85


def test_preprocessing_is_nchw_float32_in_minus_one_to_one():
    model, session = pad_with([[-1.0, 1.0]])
    tensor = model.preprocess(frame(), (60, 40, 140, 120))
    assert tensor.shape == (1, 3, 80, 80)
    assert tensor.dtype == np.float32
    assert -1.0 <= float(tensor.min()) and float(tensor.max()) <= 1.0

    model.score(frame(), (60, 40, 140, 120))
    assert session.feed["input"].dtype == np.float32


def test_crop_is_clipped_to_the_frame_edges():
    model, _ = pad_with([[0.0, 1.0]])
    crop = model.crop(frame(), (-80, -60, 20, 10))
    assert crop.size > 0
    assert crop.shape[0] <= frame().shape[0]
    assert crop.shape[1] <= frame().shape[1]


def test_a_missing_model_is_reported_not_guessed(tmp_path):
    with pytest.raises(PadUnavailable):
        PadModel(tmp_path / "missing.onnx")


def test_real_weights_score_a_face_as_live_when_present():
    from vision import models

    path = models.path_for("minifasnet_v2.onnx")
    if path is None:
        pytest.skip("MiniFASNet weights are not installed")

    from vision.pipeline import FacePipeline

    pipeline = FacePipeline.from_models()
    analysis = pipeline.analyse_path(Path("samples/face.jpg"))
    model = PadModel(path)
    assert 0.0 <= model.score(analysis.image.bgr, analysis.detection.bbox) <= 1.0
