import numpy as np
import pytest

from spyderweb.retrieval.index import FaceIndex
from spyderweb.retrieval.search import search_tracks
from spyderweb.types import Template

rng = np.random.default_rng(0)


def unit(v: np.ndarray) -> np.ndarray:
    return (v / np.linalg.norm(v)).astype(np.float32)


def near(target: np.ndarray, similarity: float) -> np.ndarray:
    """A unit vector with roughly the given cosine similarity to `target`."""
    noise = unit(rng.normal(size=target.shape))
    noise = unit(noise - noise.dot(target) * target)  # orthogonal to target
    return unit(similarity * target + np.sqrt(1 - similarity**2) * noise)


def add(index: FaceIndex, vector: np.ndarray, track: int, frame: int, source: str = "clip.mp4"):
    index.add(
        vector,
        source_id=source,
        frame_index=frame,
        timestamp_s=frame / 5,
        track_id=track,
        bbox=(0, 0, 10, 10),
        quality=0.8,
    )


@pytest.fixture
def subject() -> Template:
    vector = unit(rng.normal(size=512))
    return Template("SUB-0001", "arcface_r50", 1, 1, vector)


def test_one_candidate_per_track_using_its_best_frame(subject):
    index = FaceIndex()
    add(index, near(subject.vector, 0.40), track=1, frame=0)
    add(index, near(subject.vector, 0.60), track=1, frame=1)
    add(index, near(subject.vector, 0.50), track=2, frame=2)

    result = search_tracks([index], subject, threshold=0.36, top_r=10, target_fpir=0.01)

    assert [c.track_id for c in result.candidates] == [1, 2]
    assert result.candidates[0].best_frame_index == 1
    assert result.candidates[0].score == pytest.approx(0.60, abs=1e-4)
    assert [c.rank for c in result.candidates] == [1, 2]


def test_below_threshold_is_an_explicit_no_match_with_closest_score(subject):
    index = FaceIndex()
    add(index, near(subject.vector, 0.20), track=1, frame=0)
    add(index, near(subject.vector, 0.31), track=2, frame=1)

    result = search_tracks([index], subject, threshold=0.36, top_r=10, target_fpir=0.01)

    assert result.is_no_match
    assert result.best_score == pytest.approx(0.31, abs=1e-4)
    assert result.faces_searched == 2


def test_searches_across_several_videos(subject):
    a, b = FaceIndex(), FaceIndex()
    add(a, near(subject.vector, 0.5), track=1, frame=0, source="a.mp4")
    add(b, near(subject.vector, 0.7), track=1, frame=0, source="b.mp4")

    result = search_tracks([a, b], subject, threshold=0.36, top_r=10, target_fpir=0.01)

    assert [c.source_id for c in result.candidates] == ["b.mp4", "a.mp4"]


def test_top_r_limits_candidates(subject):
    index = FaceIndex()
    for track in range(5):
        add(index, near(subject.vector, 0.5), track=track, frame=track)
    result = search_tracks([index], subject, threshold=0.36, top_r=3, target_fpir=0.01)
    assert len(result.candidates) == 3


def test_index_save_and_load_round_trip(tmp_path, subject):
    index = FaceIndex()
    add(index, near(subject.vector, 0.5), track=7, frame=3)
    index.save(tmp_path)

    loaded = FaceIndex.load(tmp_path)

    assert len(loaded) == 1
    assert loaded.records[0] == index.records[0]
    assert loaded.search(subject.vector, k=1)[0][0] == pytest.approx(0.5, abs=1e-4)


def test_index_takes_its_size_from_the_first_face_and_handles_empty(tmp_path):
    index = FaceIndex()
    add(index, unit(rng.normal(size=128)), track=1, frame=0)
    assert index.dim == 128
    with pytest.raises(ValueError):
        add(index, unit(rng.normal(size=512)), track=2, frame=1)

    empty = FaceIndex()
    empty.save(tmp_path / "empty")
    assert len(FaceIndex.load(tmp_path / "empty")) == 0
    assert FaceIndex.load(tmp_path / "empty").search(unit(rng.normal(size=128)), k=5) == []
