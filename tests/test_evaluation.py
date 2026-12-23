from pathlib import Path

import numpy as np
import pytest

from spyderweb.evaluation.degradation import (
    CLEAN,
    Degradation,
    Sweep,
    scale_for_interocular,
    yaw_proxy,
)
from spyderweb.evaluation.gallery import load_gallery, make_split, save_split
from spyderweb.evaluation.metrics import (
    SearchOutcome,
    by_subgroup,
    cmc,
    error_vs_reject,
    fnir,
    fnir_at_fpir,
    fpir,
    threshold_at_fpir,
)
from spyderweb.evaluation.protocol import GalleryEntry, Probe, outcome_for, rank_tracks
from spyderweb.retrieval.index import FaceIndex
from spyderweb.retrieval.threshold import calibrate, min_searches_for

# Metrics, checked against hand-computed values ---------------------------------------------


def mated(rank, score, quality=0.5, group="f"):
    return SearchOutcome(
        "m", True, score, true_rank=rank, true_score=score, probe_quality=quality,
        subgroup={"gender": group},
    )  # fmt: skip


def non_mated(best):
    return SearchOutcome("n", False, best)


OUTCOMES = [
    mated(1, 0.70),
    mated(1, 0.40),
    mated(2, 0.50),
    mated(None, None),
    non_mated(0.20),
    non_mated(0.30),
    non_mated(0.45),
    non_mated(None),
]


def test_fpir_counts_non_mated_searches_at_or_above_threshold():
    assert fpir(OUTCOMES, 0.30) == 0.5  # 0.30 and 0.45 of 4
    assert fpir(OUTCOMES, 0.50) == 0.0


def test_fnir_counts_misses_by_rank_and_threshold():
    assert fnir(OUTCOMES, 0.45, rank=1) == 0.75  # only the 0.70 rank-1 search is a hit
    assert fnir(OUTCOMES, 0.45, rank=2) == 0.5  # rank-2 0.50 now counts too


def test_cmc_ignores_threshold():
    curve = cmc(OUTCOMES, max_rank=3)
    assert curve.tolist() == [0.5, 0.75, 0.75]


def test_threshold_at_fpir_achieves_the_target():
    tau = threshold_at_fpir(OUTCOMES, 0.25)
    assert fpir(OUTCOMES, tau) <= 0.25
    value, used = fnir_at_fpir(OUTCOMES, 0.25)
    assert used == tau and value == fnir(OUTCOMES, tau)


def test_error_vs_reject_drops_lowest_quality_first():
    outcomes = [mated(None, None, quality=0.1), mated(1, 0.9, quality=0.9)]
    curve = dict(error_vs_reject(outcomes, threshold=0.5, fractions=(0.0, 0.5)))
    assert curve == {0.0: 0.5, 0.5: 0.0}


def test_subgroup_breakdown_reports_sizes():
    groups = by_subgroup([mated(1, 0.9, group="f"), mated(None, None, group="m")], "gender",
                         lambda o: fnir(o, 0.5))  # fmt: skip
    assert groups == {"f": (0.0, 1), "m": (1.0, 1)}


def test_calibration_threshold_meets_target_fpir():
    scores = np.linspace(0, 1, 1001)
    result = calibrate(scores, 0.01, "arcface_r50", 0.0)
    assert np.mean(scores >= result.threshold) <= 0.01
    assert result.reliable == (min_searches_for(0.01) <= 1001)


# Degradation --------------------------------------------------------------------------------


def test_degradation_is_deterministic_and_changes_the_image():
    image = np.random.default_rng(0).integers(0, 255, (120, 160, 3), dtype=np.uint8)
    noisy = Degradation(noise_sigma=10, seed=3)
    assert np.array_equal(noisy.apply(image, 5), noisy.apply(image, 5))
    assert not np.array_equal(noisy.apply(image, 5), image)
    assert np.array_equal(CLEAN.apply(image), image)
    assert Degradation(scale=0.5).apply(image).shape == (60, 80, 3)


def test_sweep_levels_and_labels():
    sweep = Sweep("jpeg", "jpeg_quality", [100, 30])
    (_, clean), (_, low) = sweep.degradations()
    assert clean.label() == "clean" and low.label() == "jpeg_quality30"
    resolution = Sweep("res", "interocular_px", [16])
    [(_, d)] = resolution.degradations(clean_interocular_px=64)
    assert d.scale == pytest.approx(0.25)
    assert scale_for_interocular(10, 32) == 1.0  # never upscales


def test_yaw_proxy_is_zero_for_frontal_and_signed_for_turned_faces():
    frontal = np.array([[40, 50], [70, 50], [55, 65], [45, 80], [65, 80]], np.float32)
    turned = frontal.copy()
    turned[2, 0] = 68
    assert yaw_proxy(frontal) == pytest.approx(0.0, abs=1e-6)
    assert yaw_proxy(turned) > 30


# Gallery and protocol -----------------------------------------------------------------------


def test_gallery_loading_and_frozen_split(tmp_path: Path):
    for vid in ("VOL-001", "VOL-002", "VOL-003", "VOL-004", "VOL-005"):
        folder = tmp_path / "gallery" / vid
        folder.mkdir(parents=True)
        (folder / "ref.jpg").write_bytes(b"x")
        (folder / "clip_2m_indoor_1.mp4").write_bytes(b"x")
    (tmp_path / "gallery" / "VOL-001" / "meta.yaml").write_text("gender: f\neyewear: yes\n")
    (tmp_path / "gallery" / "VOL-001" / "ref_2.jpg").write_bytes(b"x")

    volunteers = load_gallery(tmp_path / "gallery")
    assert len(volunteers) == 5
    assert volunteers[0].clips[0].distance == "2m" and volunteers[0].clips[0].lighting == "indoor"
    assert volunteers[0].subgroup == {"gender": "f", "eyewear": "True"}
    assert [p.name for p in volunteers[0].references] == ["ref.jpg", "ref_2.jpg"]

    split = make_split([v.identity for v in volunteers], seed=1)
    every = (
        split.validation.gallery
        + split.validation.withheld
        + split.test.gallery
        + split.test.withheld
    )
    assert sorted(every) == sorted(v.identity for v in volunteers)
    assert make_split([v.identity for v in volunteers], seed=1) == split  # reproducible

    path = tmp_path / "split.json"
    save_split(path, split)
    with pytest.raises(FileExistsError):
        save_split(path, split)


def unit(v):
    return (v / np.linalg.norm(v)).astype(np.float32)


def test_protocol_ranks_true_identity_and_flags_non_mated():
    rng = np.random.default_rng(0)
    alice, bob, stranger = (unit(rng.normal(size=512)) for _ in range(3))
    entries = []
    for identity, vector in (("A", alice), ("B", bob)):
        index = FaceIndex()
        noisy = unit(vector + 0.5 * unit(rng.normal(size=512)))  # same person, different capture
        index.add(
            noisy, source_id=f"{identity}.mp4", frame_index=0, timestamp_s=0,
            track_id=1, bbox=(0, 0, 1, 1), quality=0.7,
        )  # fmt: skip
        entries.append(GalleryEntry(identity, Path(f"{identity}.mp4"), index))
    gallery_ids = {"A", "B"}

    probe = Probe("A:ref", (Path("a.jpg"),), "A", {})
    found = outcome_for(probe, rank_tracks(entries, alice), gallery_ids)
    assert found.mated and found.true_rank == 1 and found.true_score > 0.5

    outsider = Probe("x", (Path("x.jpg"),), None, {})
    absent = outcome_for(outsider, rank_tracks(entries, stranger), gallery_ids)
    assert not absent.mated and absent.best_score < 0.3
