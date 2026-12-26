"""The Qt wave-template editor: the Tk editor's drag rules and provenance,
and Apply writing to this recording's template only."""
from types import SimpleNamespace

from PySide6 import QtWidgets

from ecg.core.wave_template import WaveTemplate, _mouse_demo_beat
from ecg.qt.dialogs.wave_editor import WaveTemplateEditor


def test_drag_calibrate_and_apply(qtbot, monkeypatch, tmp_path):
    monkeypatch.setattr(QtWidgets.QMessageBox, "information", staticmethod(lambda *a, **k: 0))
    wt = WaveTemplate()
    bt, mb = _mouse_demo_beat()
    dlg = WaveTemplateEditor(None, wt, mean_beat=mb, beat_time=bt)
    qtbot.addWidget(dlg)
    c, hw = dlg.lm["T_peak"]
    # press on the T centre, drag it 3 ms later
    dlg._press(SimpleNamespace(inaxes=True, xdata=c, button=1))
    dlg._motion(SimpleNamespace(xdata=c + 3.0))
    dlg._release()
    assert dlg.lm["T_peak"] == [round(c + 3.0, 1), hw]
    assert dlg.src == "edited"
    # auto-calibrate: WaveTemplate.calibrate_from_beat
    ref = WaveTemplate()
    ref.calibrate_from_beat(bt, mb)
    dlg.auto_calibrate()
    assert {k: tuple(v) for k, v in dlg.lm.items()} == \
        {k: tuple(v) for k, v in ref.landmarks.items()}
    assert dlg.src == "auto-calibrated"
    # Two rows: Fit / Back to defaults, then Save as default / Cancel / Apply
    # (no file load / save, no refine: Tom ECG Analysis 6.5.0).
    texts = {b.text() for b in dlg.findChildren(QtWidgets.QPushButton) if b.text()}
    assert texts == {"Fit to this beat", "Back to defaults", "Save as default for new recordings",
                     "Cancel", "Apply"}
    assert dlg.windowTitle() == "Search windows"
    dlg.buttons["Apply"].click()
    assert dlg.saved and wt.confirmed and wt.source == "auto-calibrated"
    assert wt.landmarks == dlg.pending().landmarks


def test_applying_new_windows_measures_the_intervals_again(qtbot, monkeypatch):
    from ecg.qt.dialogs import wave_editor
    from ecg.qt.main_window import MainWindow
    w = MainWindow()
    qtbot.addWidget(w)
    measured = []
    monkeypatch.setattr(w.morphology, "measure", lambda then=None: measured.append(1) or True)
    monkeypatch.setattr(wave_editor.WaveTemplateEditor, "exec",
                        lambda self: self.apply() or 1)
    w.morphology.act_windows.trigger()
    assert measured == [1] and w.session_dirty
    assert "measuring the intervals again" in w.statusBar().currentMessage()
