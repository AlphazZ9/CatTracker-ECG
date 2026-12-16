"""Synthetic mouse ECG beat trains for the detection tests: a P-QRS-T beat
at a set heart rate with respiratory and LF modulation, white noise and
baseline wander, rebuilt bit for bit from a seed (no binary file)."""
from __future__ import annotations

import numpy as np

FS = 2000.0
DURATION_S = 120.0


def _beat(fs: float, p_amp: float) -> "tuple[np.ndarray, int]":
    """P (-40 ms), QRS, T (+22 ms); the R peak's index in the array."""
    t = np.arange(int(-0.060 * fs), int(0.050 * fs)) / fs
    p = p_amp * np.exp(-((t + 0.040) / 0.005) ** 2)
    qrs = (1.0 * np.exp(-(t / 0.0018) ** 2)
           - 0.35 * np.exp(-((t + 0.0035) / 0.0015) ** 2)
           - 0.45 * np.exp(-((t - 0.004) / 0.0018) ** 2))
    tw = 0.18 * np.exp(-((t - 0.022) / 0.007) ** 2)
    return p + qrs + tw, int(np.argmin(np.abs(t)))


def train(hr_bpm: float, seed: int, noise: float, wander: float,
          duration_s: float = DURATION_S, fs: float = FS) -> np.ndarray:
    """*duration_s* of beats at *hr_bpm* (RSA at 2.5 Hz +-3 %, LF +-4 %)."""
    rng = np.random.default_rng(seed)
    n = int(duration_s * fs)
    rr0 = 60.0 / hr_bpm
    times, t = [], 0.1
    while t < duration_s - 0.1:
        rr = rr0 * (1.0 + 0.03 * np.sin(2 * np.pi * 2.5 * t)
                    + 0.04 * np.sin(2 * np.pi * 0.3 * t)
                    + 0.005 * rng.standard_normal())
        times.append(t)
        t += rr
    x = noise * rng.standard_normal(n)
    x += wander * np.sin(2 * np.pi * 0.2 * np.arange(n) / fs)
    shape, r0 = _beat(fs, p_amp=0.12)
    for tb in times:
        a = int(round(tb * fs)) - r0
        if 0 <= a and a + len(shape) <= n:
            x[a:a + len(shape)] += 5.0 * (1.0 + 0.02 * rng.standard_normal()) * shape
    return x


def train_with_truth(hr_bpm: float, seed: int, noise: float, wander: float,
                     premature: int = 0, dropped: int = 0,
                     duration_s: float = DURATION_S) -> "tuple[np.ndarray, np.ndarray]":
    """``_train``'s recording and the sample index of every R peak placed in
    it (the truth the detectors are scored against). Same signal as
    ``_train`` for the same arguments and the default duration."""
    rng = np.random.default_rng(seed)
    n = int(duration_s * FS)
    rr0 = 60.0 / hr_bpm
    times, t, k = [], 0.1, 0
    prem_at = set(rng.choice(np.arange(50, 600), size=premature, replace=False).tolist())
    drop_at = set(rng.choice(np.arange(650, 900), size=dropped, replace=False).tolist())
    while t < duration_s - 0.1:
        # RSA at 2.5 Hz (±3 %) and a slow LF drift (±4 %)
        rr = rr0 * (1.0 + 0.03 * np.sin(2 * np.pi * 2.5 * t)
                    + 0.04 * np.sin(2 * np.pi * 0.3 * t)
                    + 0.005 * rng.standard_normal())
        k += 1
        if k in prem_at:
            times.append(t + 0.65 * rr)           # premature ...
            t += 2.0 * rr                          # ... then compensatory pause
            continue
        if k not in drop_at:
            times.append(t)
        t += rr
    x = noise * rng.standard_normal(n)
    x += wander * np.sin(2 * np.pi * 0.2 * np.arange(n) / FS)
    shape, r0 = _beat(FS, p_amp=0.12)
    truth = []
    for tb in times:
        a = int(round(tb * FS)) - r0
        if 0 <= a and a + len(shape) <= n:
            x[a:a + len(shape)] += 5.0 * (1.0 + 0.02 * rng.standard_normal()) * shape
            truth.append(a + r0)
    return x, np.asarray(truth, dtype=np.int64)
