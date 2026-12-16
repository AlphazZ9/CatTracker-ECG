### Results
- **Wavelet (CWT) detection finds the beats it missed** (from Tom ECG
  Analysis). Among energy peaks closer than a minimal RR only the strongest
  is kept (a P or T wave, or a breathing burst, no longer takes the R's
  place); the R is the highest point near the QRS, not the steep rebound
  after the S wave; a candidate under the score cut is kept when it has the
  energy of a beat. On Tom ECG Analysis's real 1 kHz recordings, beats found
  49–93 % → 99.4–100 %; on the synthetic test recording 1 174 → 1 301 of
  1 301. **Re-detect** recordings whose peaks were found with Wavelet.
