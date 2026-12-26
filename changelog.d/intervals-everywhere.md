### Added
- **PR and QRS in the comparisons and the time course** (from Tom ECG Analysis 6.5.0). Once the intervals are measured, Compare segments shows the median PR, QRS and the P, R, S and J wave amplitudes of each segment (T only while QT is reported), and they go into its exports and the Prism tables. Epochs gain PR and QRS per epoch (figure, table, Prism), and Event-locked gains PR / QRS before and after each event.
- **The mean beat shows where the beats were measured.** Morphology & Intervals draws the measured P onset, QRS onset and J point (median of the rows) with the PR and QRS spans, and a small graph of PR and QRS over time, where a jump stands out.
- **Narrow, Prism-like column plots** for the interval distributions, with their numbers and definitions.

### Changed
- **Compare measures the intervals itself.** When the recording's intervals are not measured yet, a click on Compare first runs Measure intervals, then the comparison. A refused measurement is tried again on the next click.
- **Intervals measured after Event-locked, Epochs or Compare** refresh them: Event-locked reads out of date, the epochs are computed again, and the comparison drops out of the exports until Compare is run again.

### Fixed
- **The Excel and Prism exports of the Report tab now include the Compare segments result** while it is current (same recording, peaks and intervals). They looked for it where the Qt app never put it, so it was always left out.
