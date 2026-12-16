### Results
- **No Max RR by default: a bradycardia stays in the heart rate and HRV**
  (from Tom ECG Analysis). Max RR used to default to 333 ms (180 bpm, an
  awake mouse): every longer RR interval was excluded from the heart rate
  (mean, min) and from HRV. Settings now shows Max RR as **none** (no upper
  bound); type a value to exclude longer intervals as before. Min RR is
  unchanged. Sessions saved with a Max RR keep it. Re-analyse recordings
  with slow episodes before comparing them with older exports.
- When a Max RR is set and runs of consecutive intervals exceed it (a slow
  rhythm, not isolated missed beats), Analyze says how many and how slow,
  and offers a Max RR that keeps them.
