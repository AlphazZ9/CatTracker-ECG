"""Peak threshold reference below ~450 bpm (apply_threshold).

At 250-400 bpm the candidate search also finds a noise bump in each RR
interval; the reference prominence used to be the median of every
candidate and fell to the noise level, so those bumps passed the threshold
(1.2-2.7x too many peaks). The reference is now the median of the beats'
population (_dominant_candidates / _beat_reference).
"""
from __future__ import annotations

import numpy as np
import pytest

import ecg.core.detection as D
from ecg.core import pipeline
from ecg.core.models import FilterParams
from tests.core.synthetic_trains import DURATION_S, FS, train


def _detect(x: np.ndarray, fs: float, adaptive_window_s: float = 30.0) -> np.ndarray:
    b = pipeline.prepare_signal(x, int(fs), FilterParams().to_dict())
    D._REF_CACHE.update(cands=None)
    acc, _, _ = D.apply_threshold(b["signal_flt"], b["all_cands"], b["all_proms"],
                                  0.5, fs, adaptive_window_s=adaptive_window_s)
    return np.sort(acc)


@pytest.mark.parametrize("hr", [250, 300, 350, 400])
@pytest.mark.parametrize("noise", [0.03, 0.15])
def test_low_heart_rate_one_peak_per_beat(hr: int, noise: float) -> None:
    x = train(float(hr), seed=7, noise=noise, wander=0.2)
    expected = int(DURATION_S * hr / 60)
    assert abs(len(_detect(x, FS)) - expected) <= 2


@pytest.mark.parametrize("hr", [450, 600, 800])
def test_fast_heart_rate_still_exact(hr: int) -> None:
    x = train(float(hr), seed=7, noise=0.15, wander=0.2)
    expected = int(DURATION_S * hr / 60)
    assert abs(len(_detect(x, FS)) - expected) <= 2


def test_global_mode_low_heart_rate() -> None:
    # Window longer than the recording: global mode.
    x = train(300.0, seed=7, noise=0.15, wander=0.2)
    assert abs(len(_detect(x, FS, adaptive_window_s=500.0)) - 600) <= 2


def test_dominant_candidates_sliding_max() -> None:
    fs = 1000.0
    cands = np.array([0, 100, 150, 400, 900, 1000])
    proms = np.array([5.0, 1.0, 6.0, 2.0, 3.0, 3.0])
    dom = D._dominant_candidates(cands, proms, fs, half_window_s=0.2)
    # 0 is beaten by 150 (within 200 samples); ties both count.
    assert dom.tolist() == [False, False, True, True, True, True]
    assert D._dominant_candidates(np.array([], dtype=int), np.array([]), fs).size == 0


def test_beat_reference_ignores_noise_majority() -> None:
    proms = np.concatenate([np.full(10, 10.0), np.full(30, 0.3)])
    dom = np.concatenate([np.ones(10, bool), np.zeros(30, bool)])
    assert D._beat_reference(proms, dom) == pytest.approx(10.0)
    # Plain median when there are not two dominant candidates.
    assert D._beat_reference(proms, np.zeros(40, bool)) == pytest.approx(0.3)


def test_beat_reference_equals_median_when_beats_dominate() -> None:
    proms = np.random.default_rng(0).uniform(8.0, 12.0, 50)
    assert D._beat_reference(proms, np.ones(50, bool)) == pytest.approx(float(np.median(proms)))


def test_window_references_match_the_scalar_rule() -> None:
    """The row-at-once windows (_beat_reference_rows) give _beat_reference
    of each window's candidates."""
    rng = np.random.default_rng(3)
    for _ in range(20):
        n = int(rng.integers(5, 400))
        cands = np.sort(rng.choice(n * 60 + 10, n, replace=False))
        proms = np.round(rng.exponential(1.0, n), 1)
        D._REF_CACHE.update(cands=None)
        refs = D._local_reference_proms(cands, proms, 1000.0, 2.0)
        dom = D._dominant_candidates(cands, proms, 1000.0)
        glob = D._beat_reference(proms, dom)
        for i, c in enumerate(cands):
            sel = (cands >= c - 1000) & (cands <= c + 1000)
            want = D._beat_reference(proms[sel], dom[sel]) if sel.sum() >= 4 else glob
            assert refs[i] == pytest.approx(want)
