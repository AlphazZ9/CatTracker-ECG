### Added
- **ML Detector: heart rates of its training examples** (from Tom ECG
  Analysis): training keeps the lowest and highest mean heart rate of the
  recordings the model learnt from; the ML detector dialog and the training
  result show them, and an ML detection on a recording more than 10 %
  outside them ends with a warning in the status bar. Models trained before
  take the range from their training examples still on disk. Results
  unchanged.
