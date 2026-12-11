"""The look of the window: labels cut with "…" (whole in text() and the
tooltip), the "?" help, empty figures offering their command, the quality
charts framed on the beats, landmark names that never overlap, a warning
shown once, the quality score coloured by its grade."""
import numpy as np
from PySide6 import QtWidgets

from ecg.qt.widgets.beat_chart import label_rows
from ecg.qt.widgets.mpl_canvas import MplCanvas
from ecg.qt.widgets.quality_charts import QualityCharts, scale_start
from ecg.qt.widgets.shell import ElidedLabel, help_badge


def test_elided_label_keeps_its_whole_text(qtbot):
    text = "synthetic_mouse_ecg.mat · ECG · 2000 Hz · subject_01"
    lbl = ElidedLabel(text)
    qtbot.addWidget(lbl)
    lbl.resize(90, 20)
    lbl.show()
    lbl.grab()                                         # paints it
    assert lbl.text() == text and text in lbl.toolTip()
    assert lbl.minimumSizeHint().width() <= 80
    lbl.resize(600, 20)
    lbl.grab()
    assert lbl.toolTip() == ""                         # whole again: no tooltip


def test_elided_label_tooltip_follows_a_new_text(qtbot):
    """A cut file name, then a shorter one with its own tooltip: the
    tooltip names the new file, not the old one (Codex, PR 29)."""
    lbl = ElidedLabel("a_very_long_recording_name_that_will_not_fit.smr")
    qtbot.addWidget(lbl)
    lbl.setToolTip("/data/old/a_very_long_recording_name_that_will_not_fit.smr")
    lbl.resize(90, 20)
    lbl.show()
    lbl.grab()
    assert "old" in lbl.toolTip()
    lbl.resize(600, 20)
    lbl.setText("short.smr")
    lbl.setToolTip("/data/new/short.smr")
    lbl.grab()
    assert lbl.toolTip() == "/data/new/short.smr"


def test_help_badge_holds_its_text():
    badge = help_badge("Click: that beat")
    assert badge.text() == "?" and badge.toolTip() == "Click: that beat"


def test_empty_figure_offers_its_command_while_it_can_run(qtbot):
    canvas = MplCanvas()
    qtbot.addWidget(canvas)
    src = QtWidgets.QPushButton("Compute")
    qtbot.addWidget(src)
    ran = []
    canvas.set_placeholder("Click Compute: the indices appear here.")
    canvas.set_placeholder_action("Compute", lambda: ran.append(1), src)
    assert canvas._stack.currentWidget() is canvas._empty
    assert not canvas._empty_btn.isHidden() and canvas._empty_btn.isEnabled()
    src.setEnabled(False)
    assert not canvas._empty_btn.isEnabled()
    src.setEnabled(True)
    canvas._empty_btn.click()
    assert ran == [1]
    canvas.update_figure(lambda fig: fig.add_subplot().plot([0, 1]))
    assert canvas._stack.currentWidget() is not canvas._empty


def test_quality_scales_start_under_the_bulk_of_the_beats(qtbot):
    rng = np.random.default_rng(0)
    v = np.r_[0.97 + 0.01 * rng.standard_normal(1000), [0.2, 0.3, 0.5]]
    lo = scale_start(v)
    assert 0.5 <= lo <= 0.85 and lo < np.percentile(v, 1)
    assert scale_start(np.full(10, 0.2)) == 0.5          # never under the floor
    charts = QualityCharts()
    t = np.arange(len(v), dtype=float)
    charts.set_series({"t": t, "v": v, "roll_t": t, "roll": v, "all": v})
    shown = len(charts.t_points.data) + len(charts.t_below.data)
    assert shown == len(v) and len(charts.t_below.data) == int((v < lo).sum())
    heights = list(charts.h_bars.opts["height"]) + list(charts.h_below.opts["height"])
    assert sum(heights) == len(v)                        # every beat counted once


def test_landmark_names_never_overlap():
    spans = [(-65, -55), (-50, -40), (-16, -6), (-8, 2), (-2, 8), (3, 13), (9, 19), (48, 58)]
    rows = label_rows(spans)
    for i in range(len(spans)):
        for j in range(i + 1, len(spans)):
            if rows[i] == rows[j]:
                (a0, a1), (b0, b1) = spans[i], spans[j]
                assert a1 <= b0 or b1 <= a0


def test_a_warning_shows_once(qtbot):
    from ecg.qt.main_window import MainWindow
    w = MainWindow()
    qtbot.addWidget(w)
    w.show()
    w.set_status("Something went wrong", warn=True)
    assert w.statusBar().currentMessage() == "Something went wrong"
    assert "transparent" in w.statusBar().styleSheet()   # the notice shows it
    assert w.toast.text() == "Something went wrong"
    w.toast.hide()
    assert "transparent" not in w.statusBar().styleSheet()
    w.set_status("Added peak", warn=True, notice=False)  # a routine note: no notice
    assert not w.toast.isVisible() and w.statusBar().currentMessage() == "Added peak"


def test_toolbar_icons_are_drawn_in_the_colour_asked(qtbot):
    """The chart toolbars' icons in a quiet grey on both themes, their soft
    edges kept (the colour painted through the icon's opacity)."""
    from ecg.qt.widgets.ecg_plot import nav_icon
    for dark in (False, True):
        img = nav_icon("home", dark, "#636366").pixmap(24, 24).toImage()
        opaque = [img.pixelColor(x, y) for x in range(img.width()) for y in range(img.height())
                  if img.pixelColor(x, y).alpha() == 255]
        assert opaque and all(c.name() == "#636366" for c in opaque)
        assert any(0 < img.pixelColor(x, y).alpha() < 255
                   for x in range(img.width()) for y in range(img.height()))


def test_section_headings_read_in_small_capitals(qtbot):
    from PySide6 import QtGui
    from ecg.qt.widgets.shell import card
    frame = card("Tachogram and Poincaré")
    qtbot.addWidget(frame)
    head = [lbl for lbl in frame.findChildren(QtWidgets.QLabel)
            if lbl.property("role") == "heading"][0]
    assert head.text() == "Tachogram and Poincaré"          # the text kept as written
    assert head.font().capitalization() == QtGui.QFont.Capitalization.AllUppercase


def test_mean_beat_shows_the_search_windows_and_fits_the_beat(qtbot):
    """Each landmark's search window is a thin bar in its colour above the
    beat; the view spans the beat drawn and the landmarks, not the whole
    extraction window; the mean beat in the text colour, not red."""
    import pyqtgraph as pg
    from ecg.qt import theme
    from ecg.qt.widgets.beat_chart import BeatChart
    chart = BeatChart()
    qtbot.addWidget(chart)
    chart.resize(600, 400)
    t = np.linspace(-150.0, 150.0, 601)
    mean = np.exp(-(t / 4.0) ** 2)
    mean[(t < -50) | (t > 50)] = np.nan                    # the beat drawn: -50 .. 50 ms
    marks = {"P_peak": (-30.0, 8.0), "S_trough": (6.0, 4.0), "T_peak": (35.0, 10.0)}
    cols = {"P_peak": "#00aa00", "S_trough": "#0000aa", "T_peak": "#aa00aa"}
    chart.set_beat({"beat_time": t, "beat_template": mean, "beat_sd": 0.05 + 0 * t},
                   marks, {"P_peak": "P", "S_trough": "S", "T_peak": "T"}, cols)
    bars = {}
    for item in chart._items:
        if isinstance(item, pg.PlotDataItem) and item.opts["pen"] is not None:
            x, y = item.getData()
            if len(x) == 2 and y[0] == y[1] and item.opts["pen"].widthF() == 3:
                bars[item.opts["pen"].color().name()] = tuple(x)
    assert bars == {"#00aa00": (-38.0, -22.0), "#0000aa": (2.0, 10.0), "#aa00aa": (25.0, 45.0)}
    (x0, x1), _y = chart.getPlotItem().getViewBox().viewRange()
    assert -60.0 < x0 <= -50.0 and 50.0 <= x1 < 70.0        # not -150 .. 150
    lines = [i for i in chart._items if isinstance(i, pg.PlotDataItem)
             and i.opts["pen"] is not None and i.opts["pen"].widthF() == 1.8]
    assert lines and lines[0].opts["pen"].color().name().lower() == theme.current().TEXT.lower()


def test_the_grid_is_drawn_under_the_data(qtbot):
    """The grid lines (drawn by the time / x axis) sit under the plotted
    curves; they are vertical only (no grid from the left axis)."""
    from ecg.qt.widgets.rhythm_charts import RhythmCharts
    charts = RhythmCharts()
    for chart in (charts.tacho, charts.poincare, charts.psd, charts.hist):
        qtbot.addWidget(chart)
        plot = chart.getPlotItem()
        assert plot.getAxis("bottom").zValue() < plot.getViewBox().zValue()
        assert plot.getAxis("bottom").grid == 255
        assert plot.getAxis("left").grid is False


def test_a_header_section_keeps_the_colour_of_its_item(qtbot):
    """The app's stylesheet greys every header; ColorHeader draws a section
    whose item has a colour (a segment's name) in that colour."""
    from PySide6 import QtCore, QtGui, QtWidgets
    from ecg.qt.figure_host import ColorHeader
    app = QtWidgets.QApplication.instance()
    before = app.styleSheet()
    app.setStyleSheet("QHeaderView::section { color: #888888; background: white; }")
    try:
        t = QtWidgets.QTableWidget(1, 2)
        qtbot.addWidget(t)
        t.setHorizontalHeader(ColorHeader(QtCore.Qt.Orientation.Horizontal, t))
        t.setHorizontalHeaderLabels(["Metric", "████████"])
        t.horizontalHeaderItem(1).setForeground(QtGui.QColor("#0000ff"))
        t.resize(400, 120)
        t.show()
        qtbot.wait(20)
        img = t.horizontalHeader().grab().toImage()
        x0 = t.horizontalHeader().sectionViewportPosition(1)
        w = t.horizontalHeader().sectionSize(1)
        colors = {img.pixelColor(int(x * img.width() / t.horizontalHeader().width()),
                                 img.height() // 2).name()
                  for x in range(x0, x0 + w)}
        assert "#0000ff" in colors
    finally:
        app.setStyleSheet(before)
