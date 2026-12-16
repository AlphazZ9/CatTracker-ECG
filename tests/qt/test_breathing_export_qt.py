"""The Breathing line of the Report tab (Qt): its Include tick decides
whether the breaths go out (ecg.io.breathing_export), and the ZIP gets the
tab's view."""
import numpy as np
import pytest
from PySide6 import QtCore

from ecg.core.metric_table import REPORT_BREATHING
from ecg.experimental.respiration import detect_breaths, peaks_basis
from ecg.qt.main_window import MainWindow
from tests.experimental.test_respiration import FS, _trace

SETTINGS = {"band": [150.0, 900.0], "blank_ms": [15.0, 35.0], "k": 1.5,
            "subtract": False, "tuned": True}


@pytest.fixture(scope="module")
def found():
    x, pk, _t_b = _trace(dur=40.0)
    return detect_breaths(x, FS, pk), pk


@pytest.fixture
def window(qtbot, found):
    res, pk = found
    w = MainWindow()
    qtbot.addWidget(w)
    rec = w.recording
    rec.signal.fs = FS
    rec.signal.time = np.arange(int(40 * FS)) / FS
    rec.signal.filepath = "breaths.mat"
    rec.detection.rpeaks_ok = pk
    rec.analysis.breathing = res
    rec.analysis.breathing_settings = SETTINGS
    rec.analysis.breathing_basis = peaks_basis(pk)
    return w


def _breathing_row(w):
    t = w.report.lines
    for r in range(t.rowCount()):
        data = t.item(r, 0).data(QtCore.Qt.ItemDataRole.UserRole)
        if data and data[0] == REPORT_BREATHING:
            return r
    raise AssertionError("no Breathing line")


def test_the_report_tab_include_decides(window, found):
    """On by default when up to date; unticked, the breaths are left out and
    the exports say so; out of date is off by default."""
    res, _pk = found
    w = window
    ctrl = w.figures.export_ctrl
    assert ctrl.report_line_states()[REPORT_BREATHING] == "up to date"
    data = ctrl.export_data()
    assert data.breathing is not None and data.breathing.n_breaths == res.n
    assert "Breathing" not in data.left_out
    assert ("breathing", "10_breathing_experimental") in ctrl.zip_figures(data.included)
    assert ctrl._figure_slot("breathing").fig is w.breathing.canvas.figure

    w.report.refresh()
    r = _breathing_row(w)
    tick = w.report.lines.item(r, 0)
    assert tick.checkState() == QtCore.Qt.CheckState.Checked
    assert "in the exports" in w.report.lines.item(r, 3).text()
    tick.setCheckState(QtCore.Qt.CheckState.Unchecked)         # the user unticks it
    data = ctrl.export_data()
    assert data.breathing is None
    assert "Breathing (experimental) (up to date)" in data.left_out
    r = _breathing_row(w)
    assert "left out of the exports" in w.report.lines.item(r, 3).text()

    w.figures.ui.report_include.clear()
    w.recording.analysis.breathing_basis = (0, 0)              # found on other peaks
    assert ctrl.report_line_states()[REPORT_BREATHING] == "out of date"
    assert ctrl.export_data().breathing is None


def test_csv_is_the_export_rows(window, found, tmp_path):
    res, _pk = found
    n = window.breathing.write_csv(str(tmp_path / "b.csv"))
    assert n == res.n
    head = (tmp_path / "b.csv").read_text(encoding="utf-8").splitlines()[0]
    assert "breath_in_analysis" in head and "large_burst" in head


def test_no_breath_has_no_include_tick(window):
    """Breaths searched for and none found: nothing to export, no tick."""
    w = window
    w.recording.analysis.breathing = _no_breaths()
    w.report.refresh()
    r = _breathing_row(w)
    tick = w.report.lines.item(r, 0)
    assert not tick.flags() & QtCore.Qt.ItemFlag.ItemIsEnabled
    assert "no breath to export" in w.report.lines.item(r, 3).text()
    assert w.figures.export_ctrl.export_data().breathing is None


def _no_breaths():
    from types import SimpleNamespace
    return SimpleNamespace(n=0, rows=lambda: [], movement=[])
