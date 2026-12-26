### Added
- **Wave amplitudes.** P, R, S and J-wave amplitudes from the PR baseline, in the recording's units, per row (ECG_Intervals) and as medians (Metrics). T amplitude stays hidden with QT. P duration is not measured: there is no validated P end yet.

### Changed
- **Interval exports for Prism.** The Prism export has PR / QRS as a median per minute (with the rows per minute) instead of a table of every beat: those rows are thousands, and with the rolling median they overlap. The Excel export keeps the rows on ECG_Intervals, adds ECG_Intervals_per_min, and moves the wave positions to ECG_Landmarks.
- **Rows left out as artifacts are named.** The Morphology status line says how many rows were left out as artifacts (on an anaesthetised mouse, mostly the breaths) and grades its colour on the rows that could be read.

### Fixed
- **A group table reads "NA" as text.** A condition, group or subject typed "NA" (noradrenaline), "N/A" or "null" came back empty from the Excel file.
- **Compare segments: Add segment no longer makes an invalid segment.** When the segments already reach the end of the recording, the new row's times are left empty, to type.
