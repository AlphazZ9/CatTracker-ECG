# Development

*[Back to the README](../README.md) · [Methods](METHODS.md) · [Building and publishing the apps (FR)](../packaging/README_BUILD.md)*

Running from source, the code layout, and how the one-click launchers and the
standalone apps are made.

## Contents

- [Requirements](#requirements)
- [Installation](#installation)
- [Usage](#usage)
- [Project layout](#project-layout)
- [The Qt interface](#the-qt-interface-migration-in-progress)
- [Notes for contributors](#notes-for-contributors)
- [One-click launchers: full details and internals](#one-click-launchers-full-details-and-internals)
- [Standalone apps and publishing a version](#standalone-apps-and-publishing-a-version)

## Requirements

- Python ≥ 3.10
- See [`requirements.txt`](../requirements.txt) for the full dependency list.
  `h5py` is required only for MATLAB v7.3/HDF5 files; `pzfx` only for
  GraphPad Prism export.

## Installation

```bash
python -m venv .venv
.venv\Scripts\activate        # Windows
# source .venv/bin/activate    # macOS / Linux

pip install -r requirements.txt
# — or, for an editable install that also registers the `ecg-analysis`
#   console script and makes `import ecg` work from anywhere —
pip install -e .
```

## Usage

```bash
python -m ecg          # preferred entry point
python ecg_app.py       # backward-compatible entry point (same app)
ecg-analysis            # after `pip install -e .`
```

## Project layout

```text
.
├── ecg/
│   ├── __init__.py       # package version, architecture overview
│   ├── __main__.py       # `python -m ecg` entry point
│   ├── core/             # pure NumPy/SciPy/pandas — no UI, no file I/O
│   │   ├── recording.py      # state of one recording: signal (raw read-only),
│   │   │                     # detection, analysis; units
│   │   ├── models.py         # species physiology constants, experimental-context
│   │   │                     # reference ranges (built-in + user-editable custom),
│   │   │                     # shared dataclasses
│   │   ├── filtering.py      # bandpass, notch, normalize, downsample
│   │   ├── pipeline.py       # Detect peaks preparation: filters, ecg_clean,
│   │   │                     # polarity, the five detectors' candidates
│   │   ├── peak_editing.py   # accepted peaks after a threshold change or a
│   │   │                     # manual edit; signal-quality score
│   │   ├── windowed_hrv.py   # Epochs and Sliding HRV (Time course)
│   │   ├── detection.py      # R-peak detection, RR artifacts, rhythm /
│   │   │                     # abnormal-event classification (incl. AV delay)
│   │   ├── analysis.py       # HRV time/freq/non-linear (incl. multiscale
│   │   │                     # entropy), interval stats
│   │   ├── autonomic.py      # time-resolved CSI / CPI (Candia-Rivera 2025)
│   │   ├── spwvd.py          # time-resolved LF / HF (smoothed pseudo WVD)
│   │   ├── event_locked.py   # pre / post window means, Wilcoxon, ks / kp
│   │   │                     # calibration, per-subject aggregation
│   │   ├── wave_template.py  # beat-template calibration & delineation
│   │   └── ml_detector.py    # classical-ML R-peak detector, trainable from
│   │                         # reviewed recordings, hold-out confusion matrix
│   ├── services/          # the app's actions on ecg.core, without the UI
│   │   ├── analysis_service.py  # Analyze: artifact correction, analysis
│   │   │                     # window, analyse_core
│   │   ├── events_service.py    # abnormal-event classification (Events)
│   │   ├── autonomic_service.py # CSI / CPI and SPWVD LF / HF (Autonomic)
│   │   └── session_service.py   # the recording's side of a .ecgsession
│   ├── io/                # file formats and persistence
│   │   ├── loaders.py        # .mat / HDF5 signal loading
│   │   ├── session.py        # session save/load (JSON)
│   │   ├── export.py         # Excel and GraphPad Prism exporters
│   │   └── db.py             # SQLite recording registry + event-locked
│   │                         # cohort table
│   ├── figures/           # figures drawn on a Matplotlib Figure, no toolkit
│   ├── app/               # the application layer, no toolkit (no Qt, no Tk)
│   │   ├── state.py, tab_keys.py, freshness.py  # state of the views, what
│   │   │                      # each result was computed from
│   │   ├── *_controller.py    # one controller per responsibility:
│   │   │                      # analysis, detection, signal, navigation,
│   │   │                      # session, export, event-locked, plot
│   │   ├── autonomic_view.py, event_locked_view.py, report_view.py,
│   │   │   *_figure.py, *_helpers.py   # pure helpers of the views (tested)
│   │   ├── theme.py, plots.py # figure colours / presets, matplotlib defaults
│   │   ├── dialogs.py         # message boxes / file choosers, relayed to
│   │   │                      # the interface that installed itself
│   │   └── assets/            # window / taskbar icon
│   └── qt/                # the interface (PySide6 + PyQtGraph)
│       ├── app.py, main_window.py   # start-up, window, jobs, menus
│       ├── figure_host.py     # the "app" the controllers draw into
│       ├── tabs/, dialogs/, widgets/  # one module per tab / window
│       └── workers.py, errors.py, session.py, theme.py
├── examples/            # analysing a recording from a script
├── ecg_app.py             # thin backward-compatible entry point
├── setup.py               # `pip install -e .` packaging
├── requirements.txt
├── docs/                # User Guide, Methods, Glossary, this file
├── packaging/           # PyInstaller spec, constraints.txt, README_BUILD.md
├── Lancer ECG.bat / Lancer ECG.command  # one-click launchers
└── README.md / README.fr.md
```

`ecg.core` has no dependency on `ecg.io` or any interface, and `ecg.services`,
`ecg.figures` and `ecg.app` none on a user-interface toolkit
(`tests/core/test_core_ui_free.py`): the detection and HRV algorithms are pure
functions that can be tested, scripted, or reused without launching the GUI.

## The interface (Qt)

The interface is PySide6, with PyQtGraph for the ECG traces
(`python -m ecg`, also `python -m ecg.qt`). It replaced the CustomTkinter
interface (`ecg/ui`), removed in this version once the Qt one had been
validated against it (docs/validation.md): same scientific code, same
parameters and defaults, same exports, same session files.

```bash
python -m ecg [recording.mat]
```

The result figures and tables are drawn by `ecg.app` (the figure code and
controllers of the former interface, moved without their Tk widgets) into
Qt canvases through `ecg/qt/figure_host.py`. Its tests (`tests/qt/`,
pytest-qt) run headless, each in a profile folder of its own.

### Background jobs and errors (Qt)

- **Jobs** (`ecg/qt/workers.py`, `MainWindow.run_job`):
  - A computation runs in a pool thread on a snapshot of its inputs. Only its `on_done` callback writes the result, on the main thread.
  - Cancel stops every running job at its next `progress_cb` checkpoint; the algorithms are not modified for this.
  - Several jobs may run at once: the progress row shows the newest.
- **Stale results are dropped, never shown:**
  - for a file closed meanwhile (the generation number);
  - for peaks that changed while the job ran (`peaks_bound=True`: Analyze, frequency / non-linear HRV, intervals, Compare segments, Time course, artifact review).
- **Errors** (`ecg/qt/errors.py`):
  - A failing job, an error while showing a result, and any uncaught exception of the main thread or of a worker thread are logged with their traceback.
  - They are shown in a non-blocking dialog, one at a time; the window stays open.
  - Log file: `~/.ecg_sessions/logs/ecg_qt.log` (rotated at 1 MB, 3 kept; ⋯ > Open log folder).
- **Unsaved changes** (peaks, edits, results, regions) are offered for saving on Open and Quit. Running jobs are cancelled and waited for on exit.

## Scripting an analysis

The scientific code runs without the interface: `ecg.core` (algorithms),
`ecg.io` (files) and `ecg.services` (the app's actions). An example analyses
one recording with the default parameters (FilterParams: Auto detector, no
filtering, threshold 0.5) and writes a summary, the RR
series and the epochs:

```bash
python examples/analyse_recording.py path/to/recording.mat --out results
```

`tests/regression/test_script_example.py` checks that it gives the app's
own numbers.

## Notes for contributors

- **Changelog**: a pull request adds its own file in `changelog.d/`
  (`### Section` headings, then the entries as they will read) and never
  edits `CHANGELOG.md`, so pull requests open together don't conflict.
  `python -m tools.changelog` previews the result; before a release,
  `--collect --version X.Y.Z` writes it into `CHANGELOG.md` and deletes the
  fragments. See `changelog.d/README.md`.
- Run `python -m pytest -q` for the automated suite. It covers detection,
  HRV interval validation, segment statistics, and ML persistence/splitting;
  GUI workflows, file-format variations, and wave delineation still need
  broader integration coverage.
- `tests/regression/` holds the reference ("golden master") outputs of the
  whole pipeline: a synthetic recording is checked on every run, and real
  recordings, kept outside the repository, with
  `python tools/golden_master.py check <files.mat> --ref <folder>`. See
  [validation.md](validation.md) (in French) before changing a number.
- **Detection benchmark** (`python -m tools.detection_benchmark --out bench`):
  every detector, with the default settings, against the R-peaks corrected
  by hand that the ML Detector's training examples keep (`~/.ecg_sessions/
  ml_training`): sensitivity, PPV, F1 and timing error (±10 ms tolerance,
  `ecg/core/peak_scoring.py`), overall, by heart-rate band and per recording
  (`bench/benchmark.csv`). The channel, crop and noisy regions come from each
  recording's saved session; the ML Detector is cross-validated (5 groups of
  recordings). `--search FOLDER` finds moved recordings by name. Run it
  before and after a change to detection. `tests/core/test_detection_benchmark.py`
  does the same in CI on synthetic recordings whose beats are known, with a
  floor per detector. From Tom ECG Analysis.
- The speed-ups of `ecg/core` give the numbers of the code they replace:
  NeuroKit's entropy count and DFA windows (`fast_entropy.py`,
  `fast_dfa.py`, each checked against NeuroKit when it is installed), the
  parallel delineation (`delineation_pool.py`), the Savitzky-Golay
  smoothing of the delineation (`filtering.savgol_smooth`) and the batched
  per-beat quantities of Detect and Events (`detection.py`).
  `tests/core/test_speedups.py` compares each one to the original; keep it
  that way when optimising, and run the golden master on long recordings.
- The window (`ecg/qt/main_window.py`) and its tabs delegate the work to the
  controllers of `ecg/app/*_controller.py` — see each controller's docstring
  for its area of responsibility.
- Interpret measurements using reference data appropriate to the animal
  strain and experimental protocol; the application does not currently grade
  metrics against protocol-specific reference ranges.

## One-click launchers: full details and internals

For users who just want to run the app (no Python knowledge needed). Get
the repository folder (`git clone`, or on GitHub **Code > Download ZIP**,
then extract the whole ZIP), and double-click the launcher in that folder:

| System | Launcher |
| --- | --- |
| Windows | `Lancer ECG.bat` |
| macOS (Apple Silicon or Intel) | `Lancer ECG.command` |

- **First launch: an Internet connection is required.** The launcher
  installs [uv](https://docs.astral.sh/uv/) if it is missing, a private
  Python 3.12 (never your system Python, nor Apple's) and the libraries from `requirements.txt` — a few minutes and
  roughly 400 MB. A window shows the progress (messages in French).
- **Later launches** start the app directly, in a few seconds, and work
  offline. Libraries are reinstalled automatically only when
  `requirements.txt` changes (e.g. after updating the folder).
- **Folder used** (delete it to reinstall from scratch; your settings in
  `~/.ecg_*` are not touched):
  - Windows: `%LOCALAPPDATA%\TomECG` (uv's download cache is in
    `%LOCALAPPDATA%\uv\cache`).
  - macOS: `~/Library/Application Support/TomECG` (cache: `~/.cache/uv`).
- **Windows:** the app opens without a console window; Python errors, if
  any, are written to `dernier_lancement.log` in the folder above. Running
  `"Lancer ECG.bat" debug` from a command prompt keeps the console open to
  show errors. If SmartScreen warns about the file, click *More info >
  Run anyway*.
- **macOS, first launch (Gatekeeper):** on macOS 15 (Sequoia) or later,
  double-click once, click **Done**, then open *System Settings > Privacy &
  Security*, scroll down, click **Open Anyway** next to `Lancer ECG.command`
  and confirm with your password. On macOS 14 or earlier, right-click (or
  Ctrl-click) `Lancer ECG.command` > **Open**, then confirm. Only needed
  once. If that is not enough, run in Terminal: `xattr -d com.apple.quarantine "/path/to/Lancer
  ECG.command"` (drag the file into the Terminal window to type its path),
  and `chmod +x` on the same path if macOS says the file is not executable.
  The macOS launcher has not yet been tested on a real Mac.

**Internals.** The launchers install the libraries of `requirements.txt`
pinned to the tested versions of
[`packaging/constraints.txt`](../packaging/constraints.txt)
(`uv pip install -r requirements.txt -c packaging/constraints.txt`), not the
latest releases. They store a SHA-256 fingerprint of both files in the folder
above and reinstall only when one of them changes. They stop with an error
if `ecg_app.py`, `requirements.txt` or `packaging/constraints.txt` cannot be
found next to them, i.e. if the launcher was moved out of the extracted
repository folder.

## Standalone apps and publishing a version

The ready-to-run apps (Windows, macOS Apple Silicon, macOS Intel) are built by
GitHub Actions from `packaging/ecg.spec` (PyInstaller) and published on the
[Releases page](https://github.com/AlphazZ9/CatTracker-ECG/releases/latest).
How to publish a new version, and the first-launch warnings of these unsigned
apps, are explained in [`packaging/README_BUILD.md`](../packaging/README_BUILD.md)
(in French).
