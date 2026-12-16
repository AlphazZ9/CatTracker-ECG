### Tools
- **Detection benchmark** (`python -m tools.detection_benchmark`, from Tom
  ECG Analysis): scores every R-peak detector against the peaks you
  corrected by hand (the ML Detector's training examples): sensitivity, PPV,
  F1 and timing error, overall and by heart rate; the ML Detector by
  cross-validation. A test checks each detector on synthetic recordings
  whose beats are known. Results unchanged.

### Added
- [Troubleshooting](docs/TROUBLESHOOTING.md) / [Dépannage](docs/DEPANNAGE.md)
  and [Dependencies](docs/DEPENDENCIES.md).

### For developers
- **Changelog**: `CHANGELOG.md`, and one fragment per pull request in
  `changelog.d/` gathered by `python -m tools.changelog` (from Tom ECG
  Analysis); `CHANGELOG.md` merges with `merge=union` in git.
- CI: tests on macOS (Apple Silicon), a time limit per test, ruff (error
  rules).
