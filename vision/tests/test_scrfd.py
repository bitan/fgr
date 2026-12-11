"""SCRFD decode tests, all without a model file.

If these are wrong every box downstream is wrong, and the failure mode is
silent: plausible-looking boxes in slightly the wrong place.
"""

import numpy as np
import pytest

from vision.scrfd import (
    Detection, decode, distance2bbox, distance2kps, generate_anchors,
    group_outputs, iou, nms,
)

STRIDES = (8, 16, 32)


def synthetic_levels(feature_hw=(64, 64), num_anchors=2, score=0.9,
                     box=(1.0, 1.0, 3.0, 3.0)):
    """Three levels of zeros with one confident anchor at the finest stride."""
    outputs = []
    for index, stride in enumerate(STRIDES):
        count = (feature_hw[0] // stride) * (feature_hw[1] // stride) * num_anchors
        scores = np.zeros((1, count, 1), dtype=np.float32)
        boxes = np.zeros((1, count, 4), dtype=np.float32)
        kps = np.zeros((1, count, 10), dtype=np.float32)
        if index == 0:
            scores[0, 0, 0] = score
            boxes[0, 0] = np.array(box, dtype=np.float32)
            kps[0, 0] = np.arange(10, dtype=np.float32) / 10.0
        outputs.extend([scores, boxes, kps])
    return outputs


def test_distance2bbox_is_centre_plus_distance():
    points = np.array([[10.0, 10.0]])
    distances = np.array([[1.0, 2.0, 3.0, 4.0]])
    assert np.allclose(distance2bbox(points, distances), [[9.0, 8.0, 13.0, 14.0]])


def test_distance2kps_interleaves_x_and_y():
    points = np.zeros((1, 2), dtype=np.float32)
    distances = np.arange(10, dtype=np.float32).reshape(1, 10)
    result = distance2kps(points, distances)
    assert result.shape == (1, 10)
    assert np.allclose(result[0], np.arange(10))


def test_anchors_repeat_each_centre_per_anchor():
    anchors = generate_anchors(2, 2, 8, num_anchors=2)
    assert anchors.shape == (8, 2)
    assert np.allclose(anchors[0], [0, 0])
    assert np.allclose(anchors[1], [0, 0])     # second anchor, same location
    assert np.allclose(anchors[2], [8, 0])
    assert np.allclose(anchors[6], [8, 8])


def test_anchors_without_repetition():
    anchors = generate_anchors(2, 2, 16, num_anchors=1)
    assert anchors.shape == (4, 2)
    assert np.allclose(anchors[-1], [16, 16])


def test_group_outputs_orders_levels_by_anchor_count():
    levels = group_outputs(synthetic_levels())
    assert len(levels) == 3
    assert levels[0]["scores"].shape[0] > levels[1]["scores"].shape[0] > levels[2]["scores"].shape[0]
    assert levels[0]["scores"].shape[0] == 8 * 8 * 2       # 64/8 squared, two anchors


def test_group_outputs_accepts_the_batchless_export():
    """buffalo_l's det_10g.onnx emits (anchors, channels), not (1, anchors, channels)."""
    squeezed = [t[0] for t in synthetic_levels()]
    levels = group_outputs(squeezed)
    assert [level["scores"].shape[0] for level in levels] == [128, 32, 8]
    assert levels[0]["scores"].shape[1] == 1


def test_group_outputs_is_order_independent():
    outputs = synthetic_levels()
    shuffled = [outputs[i] for i in (6, 0, 4, 2, 8, 3, 1, 7, 5)]
    levels = group_outputs(shuffled)
    assert levels[0]["scores"].shape[0] == 128


def test_group_outputs_rejects_unknown_channel_count():
    with pytest.raises(ValueError):
        group_outputs([np.zeros((1, 4, 6), dtype=np.float32)] * 9)


def test_group_outputs_rejects_a_real_batch():
    with pytest.raises(ValueError, match="batch size"):
        group_outputs([np.zeros((2, 4, 1), dtype=np.float32)] * 9)


def test_group_outputs_rejects_a_missing_box_tensor():
    outputs = synthetic_levels()
    with pytest.raises(ValueError):
        group_outputs([t for i, t in enumerate(outputs) if i % 3 != 1][:6])


def test_decode_recovers_the_box_of_a_confident_anchor():
    boxes, kps, scores = decode(synthetic_levels(), feature_size=(64, 64),
                                det_thresh=0.5, det_scale=1.0)
    assert len(boxes) == 1
    # SCRFD regresses distances in units of the feature stride, so distance
    # (1, 1, 3, 3) at stride 8 is really (8, 8, 24, 24) from the anchor centre
    # at (0, 0) - the box is (-8, -8, 24, 24). Getting this wrong yields boxes
    # that are the right shape in the wrong place.
    assert np.allclose(boxes[0], [-8.0, -8.0, 24.0, 24.0])
    assert kps.shape == (1, 5, 2)
    assert scores[0] == pytest.approx(0.9)


def test_decode_scales_boxes_back_to_the_original_image():
    # det_scale is the letterbox ratio: at 0.5 the original image was half the
    # size of the network input, so network coordinates are divided by 0.5.
    boxes, _, _ = decode(synthetic_levels(), feature_size=(64, 64),
                         det_thresh=0.5, det_scale=0.5)
    assert np.allclose(boxes[0], [-16.0, -16.0, 48.0, 48.0])


def test_decode_returns_nothing_when_all_scores_are_low():
    boxes, kps, scores = decode(synthetic_levels(score=0.1), feature_size=(64, 64),
                                det_thresh=0.5, det_scale=1.0)
    assert boxes.shape == (0, 4)
    assert scores.shape == (0,)
    assert kps.shape == (0, 5, 2)


def test_decode_rejects_a_feature_size_that_does_not_match_the_anchors():
    with pytest.raises(ValueError):
        decode(synthetic_levels(), feature_size=(32, 32), det_thresh=0.5, det_scale=1.0)


def test_iou_bounds():
    box = np.array([0.0, 0.0, 10.0, 10.0])
    assert iou(box, np.array([[0.0, 0.0, 10.0, 10.0]]))[0] == pytest.approx(1.0)
    assert iou(box, np.array([[20.0, 20.0, 30.0, 30.0]]))[0] == pytest.approx(0.0)
    assert iou(box, np.array([[5.0, 0.0, 15.0, 10.0]]))[0] == pytest.approx(1 / 3)


def test_nms_keeps_the_best_box_of_a_cluster():
    boxes = np.array([[0.0, 0.0, 10.0, 10.0], [1.0, 1.0, 11.0, 11.0], [50.0, 50.0, 60.0, 60.0]])
    scores = np.array([0.9, 0.8, 0.7])
    assert nms(boxes, scores, 0.4) == [0, 2]


def test_nms_on_an_empty_set():
    assert nms(np.zeros((0, 4)), np.zeros((0,))) == []


def test_detection_geometry_helpers():
    detection = Detection(bbox=np.array([10.0, 20.0, 60.0, 90.0]),
                          kps=np.array([[30.0, 40.0], [50.0, 40.0], [40.0, 55.0],
                                        [32.0, 70.0], [48.0, 70.0]]),
                          score=0.95)
    assert detection.width == 50
    assert detection.height == 70
    assert detection.area == pytest.approx(3500)
    assert detection.inter_ocular == pytest.approx(20.0)
