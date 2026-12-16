# Troubleshooting

*[Version française](DEPANNAGE.md)*

Start with the log and the self-test: together they say what went wrong in
most cases, and they are what to send with a bug report.

## Where is the log?

**More → Open log folder** in the app opens it. Otherwise it is the `logs`
folder of the sessions folder, in your home folder:

| System  | Folder                              |
|---------|-------------------------------------|
| macOS   | `~/.ecg_sessions/logs`              |
| Windows | `%USERPROFILE%\.ecg_sessions\logs`  |
| Linux   | `~/.ecg_sessions/logs`              |

Send `ecg_qt.log` (and `ecg_qt.log.1`… if the problem is older). Every
unexpected error is written with its full traceback, even when no dialog was
shown. Four files of 1 MB at most are kept. The log holds file paths and
messages, no signal data.

The one-click launcher has its own log for errors before the app starts:
`dernier_lancement.log` in `%LOCALAPPDATA%\TomECG` (Windows) or
`~/Library/Application Support/TomECG` (macOS).

## The app does not start: run the self-test

The self-test opens the window and its tabs, then, when given a recording,
runs Detect peaks, Analyze and Measure intervals on it (the last one through
the parallel worker processes), and writes `ok …` or the error to the file
named after the flag. It changes nothing.

- Standalone app, Windows (PowerShell, in the extracted folder):
  `& ".\Tom ECG Analysis.exe" --self-test "$env:USERPROFILE\Desktop\self_test.txt"`
- Standalone app, macOS (Terminal):
  `"/Applications/Tom ECG Analysis.app/Contents/MacOS/Tom ECG Analysis" --self-test ~/Desktop/self_test.txt`
- From the code or the launcher's environment:
  `python -m ecg --self-test self_test.txt tests/fixtures/synthetic_mouse_ecg.mat`

If the test passes but the app does not open on double-click, the computer
(antivirus, rights) is blocking it, not the app.

**Windows, "Failed to load Python DLL … python312.dll".** The extracted
folder is incomplete (extract the whole zip, not only the `.exe`), an
antivirus removed a file, or the folder sits in a synced OneDrive folder.
Details in [packaging/README_BUILD.md](../packaging/README_BUILD.md)
(in French).

## macOS: "cannot be opened" (Gatekeeper)

Neither the app nor the launcher is signed by an Apple developer, so macOS
blocks the first opening.

- macOS 15 (Sequoia) or later: try to open it once, click **Done**, then
  *System Settings > Privacy & Security* > **Open Anyway**, and confirm with
  your password.
- macOS 14 or earlier: right-click (or Ctrl-click) > **Open** > **Open**.
- "is damaged and can't be opened" (common on Apple Silicon for a downloaded
  app): in Terminal, `xattr -cr "/Applications/Tom ECG Analysis.app"`.
  For the launcher: `xattr -d com.apple.quarantine "/path/to/Lancer ECG.command"`
  (drag the file into Terminal to type its path), and `chmod +x` on the same
  path if macOS says the file is not executable.

## Qt: the window does not open

The interface uses Qt (PySide6), shipped with the app and installed by the
launchers.

- **Linux, "libEGL.so.1: cannot open shared object file"** (or another
  `lib…so` missing): Qt needs a few system libraries, e.g. on Ubuntu
  `sudo apt install libegl1 libgl1 libxkbcommon0 libfontconfig1 libdbus-1-3`.
- **Running from your own Python**: install the versions the app is tested
  with, `pip install -r requirements.txt -c packaging/constraints.txt`
  (see [Dependencies](DEPENDENCIES.md)).

## The file opens on the wrong channel

No channel name is assumed: opening a file lists its channels and asks which
one to analyse (a file with a single analysable channel takes it). **Choose
channel…** on the Recording sheet (click the file chip in the header) loads
another channel of the open file. With **Open the most ECG-like channel
directly** ticked in Settings, the app opens the channel that looks like an
ECG without asking: untick it to be asked again.

## Gaps in the signal (missing samples)

A file may hold missing samples (NaN or infinite values: a logger pause, a
lost packet, an export with gaps). They are found at load; each gap becomes
a noisy region of its own, note *Missing samples*, 50 ms wider than the gap
on each side, and the status line says how many gaps and how much time, in
orange. No R peak is taken from the gap or its margins, every RR interval
across it is left out of heart rate and HRV, and the Breathing tab looks
for no breath there. More in the [user guide](USER_GUIDE.md) (*Missing
samples*).

## No peaks, or far too many

- Check the sampling rate shown with the channel name in the header (it can
  be edited in Settings): a wrong rate shifts every window the detection uses.
- Check the channel (see above): an empty input shows only a few ADC steps
  of noise.
- Slow hearts (below ~450 bpm: deep anaesthesia, bradycardia) are detected
  reliably since version 7.5. A slow rhythm is also kept in the heart rate
  and HRV: Max RR has no default bound since version 7.6.
- Long flat or saturated stretches: mark them as noise (**Mark noise**),
  then **Detect peaks** again.

## Reset settings

Settings live in your home folder, one file each, and can be deleted while
the app is closed: `~/.ecg_qt_prefs.json` (appearance), `~/.ecg_marker_prefs.json`,
`~/.ecg_analyze_all.json`, `~/.ecg_channel_choice.json`,
`~/.ecg_prism_template.json`, `~/.ecg_segment_templates.json`,
`~/.ecg_wave_template.json`, `~/.ecg_ml_detector.json` / `.skops` (trained
detector) and the `~/.ecg_sessions` folder (saved sessions, the cohort
registry and the log — keep it if you want your sessions back).
