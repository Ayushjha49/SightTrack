"""QMUL-SurvFace protocol maths on synthetic embeddings (no dataset needed)."""

from pathlib import Path

import numpy as np

from spyderweb.evaluation import survface as sf


def unit(rows):
    rows = np.asarray(rows, dtype=np.float32)
    return rows / np.linalg.norm(rows, axis=1, keepdims=True)


def test_search_ranks_true_template_and_scores_strangers():
    data = sf.SurvFaceSet(
        gallery=[Path("1_cam1_1.jpg"), Path("1_cam1_2.jpg"), Path("2_cam1_1.jpg")],
        mated=[Path("1_cam2_1.jpg"), Path("2_cam2_1.jpg")],
        unmated=[Path("9_cam1_1.jpg")],
    )
    gallery = unit([[1, 0, 0], [1, 0.1, 0], [0, 1, 0]])
    mated = unit([[1, 0, 0], [0.9, 1, 0]])  # second probe is closer to id 2 but not perfect
    unmated = unit([[0, 0, 1]])
    scores = sf.search(data, gallery, mated, unmated)

    assert list(scores.mated_rank) == [1, 1]
    assert scores.unmated_best[0] < 0.01  # orthogonal stranger
    assert sf.fnir(scores, tau=0.5, rank=1) == 0.0
    assert sf.fnir(scores, tau=0.99, rank=1) == 0.5


def test_threshold_keeps_fpir_at_or_below_target():
    best = np.linspace(0, 1, 1001)
    tau = sf.threshold_at(best, 0.01)
    assert (best >= tau).mean() <= 0.01


def test_identity_split_is_stable_and_balanced():
    ids = [str(i) for i in range(2000)]
    share = np.mean([sf.is_validation(i) for i in ids])
    assert 0.45 < share < 0.55 and sf.is_validation("42") == sf.is_validation("42")
