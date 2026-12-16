### Changed
- **Opening a file asks which channel to analyse** (from Tom ECG Analysis).
  No channel named "ECG" is looked for any more: the file's channels are
  listed, the analysable ones to pick from (rate, duration, and "looks like
  an ECG" on the one that does, selected first), the others greyed out with
  the reason (empty input of a few ADC steps, flat, under 5 s). A file with
  a single analysable channel takes it without asking; a saved session
  reopens on its own channel. **Settings → Open the most ECG-like channel
  directly** (off by default, remembered) skips the question. **Choose
  channel…** on the Recording sheet (it replaces Channels of the file…)
  loads another channel of the open file. Results unchanged for a given
  channel.
