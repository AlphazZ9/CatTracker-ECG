# Changelog

What changed from one version of CatTracker ECG to the next, for the people
who use it. Versions are the tags of this repository; the ready-to-run apps
of each are on the Releases page. Changes still in `changelog.d/` (one file
per pull request) are gathered under "Unreleased" before a release
(`python -m tools.changelog --collect --version X.Y.Z`, see
[changelog.d/README.md](changelog.d/README.md)).

A change that can move a result is marked **Results**: re-analyse the
recordings concerned before comparing them with older exports. Each change of
results is also written, with the values it touches, in
[docs/validation.md](docs/validation.md).

## Unreleased

## 7.5.0 — 2026-12-11

- One version number, in `ecg/__init__.py`, read by the build and the
  release workflow (#39); leftovers of the former Tk interface removed (#40).
- Lighter charts: vertical grid only, no context strip, every beat drawn in
  the tachograms at any zoom (#38).
- Segment templates: a file with an unreadable or duplicate entry is backed
  up before it is rewritten (#37, #38).

## 7.4.0 — 2026-12-10

### Results
- **R-peak detection below ~450 bpm**: the threshold's reference is the
  typical beat's prominence (from Tom ECG Analysis 6.3.0) (#34).
- **Signal quality score** independent of the heart rate (#34).
- **Missing samples** become automatic noisy regions (#34).
- **Band-pass low cut-off**: the value typed is the one applied (it was
  raised to 0.01 × Nyquist) (#37).

### Added
- **Analyze all** computes every module (#34).
- 22 chart colour palettes, for the charts and the exported figures (#36).
- Lighter charts and the audit fixes of the interface (#33, #35).

## 7.3.0 — 2026-12-08

- Breathing tab (experimental), and the additions of Tom ECG Analysis
  6.2.2–6.2.5: markers, polarity hint, noise undo, spectrum around noisy
  regions, DFA on demand, missed beats in the review, Compare segments
  views, figures in the publication style (#31, #32).

## 7.1.0 — 2026-11-25

- The red and white Qt interface, laid out as the Tk one (#19–#30).

## 7.0.0 — 2026-11-25

- The interface is Qt (PySide6); the CustomTkinter one is removed. Every
  number is checked against Tom ECG Analysis 6.2.0 by the golden master
  (`tests/regression/`, [docs/validation.md](docs/validation.md)).
