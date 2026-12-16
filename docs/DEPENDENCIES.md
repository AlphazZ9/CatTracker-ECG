# Dependencies

What the app needs, why, which version it is tested with, and under which
licence. Three files hold the lists:

- [`requirements.txt`](../requirements.txt): what the app needs, with the
  lowest version it is known to work with;
- [`packaging/constraints.txt`](../packaging/constraints.txt): the exact
  versions the app is tested and shipped with. The one-click launchers, the
  standalone apps and the CI "shipped deps" jobs install these
  (`pip install -r requirements.txt -c packaging/constraints.txt`);
- [`setup.py`](../setup.py): the same list for `pip install -e .`.

The CI "newest deps" job installs the newest versions allowed by
`requirements.txt`, on Linux, so an upstream change shows up before it
reaches a build. Python: 3.12 for the shipped apps, the launchers and the CI.

## Required

| Package | Tested | Used for | Where | Licence |
|---|---|---|---|---|
| PySide6-Essentials (+ shiboken6) | 6.12.0 | the interface (Qt widgets) | `ecg/qt` | LGPL-3.0 |
| pyqtgraph | 0.14.0 | the fast charts (ECG trace, tachograms, quality) | `ecg/qt` | MIT |
| matplotlib | 3.10.8 | the other figures, on screen and in the exports | `ecg/app`, `ecg/qt`, `ecg/io` | PSF-based (matplotlib licence) |
| numpy | 2.4.4 | signals and arrays everywhere | all | BSD-3-Clause |
| scipy | 1.17.1 | filters, peak finding, Welch spectra, MATLAB v5 files | `ecg/core`, `ecg/io`, `ecg/experimental` | BSD-3-Clause |
| pandas | 2.3.3 | result tables, epochs, Excel / CSV exports | `ecg/core`, `ecg/io`, `ecg/app` | BSD-3-Clause |
| neurokit2 | 0.2.13 | HRV indices (time, frequency, non-linear), signal cleaning | `ecg/core/analysis.py`, `fast_dfa.py`, `fast_entropy.py` | MIT |
| PyWavelets | 1.10.0 | wavelet scales of the wavelet R-peak detector | `ecg/core/detection.py` | MIT / BSD-3-Clause |
| scikit-learn | 1.8.0 | the trainable (ML) R-peak detector; robust covariance of the autonomic indices | `ecg/core/ml_detector.py`, `autonomic.py` | BSD-3-Clause |
| skops | 0.16.0 | saving / loading the trained detector without pickle | `ecg/core/ml_detector.py` | MIT |
| openpyxl | 3.1.5 | the Excel workbook | `ecg/io/export.py` | MIT |
| Pillow | 12.2.0 | app icon, image grabs of `tools/capture_screenshots.py` | `ecg/app`, `tools` | MIT-CMU |

## Optional (one feature each)

Without them the app starts and works; the feature says what is missing.

| Package | Tested | Feature | Licence |
|---|---|---|---|
| h5py | 3.16.0 | MATLAB v7.3 (HDF5) files | BSD-3-Clause |
| neo (+ quantities 0.16.4) | 0.14.5 | Spike2 `.smr` files | BSD-3-Clause / BSD |
| pzfx | 0.3.1 | GraphPad Prism `.pzfx` export | MIT |

## Standard library only

SQLite (`sqlite3`, the cohort registry of `ecg/io/db.py`),
`multiprocessing` (parallel delineation).

## For development and the builds only

Not installed for users: `pytest`, `pytest-qt`, `pytest-timeout` (tests),
`ruff` (lint, CI), `pyinstaller` (standalone apps, `packaging/ecg.spec`),
`uv` (the launchers' installer, downloaded by them).

## Updating a version

1. Install the new version in a test environment and run the whole suite,
   golden master included (`pytest`; see [Development](DEVELOPMENT.md)).
2. A golden difference is a change of results: find out why before
   accepting it, and write it in [validation.md](validation.md).
3. Change `packaging/constraints.txt` and this table in the same commit.

From Tom ECG Analysis (`docs/DEPENDENCIES.md`), for the Qt interface.
