from spyderweb.tracking.tracker import IouTracker, iou


def test_iou_of_identical_and_disjoint_boxes():
    assert iou((0, 0, 10, 10), (0, 0, 10, 10)) == 1.0
    assert iou((0, 0, 10, 10), (20, 20, 30, 30)) == 0.0


def test_moving_face_keeps_its_track_id():
    tracker = IouTracker(iou_threshold=0.3, max_gap_s=1.0)
    first = tracker.update([(0, 0, 100, 100)], 0.0)
    second = tracker.update([(10, 0, 110, 100)], 0.2)
    assert first == second


def test_two_people_get_two_tracks():
    tracker = IouTracker()
    ids = tracker.update([(0, 0, 50, 50), (200, 0, 250, 50)], 0.0)
    assert len(set(ids)) == 2


def test_track_ends_after_gap():
    tracker = IouTracker(max_gap_s=1.0)
    first = tracker.update([(0, 0, 100, 100)], 0.0)
    later = tracker.update([(0, 0, 100, 100)], 5.0)
    assert first != later


def test_each_track_is_used_once_per_frame():
    tracker = IouTracker()
    tracker.update([(0, 0, 100, 100)], 0.0)
    ids = tracker.update([(0, 0, 100, 100), (5, 5, 105, 105)], 0.2)
    assert len(set(ids)) == 2
