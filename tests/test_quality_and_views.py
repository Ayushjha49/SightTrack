import numpy as np

from spyderweb.enrolment.template import augmented_views
from spyderweb.perception.quality import interocular_distance, quality_score

crop = np.random.default_rng(0).integers(0, 255, size=(112, 112, 3), dtype=np.uint8)


def test_first_view_is_the_original_crop():
    views = augmented_views(crop, 5)
    assert len(views) == 5
    assert np.array_equal(views[0], crop)
    assert all(v.shape == crop.shape for v in views)


def test_k_larger_than_available_views_cycles():
    assert len(augmented_views(crop, 25)) == 25


def test_quality_drops_for_small_or_blurry_faces():
    good = quality_score(det_score=0.9, interocular_px=40, crop_sharpness=300)
    small = quality_score(det_score=0.9, interocular_px=8, crop_sharpness=300)
    blurry = quality_score(det_score=0.9, interocular_px=40, crop_sharpness=20)
    assert good > small
    assert good > blurry
    assert 0.0 <= small <= good <= 1.0


def test_interocular_distance():
    landmarks = np.array([[10, 10], [40, 10], [25, 25], [15, 35], [35, 35]], dtype=np.float32)
    assert interocular_distance(landmarks) == 30.0
