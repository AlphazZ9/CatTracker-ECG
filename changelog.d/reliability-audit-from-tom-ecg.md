### Results
- **Filtering on no longer applies a human-ECG cleaning.** After the
  band-pass, the signal went through NeuroKit's `ecg_clean`, which smooths
  over 20 ms, longer than a mouse QRS, and could move the peak to another
  wave. **Signal cleaning** (Settings) is now *none* by default; the other
  methods stay offered, marked as made for human ECG.
- **An interval where the detection missed a beat is left out of heart rate
  and HRV.** It was counted as one long interval, so a few missed beats were
  enough to raise SDNN and RMSSD. The strip says "spanning a removed or
  missed beat"; a missed beat refused in Review artifacts is a real pause and
  stays in.
- **A file without its sampling rate is no longer read at the rate of the
  file opened before.** Detect peaks asks for it (with the durations it
  would give), the Sampling rate field reads 0 = "from the file", and the
  rate's source is saved with the session and named in the exports
  ("Sampling rate source"). An older session of such a file says that its
  rate was never confirmed.
- **`.mat` files keep their exact sampling rate.** A rate that is not whole
  (sample interval of 972 µs: 1028.807 Hz) was rounded, so times drifted.
- **Invert signal is obeyed by Auto and Wavelet.** Their automatic polarity
  could turn the trace back after it was inverted by hand. A session saved
  before says the trace is now the other way up.
- **LF starts at 0.15 Hz by default** (0.4 Hz before), and VLF ends there.
  LF, LFn, HFn, LF/HF and VLF change; HF, heart rate and time-domain HRV do
  not. Rhythm & HRV has a **Bands** selector (0.15–1.5 Hz, 0.4–1.5 Hz,
  Behar 2018); results computed with another band read out of date.

### Tools
- **Reliability benchmark and past sessions to check again**
  (`python -m tools.reliability_benchmark`, `python -m tools.check_past_sessions`,
  `python -m tools.coupling_bench`), with the audit in `docs/audit/`.

### Added
- **Signal quality says what hinders reading the R peaks.** The 0–100 score
  and the template-correlation charts are replaced by the background noise
  (% of the R height), the artifacts (and their time), the possible missed
  beats and the agreement of the detectors, with a list of **Places to
  check**: a click shows each one on the trace, where the artifacts are
  shaded. The RR · HR strip no longer has a correlation lane.
- **Stimulation artifacts can be removed.** Settings › *Remove stimulation
  artifacts* drops the peaks on a pulse of the file's STIM channels that do
  not look like a beat (Filtering off only).
- **RMSSD limited by the sampling rate**, **LF/HF uncertain on short
  windows** and **HF past half the heart rate** are said in Rhythm & HRV,
  the report, Epochs, Sliding and Compare segments; the spectrum marks half
  the heart rate and the breathing rate.
- **Breathing: HR per breath and Swing vs rate views**, the **Breath–HR
  coupling** and **HF at breathing rate** tiles; the coupling leaves out the
  intervals HRV leaves out.

### Fixed
- **A failed filter or detector is said.** The status line says so and the
  reports state it as not applied; a session restored on such a trace reads
  out of date.
- **A registry that cannot be written is said.** Save session, the notes and
  the training examples say when the recent recordings list could not be
  updated.
