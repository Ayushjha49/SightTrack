import numpy as np
import pytest

from spyderweb.retrieval.index import FaceIndex
from spyderweb.retrieval.search import group_appearances, outcome_summary, search_tracks
from spyderweb.types import SearchResult, Template, TrackCandidate

rng = np.random.default_rng(0)


def unit(v: np.ndarray) -> np.ndarray:
    return (v / np.linalg.norm(v)).astype(np.float32)


def near(target: np.ndarray, similarity: float) -> np.ndarray:
    """A unit vector with roughly the given cosine similarity to `target`."""
    noise = unit(rng.normal(size=target.shape))
    noise = unit(noise - noise.dot(target) * target)  # orthogonal to target
    return unit(similarity * target + np.sqrt(1 - similarity**2) * noise)


def add(
    index: FaceIndex,
    vector: np.ndarray,
    track: int,
    frame: int,
    source: str = "clip.mp4",
    time_s: float | None = None,
):
    index.add(
        vector,
        source_id=source,
        frame_index=frame,
        timestamp_s=frame / 5 if time_s is None else time_s,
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


def test_top_r_limits_the_appearances_shown_never_the_matches(subject):
    # Five people far apart: five appearances, every match kept, the 3 best shown first.
    index = FaceIndex()
    for track in range(5):
        add(
            index,
            near(subject.vector, 0.4 + track / 50),
            track=track,
            frame=track,
            time_s=track * 10,
        )
    result = search_tracks([index], subject, threshold=0.36, top_r=3, target_fpir=0.01)

    appearances = group_appearances(result.candidates)
    assert len(result.candidates) == 5 and result.limit == 3
    assert [a.start_s for a in appearances[: result.limit]] == [40.0, 30.0, 20.0]
    assert outcome_summary(result).startswith("5 appearance(s)")  # the log counts all five


def test_a_long_appearance_never_hides_a_later_one(subject):
    # 24 short matches close together, then over 5 s later one weaker match. With room for
    # 20, the first 24 used to take every place and the weaker one never showed.
    index = FaceIndex()
    for track in range(24):
        start = track * 0.5
        add(index, near(subject.vector, 0.6), track=track, frame=track * 2, time_s=start)
        add(index, near(subject.vector, 0.55), track=track, frame=track * 2 + 1, time_s=start + 0.3)
    add(index, near(subject.vector, 0.42), track=99, frame=200, time_s=11.8 + 5.2)

    result = search_tracks([index], subject, threshold=0.36, top_r=20, target_fpir=0.01)

    appearances = group_appearances(result.candidates)
    assert len(appearances) == 2
    first, later = appearances
    assert (first.start_s, first.end_s, len(first.members)) == (0.0, 11.8, 24)
    assert (later.start_s, later.end_s, len(later.members)) == (17.0, 17.0, 1)
    assert later.best.track_id == 99
    assert outcome_summary(result).startswith("2 appearance(s)")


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


# Appearances: matches less than 5 s apart in one video are one card ---------------------


def match(rank, start, end=None, score=0.5, video="clip.mp4", best=None) -> TrackCandidate:
    """A match from `start` to `end` seconds (no end: only its best moment is known)."""
    return TrackCandidate(
        source_id=video,
        track_id=rank,
        best_frame_index=0,
        best_timestamp_s=start if best is None else best,
        score=score,
        quality=0.8,
        rank=rank,
        start_s=start if end is not None else None,
        end_s=end,
    )


def test_matches_under_5_seconds_apart_are_one_appearance():
    # The 11-second video: 12 short tracks of one person, each under 5 s after the last.
    matches = [match(i + 1, i * 0.9, i * 0.9 + 0.5, score=0.4 + i / 100) for i in range(12)]
    matches.append(match(13, 14.4, 15.0))  # 4.9 s after the last one ended at 10.4 s

    [appearance] = group_appearances(matches)

    assert appearance.start_s == 0.0
    assert appearance.end_s == 15.0
    assert appearance.best.rank == 12  # the highest score is the card's picture
    assert [m.rank for m in appearance.members] == list(range(1, 14))  # all kept, in time


def test_matches_5_seconds_or_more_apart_are_separate_appearances():
    # 2 s to 7 s is exactly 5 s apart, 9 s to 15.5 s more: three appearances, best first.
    matches = [match(1, 0.0, 2.0, score=0.45), match(2, 7.0, 9.0, score=0.6), match(3, 15.5)]

    appearances = group_appearances(matches)

    assert [(a.start_s, a.end_s) for a in appearances] == [(7.0, 9.0), (15.5, 15.5), (0.0, 2.0)]
    assert [[m.rank for m in a.members] for a in appearances] == [[2], [3], [1]]


def test_the_gap_uses_start_and_end_times_when_a_match_has_them():
    long = match(1, 0.0, 30.0, best=1.0)  # best face at 1 s, but the track lasts to 30 s
    later = match(2, 33.0)  # no start or end: its best moment is used

    [appearance] = group_appearances([later, long])

    assert (appearance.start_s, appearance.end_s) == (0.0, 33.0)


def test_the_pictures_of_an_appearance_are_in_the_order_of_their_times():
    # Each picture shows its best moment, which need not follow the order the tracks began:
    # this track starts at 0 s but its picture is from 7 s, after the next one's at 6 s.
    early_start = match(1, 0.0, 8.0, best=7.0)
    later_start = match(2, 1.0, 6.5, best=6.0)
    third = match(3, 2.0, 3.0, best=2.5)

    [appearance] = group_appearances([early_start, later_start, third])

    assert [m.best_timestamp_s for m in appearance.members] == [2.5, 6.0, 7.0]
    assert (appearance.start_s, appearance.end_s) == (0.0, 8.0)


def test_matches_in_two_videos_are_never_one_appearance():
    matches = [match(1, 3.0, 4.0, video="a.mp4"), match(2, 3.5, 4.0, score=0.7, video="b.mp4")]

    appearances = group_appearances(matches)

    assert [a.source_id for a in appearances] == ["b.mp4", "a.mp4"]
    assert all(len(a.members) == 1 for a in appearances)


def test_one_single_match_is_one_appearance():
    [appearance] = group_appearances([match(1, 4.2)])

    assert (appearance.start_s, appearance.end_s, appearance.best.rank) == (4.2, 4.2, 1)
    assert group_appearances([]) == []


def test_search_gives_each_track_its_start_and_end(subject):
    index = FaceIndex()
    add(index, near(subject.vector, 0.30), track=1, frame=0, time_s=0.0)  # below the level
    add(index, near(subject.vector, 0.60), track=1, frame=5, time_s=1.0)
    add(index, near(subject.vector, 0.50), track=1, frame=40, time_s=8.0)
    add(index, near(subject.vector, 0.50), track=2, frame=50, time_s=10.0)

    result = search_tracks([index], subject, threshold=0.36, top_r=10, target_fpir=0.01)

    first = next(c for c in result.candidates if c.track_id == 1)
    assert (first.start_s, first.end_s, first.best_timestamp_s) == (0.0, 8.0, 1.0)
    assert [len(a.members) for a in group_appearances(result.candidates)] == [2]


def test_the_log_counts_appearances_and_shows_the_score_as_a_percentage():
    found = SearchResult("s", "SUB-0001", "arcface_r50", 0.36, 0.01, 40, 0.524,
                         [match(1, 0.0, 1.0, score=0.524), match(2, 3.0, 4.0)])  # fmt: skip
    nothing = SearchResult("s", "SUB-0001", "arcface_r50", 0.36, 0.01, 40, 0.315)

    assert outcome_summary(found) == "1 appearance(s) · best 52%"
    assert outcome_summary(nothing) == "No match · 40 faces · closest 32%"
