"""Quality gate tests: a good frame passes, each defect is named."""

from app.domain.quality import QualityThresholds, assess

GOOD = dict(face_count=1, face_pixels=250, blur_variance=300.0, yaw_deg=5.0,
            pitch_deg=4.0, brightness=130.0, occlusion=0.05)


def test_good_frame_is_accepted_with_a_full_score():
    report = assess(**GOOD)
    assert report.accepted
    assert report.score == 1.0
    assert report.reasons == ()


def test_blurry_frame_is_rejected_and_named():
    report = assess(**{**GOOD, "blur_variance": 20.0})
    assert not report.accepted
    assert "blur" in report.reasons


def test_two_faces_is_rejected():
    report = assess(**{**GOOD, "face_count": 2})
    assert not report.accepted
    assert "face_count" in report.reasons


def test_every_failure_is_reported_not_just_the_first():
    report = assess(face_count=0, face_pixels=20, blur_variance=5.0, yaw_deg=60.0,
                    pitch_deg=40.0, brightness=5.0, occlusion=0.9)
    assert set(report.reasons) == {"face_count", "face_too_small", "blur", "yaw", "pitch",
                                   "too_dark", "occlusion"}
    assert report.score == 0.0


def test_brightness_bounds_are_two_sided():
    assert "too_bright" in assess(**{**GOOD, "brightness": 250.0}).reasons
    assert "too_dark" in assess(**{**GOOD, "brightness": 20.0}).reasons


def test_custom_thresholds_are_honoured():
    strict = QualityThresholds(max_yaw_deg=10.0)
    assert not assess(**{**GOOD, "yaw_deg": 20.0}, thresholds=strict).accepted
    assert assess(**GOOD, thresholds=strict).accepted
