from conftest import face_detail
from imaging.face_checks import evaluate_faces


def test_good_face_passes():
    res = evaluate_faces([face_detail()])
    assert res.ok and res.warnings == [] and res.face_box == (0.35, 0.25, 0.3, 0.3)


def test_no_face_is_error():
    res = evaluate_faces([])
    assert not res.ok and "No face" in res.errors[0]


def test_low_confidence_faces_ignored():
    res = evaluate_faces([face_detail(), face_detail(Confidence=40.0)])
    assert res.ok


def test_two_faces_is_error():
    res = evaluate_faces([face_detail(), face_detail(left=0.7)])
    assert not res.ok and "2 faces" in res.errors[0]


def test_sunglasses_is_error():
    res = evaluate_faces([face_detail(Sunglasses={"Value": True, "Confidence": 95})])
    assert not res.ok and "Sunglasses" in res.errors[0]


def test_closed_eyes_warns():
    res = evaluate_faces([face_detail(EyesOpen={"Value": False, "Confidence": 92})])
    assert res.ok and any("eyes" in w for w in res.warnings)


def test_unsure_closed_eyes_ignored():
    res = evaluate_faces([face_detail(EyesOpen={"Value": False, "Confidence": 55})])
    assert res.warnings == []


def test_pose_limits():
    res = evaluate_faces([face_detail(Pose={"Roll": 25, "Yaw": -30, "Pitch": 2})])
    assert len(res.warnings) == 2


def test_quality_limits():
    dark = evaluate_faces([face_detail(Quality={"Brightness": 10, "Sharpness": 5})])
    assert len(dark.warnings) == 2
    bright = evaluate_faces([face_detail(Quality={"Brightness": 98, "Sharpness": 90})])
    assert any("overexposed" in w for w in bright.warnings)


def test_threshold_override_from_exam_spec():
    res = evaluate_faces([face_detail(Pose={"Roll": 25, "Yaw": 0, "Pitch": 0})],
                         thresholds={"maxRoll": 30})
    assert res.warnings == []


def test_tiny_face_warns():
    res = evaluate_faces([face_detail(width=0.04, height=0.05)])
    assert any("small" in w for w in res.warnings)
