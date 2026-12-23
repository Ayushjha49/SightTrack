import numpy as np
import pytest

from spyderweb.description.attributes import BelowThresholdError, ColourAttributes, colour_name


def test_colour_names():
    assert colour_name(np.array([20, 20, 20])) == "black"
    assert colour_name(np.array([240, 240, 240])) == "white"
    assert colour_name(np.array([200, 60, 30])) == "blue"  # BGR
    assert colour_name(np.array([30, 30, 200])) == "red"


def frame_with_person(upper_bgr, lower_bgr):
    frame = np.full((800, 600, 3), 128, np.uint8)
    face = (270, 100, 330, 170)  # 60x70 face
    frame[100 + int(1.2 * 70) : 100 + int(3.8 * 70), 210:390] = upper_bgr
    frame[100 + int(4.2 * 70) : 100 + int(7.2 * 70), 210:390] = lower_bgr
    return frame, face


def test_describes_clothing_colours_for_candidates():
    frame, face = frame_with_person((200, 60, 30), (20, 20, 20))
    attributes = ColourAttributes().describe(frame, face, score=0.5, threshold=0.36)
    labels = {a.label for a in attributes}
    assert labels == {"blue upper clothing", "black lower clothing"}
    assert all(0 < a.confidence <= 1 for a in attributes)


def test_refuses_to_describe_below_threshold():
    frame, face = frame_with_person((200, 60, 30), (20, 20, 20))
    with pytest.raises(BelowThresholdError):
        ColourAttributes().describe(frame, face, score=0.30, threshold=0.36)


def test_skips_regions_outside_the_frame():
    frame = np.full((200, 600, 3), 128, np.uint8)  # body would be far below the frame
    attributes = ColourAttributes().describe(frame, (270, 100, 330, 170), score=0.5, threshold=0.36)
    assert attributes == []
