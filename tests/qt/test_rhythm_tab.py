"""Analyze in the Qt interface: the same numbers as the app's reference
outputs (core, frequency and non-linear HRV), and the Rhythm & HRV figures
and tables drawn by the shared figure code."""
from pathlib import Path

import numpy as np
import pytest

from ecg.core import analysis
from ecg.qt.main_window import MainWindow
from tests.regression import golden

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "tests" / "fixtures" / "synthetic_mouse_ecg.mat"

pytestmark = pytest.mark.skipif(not analysis.NK_AVAILABLE, reason="neurokit2 not installed")


@pytest.fixture
def analysed(qtbot):
    w = MainWindow()
    qtbot.addWidget(w)
    w.resize(1400, 900)
    w.show()
    w.open_path(str(FIXTURE))
    w.detection.cb_method.setCurrentIndex(0)      # Auto: the reference's analysed scenario
    w.detection.detect()
    qtbot.waitUntil(lambda: w.recording.detection.rpeaks_ok is not None, timeout=60000)
    w.analyze()

    def _done() -> bool:          # analyse_core leaves empty freq / non-linear frames
        r = w.recording.analysis.results or {}
        return all(r.get(k) is not None and not r[k].empty for k in ("hrv_freq", "hrv_nonlin"))
    qtbot.waitUntil(_done, timeout=120000)
    qtbot.waitUntil(lambda: w.statusBar().currentMessage() == "Analysis done", timeout=30000)
    yield w
    w.jobs.cancel_all()
    w.jobs.wait(5000)


def test_analyze_gives_the_reference_results(qtbot, analysed):
    ref, manifest = golden.load(ROOT / "tests" / "regression" / "reference", "synthetic_mouse_ecg")
    r = analysed.recording.analysis.results
    # DFA is not computed by Analyze: "DFA not computed", then Compute DFA
    # (as the reference) fills it in the background.
    nl = r["hrv_nonlin"]
    assert nl.attrs["dfa_computed"] is False and np.isnan(nl["HRV_DFA_alpha1"].values[0])
    assert "Compute DFA" in analysed.figures.lbl_nonlin_status.text()
    analysed.compute_dfa()
    qtbot.waitUntil(lambda: nl.attrs["dfa_computed"] is True, timeout=60000)
    qtbot.waitUntil(lambda: analysed.statusBar().currentMessage().startswith("DFA done"),
                    timeout=30000)
    assert "Compute DFA" not in analysed.figures.lbl_nonlin_status.text()
    # The reference's analysis/core/results also holds the frequency, non-linear
    # and interval frames added after Analyze: compare those parts separately.
    later = ("/hrv_freq/", "/hrv_nonlin/", "/intervals/")
    core = {k: v for k, v in golden.flatten(r, "analysis/core/results").items()
            if not any(x in k for x in later)}
    new = dict(core)
    new.update(golden.flatten(r["hrv_freq"], "analysis/frequency"))
    new.update(golden.flatten(r["hrv_nonlin"], "analysis/nonlinear"))
    tol = manifest["tolerance"]
    diffs = golden.compare({k: ref[k] for k in new}, new, tol["rtol"], tol["atol"])
    if diffs and golden.package_changes(manifest):
        pytest.xfail("library versions differ from the reference")
    assert diffs == []


def test_rhythm_figures_and_tables_are_drawn(analysed):
    host = analysed.figures
    for name in ("rr", "poincare", "psd", "rr_hist"):
        assert host.slot(name).figure.axes, name
    assert "RMSSD" in host.txt_td.toPlainText()
    assert host.txt_fd.toPlainText() and host.txt_nl.toPlainText()
    assert host.txt_td.tsv                       # "copy as a table" available
    from ecg.core.metric_table import rhythm_rows
    tab = analysed.rhythm
    n_rows = len(rhythm_rows(tab._table))
    assert tab.table.rowCount() > n_rows        # the rows + their group headers
    assert host._rhythm_cards and host.slot("asymmetry").figure.axes


def test_a_peak_edit_clears_the_results(qtbot, analysed):
    tab, rec = analysed.detection, analysed.recording
    tab.btn_edit.setChecked(True)
    tab.plot.set_window(40, 42)
    tab._clicked(float(rec.detection.rpeaks_ok[300]) / rec.signal.fs, "left")
    assert rec.analysis.results is None
    assert not analysed.figures.slot("rr").figure.axes
    assert analysed.btn_analyze.isEnabled()


def test_analyze_result_dropped_when_peaks_change_meanwhile(qtbot):
    w = MainWindow()
    qtbot.addWidget(w)
    w.open_path(str(FIXTURE), check_session=False)
    w.detection.detect()
    qtbot.waitUntil(lambda: w.recording.detection.rpeaks_ok is not None, timeout=60000)
    w.analyze()
    w.detection.apply_threshold()                  # the threshold applied while it runs
    qtbot.waitUntil(lambda: not w._active, timeout=120000)
    assert w.recording.analysis.results is None
    assert "peaks changed" in w.statusBar().currentMessage()
    w.jobs.cancel_all()
    w.jobs.wait(5000)


def test_recompute_entropy_cap_and_spike_markers(qtbot, analysed):
    import numpy as np
    import pandas as pd
    from ecg.core.analysis import analyse_hrv_nonlinear
    w = analysed
    r = w.recording.analysis.results
    before = r["hrv_freq"].copy()
    tab = w.rhythm
    # Recompute frequency alone: the same numbers, non-linear untouched
    nl = r["hrv_nonlin"]
    tab.btn_freq.click()
    qtbot.waitUntil(lambda: w.statusBar().currentMessage() == "Frequency HRV recomputed",
                    timeout=60000)
    pd.testing.assert_frame_equal(r["hrv_freq"], before)
    assert r["hrv_nonlin"] is nl
    # the entropy cap reaches the non-linear computation
    tab.sp_entropy.setValue(300)
    ctl = w.figures.analysis_ctrl
    assert ctl.entropy_cap() == 300
    tab.btn_nonlin.click()
    qtbot.waitUntil(lambda: w.statusBar().currentMessage() == "Non-linear HRV recomputed",
                    timeout=120000)
    lo, hi = ctl.results_rr_bounds()
    ref = analyse_hrv_nonlinear(w.figures._windowed_peaks(), w.recording.signal.fs,
                                max_beats=300, rr_min_ms=lo, rr_max_ms=hi,
                                breaks=ctl.hrv_breaks())
    pd.testing.assert_frame_equal(r["hrv_nonlin"], ref)
    # spike markers: the layer toggles, Review steps through the flagged beats
    spikes = w.figures.ui.rr_spike_times
    tab.btn_spikes.setChecked(not tab.btn_spikes.isChecked())
    assert w.figures.ui.show_spike_markers == tab.btn_spikes.isChecked()
    if spikes is not None and len(spikes):
        tab.btn_review.click()
        t0, t1 = w.detection.plot.window()
        assert any(t0 <= s <= t1 for s in np.asarray(spikes))
        assert w.tabs.currentWidget() is w.detection


def test_clear_edits_and_go_to(qtbot, analysed):
    w = analysed
    det, d = w.detection, w.recording.detection
    peaks = d.rpeaks_ok.copy()
    det.btn_edit.setChecked(True)
    det._clicked(float(peaks[50] / w.recording.signal.fs), "left")
    assert len(d.manual_excluded) == 1 and len(d.rpeaks_ok) == len(peaks) - 1
    det.clear_edits()
    assert not d.manual_excluded and (d.rpeaks_ok == peaks).all()
    assert w.recording.analysis.results is None
    det.undo()                                         # Clear Edits is undoable
    assert len(d.manual_excluded) == 1
    det.go_to(100.0)
    t0, _t1 = det.plot.window()
    assert abs(t0 - 100.0) < 1e-6
    det.go_to(1e6)                                     # kept inside the recording
    _t0, t1 = det.plot.window()
    assert t1 <= float(w.recording.signal.time[-1]) + 1e-6


def test_tab_states_follow_the_freshness(qtbot, analysed):
    from ecg.app.tab_keys import TAB_HRV, TAB_ORDER
    w = analysed
    w.refresh_tab_states()
    i = TAB_ORDER.index(TAB_HRV)
    assert w.tabs.tabToolTip(i).startswith(f"{TAB_HRV}: up to date")
    det, d = w.detection, w.recording.detection
    det.btn_edit.setChecked(True)
    det._clicked(float(d.rpeaks_ok[30] / w.recording.signal.fs), "left")
    w.refresh_tab_states()
    assert not w.tabs.tabToolTip(i).startswith(f"{TAB_HRV}: up to date")


def test_the_tachograms_zoom_and_come_back(qtbot, tmp_path):
    """The tachograms zoom as the ECG trace: the plain wheel zooms the time
    (0.8 times per notch, both lanes on one axis, never past the whole);
    their bar: a box zoom, Back / Forward / Home, Save; Reset zoom brings
    every chart back to its drawn view."""
    import numpy as np
    from PySide6 import QtCore, QtGui
    from ecg.qt.widgets.rhythm_charts import RhythmCharts
    charts = RhythmCharts()
    nav = charts.tacho_nav
    for c in (charts.tacho, charts.tacho_rr, nav):
        qtbot.addWidget(c)
    for c in (charts.tacho, charts.tacho_rr):
        c.resize(600, 200)
        c.show()
    rng = np.random.default_rng(0)
    rr = 115 + rng.normal(0, 3, 600)
    charts.set_results({"rr_ms": rr, "rr_t_s": np.cumsum(rr) / 1000.0,
                        "rr_valid": np.ones(len(rr), bool)})
    vb = charts.tacho.getPlotItem().getViewBox()
    home = vb.viewRange()[0]

    def wheel(chart, ctrl: bool = False, delta: int = 120) -> None:
        pos = QtCore.QPointF(300, 100)
        mods = (QtCore.Qt.KeyboardModifier.ControlModifier if ctrl
                else QtCore.Qt.KeyboardModifier.NoModifier)
        ev = QtGui.QWheelEvent(pos, chart.mapToGlobal(pos.toPoint()).toPointF(),
                               QtCore.QPoint(0, 0), QtCore.QPoint(0, delta),
                               QtCore.Qt.MouseButton.NoButton, mods,
                               QtCore.Qt.ScrollPhase.NoScrollPhase, False)
        chart.wheelEvent(ev)

    wheel(charts.tacho)                                     # no Ctrl needed
    zoomed = vb.viewRange()[0]
    assert abs((zoomed[1] - zoomed[0]) - 0.8 * (home[1] - home[0])) < 1e-6
    # the RR lane follows (one time axis)
    assert np.allclose(charts.tacho_rr.getPlotItem().getViewBox().viewRange()[0], zoomed)
    for _ in range(20):
        wheel(charts.tacho_rr, delta=-120)                  # out: never past the whole
    assert np.allclose(vb.viewRange()[0], home)
    wheel(charts.tacho, ctrl=True)
    assert vb.viewRange()[0][1] - vb.viewRange()[0][0] < home[1] - home[0]

    # The Zoom tool: a box (time and height), then Back / Forward / Home.
    class Drag:
        def __init__(self, p0, p1):
            self.p0, self.p1 = p0, p1

        def button(self):
            return QtCore.Qt.MouseButton.LeftButton

        def buttonDownPos(self, *_a):
            return self.p0

        def pos(self):
            return self.p1

        def isStart(self):
            return False

        def isFinish(self):
            return True

        def accept(self):
            pass

    before = vb.viewRange()
    nav.set_mode("zoom")
    r = vb.boundingRect()
    vb.mouseDragEvent(Drag(QtCore.QPointF(r.width() * 0.3, r.height() * 0.2),
                           QtCore.QPointF(r.width() * 0.6, r.height() * 0.8)))
    boxed = vb.viewRange()
    assert boxed[0][1] - boxed[0][0] < before[0][1] - before[0][0]
    assert boxed[1][1] - boxed[1][0] < before[1][1] - before[1][0]
    nav.go_back()
    assert np.allclose(vb.viewRange()[0], before[0])        # the view before the box
    nav.go_forward()
    assert np.allclose(vb.viewRange()[0], boxed[0])
    nav.go_home()
    assert np.allclose(vb.viewRange()[0], home) and not nav.act_back.isEnabled()
    nav.set_mode("")
    out = nav.save_image(str(tmp_path / "tachos.png"))
    assert out and (tmp_path / "tachos.png").stat().st_size > 1000
    wheel(charts.tacho)
    charts.reset_zoom()
    assert np.allclose(vb.viewRange()[0], home)


def test_poincare_ellipse_is_drawn_and_pairs_beyond_the_scale_marked(qtbot):
    """The SD1 / SD2 ellipse reaches the screen (the time-series downsampling
    dropped it), and each pair beyond the drawn scale has its triangle at the
    edge, placed again as the view moves."""
    import numpy as np
    import pandas as pd
    from ecg.qt.widgets.rhythm_charts import RhythmCharts
    charts = RhythmCharts()
    qtbot.addWidget(charts.poincare)
    charts.poincare.resize(400, 400)
    charts.poincare.show()
    rng = np.random.default_rng(1)
    rr = 115 + rng.normal(0, 3, 800)
    rr[[100, 300, 500]] = (230.0, 60.0, 240.0)              # a few extreme intervals
    nl = pd.DataFrame({"HRV_SD1": [2.5], "HRV_SD2": [3.5]})
    charts.set_results({"rr_ms": rr, "rr_t_s": np.cumsum(rr) / 1000.0,
                        "rr_valid": np.ones(len(rr), bool), "hrv_nonlin": nl})
    x, _y = charts.p_ellipse.getData()                      # what is drawn
    assert x is not None and len(x) > 50
    a, b = charts._p_pairs
    (x0, x1), (y0, y1) = charts.poincare.getPlotItem().getViewBox().viewRange()
    out = int(((a < x0) | (a > x1) | (b < y0) | (b > y1)).sum())
    assert out > 0 and charts.poincare_beyond == out and len(charts.p_edge.data) == out
    ex, ey = charts.p_edge.getData()
    assert (ex >= x0).all() and (ex <= x1).all() and (ey >= y0).all() and (ey <= y1).all()
    charts.poincare.getPlotItem().getViewBox().setRange(xRange=(0, 300), yRange=(0, 300),
                                                         padding=0)
    assert len(charts.p_edge.data) == 0                     # all in view: no marks


def test_tachogram_draws_every_beat_at_any_zoom(qtbot):
    """A long recording on the tachograms: one line through every beat, the
    same in a wide view and zoomed in (no running median, nothing the zoom
    smooths); the time in minutes in a wide view, seconds zoomed in; many
    flagged beats short ticks at the bottom, few of them rings at their value."""
    import numpy as np
    from ecg.qt.widgets.rhythm_charts import RhythmCharts
    charts = RhythmCharts()
    for c in (charts.tacho, charts.tacho_rr):
        qtbot.addWidget(c)
        c.resize(700, 220)
        c.show()
    rng = np.random.default_rng(2)
    rr = 115 + rng.normal(0, 3, 20000)                      # ~38 min of mouse beats
    t = np.cumsum(rr) / 1000.0
    spikes = t[::200]                                        # 100 flagged beats
    charts.set_results({"rr_ms": rr, "rr_t_s": t, "rr_valid": np.ones(len(rr), bool)},
                       spikes=spikes)
    qtbot.wait(20)
    vb = charts.tacho.getPlotItem().getViewBox()
    assert charts.t_line.isVisible()
    assert not hasattr(charts, "t_trend") and not hasattr(charts, "r_trend")
    # The line's data, not what pyqtgraph draws of it (the min and the max
    # of each pixel column: every beat's extreme, at the screen's resolution).
    x, y = charts.t_line.xData, charts.t_line.yData
    assert len(x) == len(rr)                                # every beat, wide view
    np.testing.assert_allclose(y, 60_000.0 / rr)
    axis = charts.tacho.getAxis("bottom")
    assert axis.tickStrings([600.0, 1200.0], 1.0, 600.0) == ["10", "20"]   # minutes
    assert charts.t_flag.opts["symbol"] == "|"              # many: ticks at the bottom
    # Zoomed in on 6 s: the very same data, seconds, rings.
    t0 = float(spikes[50]) - 3.0
    vb.setXRange(t0, t0 + 6.0, padding=0)
    charts._refresh_view()
    x2, y2 = charts.t_line.xData, charts.t_line.yData
    assert len(x2) == len(rr)
    np.testing.assert_array_equal(y2, y)
    assert charts.t_line.isVisible()
    assert axis.tickStrings([2.0], 1.0, 1.0) != ["0.0333333"]
    assert axis._span() <= 600.0
    assert charts.t_flag.opts["symbol"] == "o"              # few: rings at the beat


def test_figures_are_exported_in_the_publication_style(analysed, monkeypatch, tmp_path):
    """Export figures: each figure as PNG (300 dpi), PDF and SVG (text kept
    as text), on white whatever the theme on screen."""
    from PySide6 import QtGui, QtWidgets
    from ecg.qt import theme
    theme.apply(QtWidgets.QApplication.instance(), theme.DARK.name, 1.0)
    from ecg.qt.figure_host import QtFileDialog
    monkeypatch.setattr(QtFileDialog, "askdirectory", staticmethod(lambda **_k: str(tmp_path)))
    analysed.figures.export_ctrl.export_figures()
    out = next(tmp_path.glob("*_ECG_figures_*"))
    pngs = sorted(p.stem for p in out.glob("*.png"))
    assert pngs and pngs == sorted(p.stem for p in out.glob("*.pdf")) \
        == sorted(p.stem for p in out.glob("*.svg"))
    img = QtGui.QImage(str(out / (pngs[0] + ".png")))
    assert img.pixelColor(2, 2).name() == "#ffffff"            # white, not the dark theme
    svg = (out / (pngs[0] + ".svg")).read_text(encoding="utf-8")
    assert "<text" in svg                                      # text kept as text


def _title(chart) -> str:
    import re
    return re.sub(r"<[^>]+>", "", chart.getPlotItem().titleLabel.text).replace("&nbsp;", " ")


def test_charts_carry_titles_with_their_figures_and_a_light_grid(analysed):
    """The Tk figures' titles ("RR Intervals · mean ... ms · SD ...") on the
    charts, a grid on their major ticks, the RR data in blue apart from the
    heart rate in red; the context line says what the results rest on."""
    from ecg.qt import theme
    p = theme.current()
    c = analysed.rhythm.charts
    rr = _title(c.tacho_rr)
    assert rr.startswith("RR intervals") and "mean " in rr and " ms" in rr and "SD " in rr
    assert _title(c.tacho).startswith("Instantaneous HR") and "bpm" in _title(c.tacho)
    assert "SD1" in _title(c.poincare) and "SD2" in _title(c.poincare)
    assert _title(c.mse).startswith("Multiscale entropy")
    assert "LF/HF" in _title(c.psd)
    assert "valid intervals" in _title(c.hist)
    for chart in (c.tacho, c.tacho_rr, c.poincare, c.psd):
        # Vertical grid lines only: from the x axis, none from the left one.
        axis = chart.getAxis("bottom")
        assert axis.grid == 255 and axis.style["maxTickLevel"] == 0
        assert axis.tickPen().color().name().lower() == p.GRID.lower()
        assert chart.getAxis("left").grid is False
    assert c.r_line.opts["pen"].color().name().lower() == p.plot_rr.lower()
    # The heart rate in the text colour: red is the alarm's and the R peaks'.
    assert c.t_line.opts["pen"].color().name().lower() == p.TEXT.lower()
    assert not hasattr(analysed, "strip")             # no context line


def test_tachogram_marks_and_figures_match_the_cards(analysed):
    """The HR title's mean is the Heart rate card's (60000 / mean NN);
    excluded beats are crosses, flagged beats rings: told apart by shape."""
    c = analysed.rhythm.charts
    mean = analysed.recording.analysis.results["hr"]["mean"]
    assert f"mean {mean:.0f} bpm" in _title(c.tacho)
    assert c.t_excl.opts["symbol"] == "x" and c.r_excl.opts["symbol"] == "x"
    assert c.t_flag.opts["symbol"] == "o"
    assert analysed.rhythm.btn_spikes.text() == "▲▼ Flagged beats"


def test_power_spectrum_bands_are_filled_under_the_curve(qtbot):
    """The spectrum's bands filled under the curve in their colours, their
    powers in the corner, the scale fitted to the curve (not down to the
    noise floor)."""
    import numpy as np
    import pandas as pd
    from ecg.qt.widgets.rhythm_charts import RhythmCharts
    charts = RhythmCharts()
    qtbot.addWidget(charts.psd)
    f = np.linspace(0.0, 5.0, 501)
    pw = 50.0 * np.exp(-f) + 0.5
    freq = pd.DataFrame({"HRV_VLF": [12.3], "HRV_LF": [45.6], "HRV_HF": [7.89],
                         "HRV_LFHF": [5.78]})
    charts.set_results({"hrv_freq": freq},
                       psd={"freqs": f, "psd": pw,
                            "bands": [(0.0, 0.15), (0.15, 1.5), (1.5, 5.0)]})
    assert len(charts._s_bands) == 3
    for area in charts._s_bands:
        assert area.opts["fillLevel"] is not None and area.opts["fillBrush"] is not None
    legend = charts.s_legend.textItem.toPlainText()
    for text in ("VLF", "12.3 ms²", "LF", "45.6 ms²", "HF", "7.89 ms²"):
        assert text in legend
    (_x0, _x1), (y0, y1) = charts.psd.getPlotItem().getViewBox().viewRange()
    assert y0 > np.log10(0.5) - 0.5 and y1 < np.log10(pw.max()) + 0.5


def test_the_tachogram_toolbar_shows_on_hover_only(qtbot):
    """The bar under the tachograms keeps its room but is drawn only while
    the pointer is over the charts or the bar, or a tool is on."""
    from PySide6 import QtCore, QtGui
    from ecg.qt.widgets.rhythm_charts import RhythmCharts
    charts = RhythmCharts()
    nav = charts.tacho_nav
    qtbot.addWidget(nav)
    nav.show()
    assert nav._fx.opacity() == 0.0 and nav.isVisible()
    QtCore.QCoreApplication.sendEvent(charts.tacho, QtGui.QEnterEvent(
        QtCore.QPointF(5, 5), QtCore.QPointF(5, 5), QtCore.QPointF(5, 5)))
    assert nav._fx.opacity() == 1.0
    QtCore.QCoreApplication.sendEvent(charts.tacho, QtCore.QEvent(QtCore.QEvent.Type.Leave))
    nav._hide_timer.timeout.emit()
    assert nav._fx.opacity() == 0.0
    nav.set_mode("zoom")
    assert nav._fx.opacity() == 1.0                         # a tool on: kept shown
    nav.set_mode("")
    assert nav._fx.opacity() == 0.0


def test_result_tables_have_compact_rows(analysed):
    """The metric table's rows are about as tall as their text."""
    t = analysed.rhythm.table
    assert t.rowCount() > 0
    assert t.rowHeight(0) <= t.fontMetrics().height() + 8


def test_power_spectrum_axis_is_labelled_at_its_decades_only():
    from ecg.qt.widgets.rhythm_charts import DecadeAxis
    axis = DecadeAxis(orientation="left")
    import numpy as np
    vals = [-1.0, float(np.log10(2)), 0.0, float(np.log10(30)), 1.0, 2.0]
    assert axis.logTickStrings(vals, 1.0, 1.0) == ["0.1", "", "1", "", "10", "100"]
