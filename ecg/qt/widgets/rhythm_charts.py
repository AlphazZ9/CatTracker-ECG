# -*- coding: utf-8 -*-
"""
ecg.qt.widgets.rhythm_charts
----------------------------
The Rhythm & HRV charts on screen, drawn with PyQtGraph: heart rate (or RR)
over time, Poincaré with its SD1 / SD2 ellipse and the multiscale entropy,
the power spectrum with its bands, the distribution of the valid RR
intervals.

Display only, from the results the analysis already holds (no number is
computed here that a table or an export shows): they follow the window
size at once, and a theme change recolours them without a redraw. The
Matplotlib figures of the same results stay what the exports (PDF, ZIP)
contain.

Scales leave out the rare extreme values (the 0.5th to 99.5th percentile of
what is drawn), so one missed beat does not flatten the rest; the points
beyond are drawn at the edge as small triangles.
"""
from __future__ import annotations

import logging
from typing import Callable, Optional

import numpy as np
import pyqtgraph as pg
from PySide6 import QtCore, QtGui, QtWidgets

from ecg.qt import theme

log = logging.getLogger("ecg")

ROBUST_PCT = (0.5, 99.5)


def robust_range(values: np.ndarray, pad_frac: float = 0.08,
                 min_span: float = 0.0) -> "Optional[tuple[float, float]]":
    """The 0.5th-99.5th percentile of the finite *values*, padded, at least
    *min_span* wide; None when there is nothing to scale."""
    v = np.asarray(values, dtype=float)
    v = v[np.isfinite(v)]
    if not len(v):
        return None
    lo, hi = (float(x) for x in np.percentile(v, ROBUST_PCT))
    span = max(hi - lo, min_span)
    mid = (lo + hi) / 2
    lo, hi = mid - span / 2, mid + span / 2
    pad = pad_frac * span or 1.0
    return lo - pad, hi + pad


def few_ticks(axis: "pg.AxisItem", lo: float, hi: float, n: int = 3) -> None:
    """At most about *n* labelled ticks on *axis* for the range lo..hi (a
    "nice" step: 1, 2 or 5 × 10^k): pyqtgraph's own spacing crowds the
    labels of a chart only a few tens of pixels high."""
    span = float(hi - lo)
    if not np.isfinite(span) or span <= 0:
        axis.setTickSpacing()                     # back to automatic
        return
    raw = span / max(n, 1)
    mag = 10 ** np.floor(np.log10(raw))
    step = next(m * mag for m in (1, 2, 5, 10) if m * mag >= raw)
    axis.setTickSpacing(step, step)


def _alpha(color: str, a: int) -> QtGui.QColor:
    c = QtGui.QColor(color)
    c.setAlpha(a)
    return c


WHEEL_STEP = 0.8            # one wheel notch: a view 0.8 times as long (or 1.25), as the ECG
MIN_SPAN_FRACTION = 1e-3    # the time zoom stops at this share of the whole chart


class _ZoomBox(pg.ViewBox):
    """The view of a zoomable chart: Ctrl + wheel zooms (on the plot the time
    axis only when *time_only*, on an axis that axis), a drag pans.

    With *tk_wheel* (the tachograms) the wheel zooms the time as on the ECG
    trace: 0.8 / 1.25 times per notch around the pointer, within the chart
    drawn. *mode* is the tool of the chart's bar (ChartNav): "" (a drag
    moves the time), "pan" (both axes; a right drag stretches) or "zoom" (a
    box: left zooms in, right zooms out; a flat box the time only, a narrow
    one the height only); *nav* is told of the views the tools make."""

    def __init__(self) -> None:
        super().__init__()
        self.time_only = False
        self.tk_wheel = False
        self.mode = ""
        self.nav = None

    def wheelEvent(self, ev, axis=None):  # noqa: N802 (Qt name)
        if self.tk_wheel and axis is None:
            ev.accept()
            delta = ev.delta()
            if not delta or ev.orientation() == QtCore.Qt.Orientation.Horizontal:
                return
            (x0, x1), _y = self.viewRange()
            cur = max(x1 - x0, 1e-12)
            lo, hi = self.nav.full_x() if self.nav is not None else (x0, x1)
            full = max(hi - lo, 1e-12)
            new = min(full, max(full * MIN_SPAN_FRACTION, cur * WHEEL_STEP ** (delta / 120.0)))
            x = float(self.mapToView(ev.pos()).x())
            frac = min(1.0, max(0.0, (x - x0) / cur))
            start = max(lo, min(x - frac * new, hi - new))
            self.setXRange(start, start + new, padding=0)
            return
        if axis is None and self.time_only:
            axis = 0
        super().wheelEvent(ev, axis)

    def mouseDragEvent(self, ev, axis=None):  # noqa: N802 (Qt name)
        left = ev.button() == QtCore.Qt.MouseButton.LeftButton
        right = ev.button() == QtCore.Qt.MouseButton.RightButton
        if self.mode == "zoom" and axis is None and (left or right):
            self._box_zoom(ev, out=right)
            return
        if self.mode == "pan":
            if ev.isStart() and self.nav is not None:
                self.nav.mark()
            super().mouseDragEvent(ev, axis)
            if ev.isFinish() and self.nav is not None:
                self.nav.push()
            return
        if axis is None and self.time_only:
            axis = 0
        super().mouseDragEvent(ev, axis)

    def _box_zoom(self, ev, out: bool) -> None:
        """Matplotlib's zoom to a box (as the ECG trace's Zoom tool)."""
        from ecg.qt.widgets.ecg_plot import ZOOM_MIN_PX, _zoom_out
        ev.accept()
        p0, p1 = ev.buttonDownPos(), ev.pos()
        if not ev.isFinish():
            self.updateScaleBox(p0, p1)
            return
        self.rbScaleBox.hide()
        dx, dy = abs(p1.x() - p0.x()), abs(p1.y() - p0.y())
        if dx < ZOOM_MIN_PX and dy < ZOOM_MIN_PX:
            return
        a, b = self.mapToView(p0), self.mapToView(p1)
        bx0, bx1 = sorted((float(a.x()), float(b.x())))
        by0, by1 = sorted((float(a.y()), float(b.y())))
        (vx0, vx1), (vy0, vy1) = self.viewRange()
        if dx < ZOOM_MIN_PX:
            bx0, bx1 = vx0, vx1
        if dy < ZOOM_MIN_PX:
            by0, by1 = vy0, vy1
        if out:
            bx0, bx1 = _zoom_out(vx0, vx1, bx0, bx1) if dx >= ZOOM_MIN_PX else (vx0, vx1)
            by0, by1 = _zoom_out(vy0, vy1, by0, by1) if dy >= ZOOM_MIN_PX else (vy0, vy1)
        if self.nav is not None:
            self.nav.mark()
        self.setRange(xRange=(bx0, bx1), yRange=(by0, by1), padding=0)
        if self.nav is not None:
            self.nav.push()


# The tachograms' overview (refreshed as the view moves): a trend that stays
# readable at any zoom, the beat-to-beat spread as a pale band when the beats
# are denser than RAW_MAX_BPP per pixel (else the line of every beat), the
# time in minutes past MINUTES_FROM_S, and the marks of flagged / excluded
# beats as short ticks along the bottom past MARKS_MAX in view.
TREND_MIN_BEATS = 9         # the trend: a running median over at least this many beats
TREND_PX = 6                # ... and over the beats of this many pixels
RAW_MAX_BPP = 1.5           # beats per pixel up to which every beat is drawn
BAND_PERCENTILES = (5.0, 95.0)
MINUTES_FROM_S = 600.0
MARKS_MAX = 30
VIEW_DELAY_MS = 50


class TimeAxis(pg.AxisItem):
    """A time axis in seconds, in minutes once the view spans more than
    MINUTES_FROM_S (an hour read "3.6 ks" before), on round steps (1, 2, 5,
    10, 15, 20, 30, 60 min)."""

    _STEPS_S = (60, 120, 300, 600, 900, 1200, 1800, 3600, 7200, 14400)

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.enableAutoSIPrefix(False)
        self.minutes: "Optional[bool]" = None

    def _span(self) -> float:
        lo, hi = self.range
        return float(hi - lo)

    def tickSpacing(self, minVal, maxVal, size):  # noqa: N802 (pyqtgraph name)
        span = maxVal - minVal
        if span <= MINUTES_FROM_S:
            return super().tickSpacing(minVal, maxVal, size)
        target = span / max(2.0, size / 90.0)
        major = next((st for st in self._STEPS_S if st >= target), self._STEPS_S[-1])
        return [(float(major), 0.0)]

    def tickStrings(self, values, scale, spacing):  # noqa: N802 (pyqtgraph name)
        minutes = self._span() > MINUTES_FROM_S
        if minutes != self.minutes:
            self.minutes = minutes
            # The label after this paint (setting it now would lay the plot
            # out again in the middle of drawing it).
            QtCore.QTimer.singleShot(0, lambda m=minutes: self.setLabel(
                "Time", units="min" if m else "s"))
        if minutes:
            return [f"{v / 60.0:g}" for v in values]
        return super().tickStrings(values, scale, spacing)


class _Chart(pg.PlotWidget):
    """A plot with the app's look: no menu, no buttons, quiet axes. Fixed
    unless enable_zoom() (then Ctrl + wheel zooms, a drag pans, go_home()
    brings back the view the data was drawn with)."""

    def __init__(self, parent: "Optional[QtWidgets.QWidget]" = None,
                 axisItems: "Optional[dict]" = None) -> None:
        self._box = _ZoomBox()
        super().__init__(parent, viewBox=self._box, axisItems=axisItems)
        self._zoom = False
        self._plain_wheel = False         # the wheel zooms without Ctrl (ChartNav)
        self._home: "Optional[list]" = None
        self._title: "Optional[tuple[str, str]]" = None
        self.grid = True                  # the light grid of chart_style
        self.setMenuEnabled(False)
        self.hideButtons()
        self.getPlotItem().getViewBox().setMouseEnabled(x=False, y=False)
        # At most ~one point per pixel column (peak keeps the extremes): an
        # hour of mouse ECG is ~36 000 beats per tachogram line.
        self.getPlotItem().setDownsampling(auto=True, mode="peak")
        self._placeholder = pg.TextItem("", anchor=(0.5, 0.5))
        self.addItem(self._placeholder, ignoreBounds=True)
        # Room above the plot: the top tick label was cut in half.
        self.getPlotItem().setContentsMargins(2, 8, 6, 2)

    # ── zoom ────────────────────────────────────────────────
    def enable_zoom(self, time_only: bool = False) -> None:
        """Ctrl + wheel zooms (on the plot: time only if *time_only*; on an
        axis: that axis), a drag pans. Plain wheel still scrolls the page."""
        self._zoom = True
        self._box.time_only = time_only
        self._box.setMouseEnabled(x=True, y=True)
        self.setToolTip("Ctrl + wheel: zoom (over the left axis: vertical) · drag: move · "
                        "Reset zoom: the whole chart")

    def wheelEvent(self, ev: QtGui.QWheelEvent) -> None:  # noqa: N802 (Qt name)
        ctrl = bool(ev.modifiers() & QtCore.Qt.KeyboardModifier.ControlModifier)
        if self._zoom and (ctrl or self._plain_wheel):
            super().wheelEvent(ev)
            ev.accept()
        else:
            ev.ignore()                     # the page scrolls

    def set_home(self) -> None:
        """The view just drawn is the one Reset zoom comes back to."""
        self._home = self._box.viewRange()

    def go_home(self) -> None:
        if self._home is not None:
            (x0, x1), (y0, y1) = self._home
            self._box.setRange(xRange=(x0, x1), yRange=(y0, y1), padding=0)

    def sizeHint(self) -> QtCore.QSize:
        # A modest wish: pyqtgraph asks for 600 px, which made every page of
        # charts taller than the window. The layouts then give a chart the
        # height there is (RhythmTab._fit_charts).
        return QtCore.QSize(360, max(self.minimumHeight(), 100))

    def say(self, text: str) -> None:
        """A message in the middle of an empty chart."""
        self._placeholder.setText(text)
        self._placeholder.setVisible(bool(text))
        if text:
            vb = self.getPlotItem().getViewBox()
            (x0, x1), (y0, y1) = vb.viewRange()
            self._placeholder.setPos((x0 + x1) / 2, (y0 + y1) / 2)

    def style(self, p: "theme.Palette") -> None:
        from ecg.qt.widgets.chart_style import set_title, style_plot
        self.setBackground(p.PANEL)
        style_plot(self.getPlotItem(), p, grid=self.grid)
        if self._title:
            set_title(self.getPlotItem(), *self._title, p=p)
        self._placeholder.setColor(p.MUTED)

    def set_title(self, title: str, detail: str = "") -> None:
        """A bold title on the left, then the chart's key figures."""
        from ecg.qt.widgets.chart_style import set_title
        self._title = (title, detail) if title else None
        set_title(self.getPlotItem(), title, detail)


LANE_TITLES = {"RR": "RR intervals", "HR": "Instantaneous HR"}


class RhythmCharts(QtCore.QObject):
    """The four charts of Rhythm & HRV and how to fill them from results.

    *on_time_clicked(t)*: a click on the heart-rate chart (the beat at *t*
    seconds is shown in Signal)."""

    def __init__(self, on_time_clicked: "Optional[Callable[[float], None]]" = None,
                 parent: "Optional[QtCore.QObject]" = None,
                 on_next_flagged: "Optional[Callable[[], None]]" = None) -> None:
        super().__init__(parent)
        self._on_time = on_time_clicked
        self._on_next = on_next_flagged          # right click on a tachogram (Tk)
        self.unit = "HR"                     # the tachogram shows "HR" or "RR"
        self._results: "Optional[dict]" = None
        self._spikes: "Optional[np.ndarray]" = None
        self._annotations: list = []

        # RR intervals (tacho_rr) above the instantaneous heart rate (tacho),
        # one time axis, as the Tk tachogram.
        self.tacho = _Chart(axisItems={"bottom": TimeAxis(orientation="bottom")})
        self.tacho.setMinimumHeight(140)
        self.tacho.setLabel("bottom", "Time", units="s")
        self.tacho.setLabel("left", "HR (bpm)")
        self.t_line = pg.PlotDataItem(connect="finite")        # every beat, thin
        # Not smoothed (antialias): on the 2 px trend it doubled the time of
        # a zoom step of a 2 h recording (23 -> 46 ms).
        self.t_trend = pg.PlotDataItem(connect="finite")       # its running median (the trend)
        self.t_excl = pg.ScatterPlotItem(size=7, symbol="x")
        self.t_flag = pg.ScatterPlotItem(size=9, symbol="o")
        self.t_over = pg.ScatterPlotItem(size=8, symbol="t1")     # beyond the top
        self.t_under = pg.ScatterPlotItem(size=8, symbol="t")     # beyond the bottom
        self.tacho_rr = _Chart()
        self.tacho_rr.setMinimumHeight(120)
        self.tacho_rr.setLabel("left", "RR (ms)")
        self.tacho_rr.setXLink(self.tacho)
        self.tacho_rr.getAxis("bottom").setStyle(showValues=False)
        self.r_line = pg.PlotDataItem(connect="finite")
        self.r_trend = pg.PlotDataItem(connect="finite")
        self.r_excl = pg.ScatterPlotItem(size=7, symbol="x")
        self.r_flag = pg.ScatterPlotItem(size=9, symbol="o")
        self.r_over = pg.ScatterPlotItem(size=8, symbol="t1")
        self.r_under = pg.ScatterPlotItem(size=8, symbol="t")
        # One lane per chart: (chart, line, trend, excluded, flagged, over,
        # under, the unit drawn, the annotated-period items).
        self._lanes = {
            "HR": (self.tacho, self.t_line, self.t_trend, self.t_excl, self.t_flag,
                   self.t_over, self.t_under, []),
            "RR": (self.tacho_rr, self.r_line, self.r_trend, self.r_excl, self.r_flag,
                   self.r_over, self.r_under, []),
        }
        for chart, *items, _regions in self._lanes.values():
            for item in items:
                chart.addItem(item)
            chart.scene().sigMouseClicked.connect(
                lambda ev, c=chart: self._tacho_clicked(ev, c))
        # The beat-to-beat spread as a pale band (wide views), behind the
        # trend; and what each lane was drawn from, for the view's refresh.
        self._bands: "dict[str, tuple]" = {}
        for unit, (chart, *_items, _regions) in self._lanes.items():
            lo, hi = pg.PlotDataItem(), pg.PlotDataItem()
            fill = pg.FillBetweenItem(lo, hi)
            for item in (lo, hi, fill):
                chart.addItem(item)
            for item in (lo, hi):                  # the plot's downsampling: not on a band
                item.setDownsampling(ds=1, auto=False)
            fill.setZValue(-5)
            self._bands[unit] = (lo, hi, fill)
        self._lane_data: "dict[str, Optional[dict]]" = {"HR": None, "RR": None}
        # On the chart: gone with it (a refresh never runs on deleted charts).
        self._view_timer = QtCore.QTimer(self.tacho, singleShot=True, interval=VIEW_DELAY_MS)
        self._view_timer.timeout.connect(self._refresh_view)
        for chart in (self.tacho, self.tacho_rr):
            chart.getPlotItem().getViewBox().sigRangeChanged.connect(self._view_moved)
        self.t_trend.setZValue(3)
        self.r_trend.setZValue(3)

        # Poincaré, square, and the entropy under it.
        self.poincare = _Chart()
        self.poincare.setAspectLocked(True)
        self.poincare.setMinimumHeight(95)
        self.poincare.setLabel("bottom", "RRₙ (ms)")
        self.poincare.setLabel("left", "RRₙ₊₁ (ms)")
        self.p_identity = pg.PlotDataItem(antialias=True)
        self.p_points = pg.ScatterPlotItem(size=4, symbol="o")
        self.p_ellipse = pg.PlotDataItem(antialias=True)
        # The pairs beyond the scale: a small triangle at the edge, pointing
        # where they are (as on the tachograms); placed again as the view moves.
        self.p_edge = pg.ScatterPlotItem(size=7)
        for item in (self.p_identity, self.p_points, self.p_ellipse, self.p_edge):
            self.poincare.addItem(item)
        # No downsampling of the ellipse and the identity line (set on them
        # once added: the plot gives its own setting to what it adds): made
        # for long time series, it dropped the SD1 / SD2 ellipse (a closed
        # curve, its first and last x equal) from the screen.
        for item in (self.p_identity, self.p_ellipse):
            item.setDownsampling(ds=1, auto=False)
        self.p_ellipse.setZValue(3)
        self.p_edge.setZValue(4)
        self._p_pairs: "Optional[tuple]" = None
        self.poincare_beyond = 0                 # pairs beyond the drawn scale
        self.poincare.getPlotItem().getViewBox().sigRangeChanged.connect(
            lambda *_a: self._place_poincare_edges())
        self.mse = _Chart()
        self.mse.setMinimumHeight(85)
        self.mse.setLabel("bottom", "Scale factor")
        self.mse.setLabel("left", "SampEn")
        self.m_line = pg.PlotDataItem(symbol="o", symbolSize=5, antialias=True)
        self.mse.addItem(self.m_line)

        # Power spectrum (log power), its bands shaded.
        self.psd = _Chart()
        self.psd.setLogMode(x=False, y=True)
        self.psd.setMinimumHeight(150)
        self.psd.setLabel("bottom", "Frequency", units="Hz")
        self.psd.setLabel("left", "PSD (ms²/Hz)")
        self.s_line = pg.PlotDataItem(antialias=True)
        self.psd.addItem(self.s_line)
        self._s_bands: list = []

        # RR distribution of the valid intervals.
        self.hist = _Chart()
        self.hist.setMinimumHeight(150)
        self.hist.setLabel("bottom", "RR (ms)")
        self.hist.setLabel("left", "Beats")
        self.h_bars = pg.BarGraphItem(x=[], height=[], width=1.0)
        self.hist.addItem(self.h_bars)
        # The triangular-index fit (HTI / TINN) over it, as Tk and the export.
        self.h_tri = pg.PlotDataItem(antialias=True)
        self.h_tri_label = pg.TextItem("", anchor=(1, 0))
        self.hist.addItem(self.h_tri)
        self.hist.addItem(self.h_tri_label, ignoreBounds=True)

        for chart in (self.tacho, self.tacho_rr):
            chart.enable_zoom(time_only=True)
        for chart in (self.poincare, self.mse, self.psd, self.hist):
            chart.enable_zoom()
        # The tachograms zoom as the ECG trace: the plain wheel, and the Tk
        # toolbar under them (Home, Back, Forward, Pan, Zoom, Save).
        from ecg.qt.widgets.chart_nav import ChartNav
        self.tacho_nav = ChartNav([(self.tacho_rr, "RR", "ms"), (self.tacho, "HR", "bpm")])

        self.apply_palette(theme.current())

    def reset_zoom(self) -> None:
        """Every chart back to the view it was drawn with."""
        for chart in (self.tacho, self.tacho_rr, self.poincare, self.mse, self.psd,
                      self.hist):
            chart.go_home()
        self.tacho_nav.reset()

    # ── data ────────────────────────────────────────────────
    def set_results(self, results: "Optional[dict]", spikes: "Optional[np.ndarray]" = None,
                    annotations: "Optional[list]" = None,
                    psd: "Optional[dict]" = None) -> None:
        """Draw *results* (an Analyze result dict; None: empty), the flagged
        beats *spikes* (s), the annotated periods, and *psd* (the spectrum
        the analysis integrated: PlotController.psd_for_display)."""
        self._results = results
        self._spikes = None if spikes is None else np.asarray(spikes, dtype=float)
        self._annotations = list(annotations or [])
        self._psd = psd
        self._draw_tacho()
        self._draw_poincare()
        self._draw_psd()
        self._draw_hist()
        for chart in (self.tacho, self.tacho_rr, self.poincare, self.mse, self.psd,
                      self.hist):
            chart.set_home()                  # what Reset zoom comes back to
        self.tacho_nav.reset()

    def set_unit(self, unit: str) -> None:
        """Kept for callers of the former HR / RR switch: both are drawn."""
        self.unit = "RR" if unit == "RR" else "HR"

    def _series(self):
        from ecg.core.analysis import rr_timeseries
        ts = rr_timeseries(self._results)
        if len(ts) == 0:
            return None
        return (ts["Time_s"].to_numpy(float), ts["RR_ms"].to_numpy(float),
                ts["HR_bpm"].to_numpy(float), ts["valid"].to_numpy(bool))

    def _draw_tacho(self) -> None:
        """Both lanes: RR above, HR below (the HR one is the "tacho" chart)."""
        s = self._series() if self._results is not None else None
        for unit in ("RR", "HR"):
            self._draw_lane(unit, s)
        self._refresh_view()

    def _draw_lane(self, unit: str, s) -> None:
        p = theme.current()
        chart, line_i, trend_i, excl_i, flag_i, over_i, under_i, regions = self._lanes[unit]
        for item in regions:
            chart.removeItem(item)
        regions.clear()
        if s is None:
            for item in (line_i, trend_i, excl_i, flag_i, over_i, under_i,
                         *self._bands[unit][:2]):
                item.setData([], [])
            self._lane_data[unit] = None
            chart.set_title(LANE_TITLES[unit])
            chart.say("Detect the peaks, then click Analyze: every beat appears here."
                      if unit == "HR" else "")
            return
        chart.say("")
        t, rr, hr, valid = s
        y = hr if unit == "HR" else rr
        chart.set_title(LANE_TITLES[unit], self._lane_detail(unit, y[valid]))
        rng = robust_range(y[valid], min_span=20.0 if unit == "HR" else 4.0)
        # The line breaks around excluded beats, and around the beats beyond
        # the scale (their triangles at the edge mark them): their long
        # strokes across the whole chart hid the rhythm.
        shown = valid if rng is None else valid & (y >= rng[0]) & (y <= rng[1])
        line = np.where(shown, y, np.nan)
        line_i.setData(t, line)
        if rng is not None:
            chart.setYRange(rng[0], rng[1], padding=0)
        if len(t):
            chart.setXRange(float(t[0]), float(t[-1]), padding=0.01)
        vt = t[valid]
        self._lane_data[unit] = dict(t=t, y=y, valid=valid, vt=vt, vy=y[valid])
        for a in self._annotations:
            # A pale band between two thin edges, its label at the top of the
            # upper lane (as the Tk tachogram's): it no longer fills the chart.
            color = a.get("color") or p.MUTED
            region = pg.LinearRegionItem(values=(float(a["t_start"]), float(a["t_end"])),
                                         movable=False, brush=pg.mkBrush(_alpha(color, 22)),
                                         pen=pg.mkPen(_alpha(color, 150), width=1))
            region.setZValue(-20)
            if unit == "RR" and a.get("label"):
                # Under the top edge, where the ▲ of the beats beyond the
                # scale are drawn (at 0.93 the two overlapped).
                pg.InfLineLabel(region.lines[0], str(a["label"]), position=0.80,
                                anchors=[(0, 0.5), (0, 0.5)], color=color)
            chart.addItem(region)
            regions.append(region)

    def _lane_detail(self, unit: str, values: np.ndarray) -> str:
        """The figures in a tachogram's title: mean and SD (RR), mean (HR),
        and the flagged beats (as the Tk "RR Intervals · mean ... ms")."""
        v = np.asarray(values, float)
        v = v[np.isfinite(v)]
        if not len(v):
            return ""
        if unit == "HR":
            # 60000 / mean NN, the app's single mean HR (the Heart rate card),
            # not the mean of the instantaneous rates (biased upwards).
            from ecg.core.analysis import mean_hr_bpm
            v = v[v > 0]
            return f"mean {mean_hr_bpm(60_000.0 / v):.0f} bpm" if len(v) else ""
        text = f"mean {np.mean(v):.1f} ms  ·  SD {np.std(v):.1f} ms"
        n = 0 if self._spikes is None else int(len(self._spikes))
        if n:
            text += f"  ·  {n} flagged"
        return text

    # ── the view's overview (points 1-4) ────────────────────
    def _view_moved(self, *_a) -> None:
        try:
            self._view_timer.start()
        except RuntimeError:                       # the charts are being deleted
            pass

    def _refresh_view(self) -> None:
        """What the tachograms show for the view they are at: the trend, the
        beats (their line, or their spread as a band), the marks."""
        for unit in ("RR", "HR"):
            if self._lane_data.get(unit) is not None:
                try:
                    self._refresh_lane(unit)
                except (RuntimeError, AttributeError):   # its chart is being deleted
                    return

    def _refresh_lane(self, unit: str) -> None:
        d = self._lane_data[unit]
        chart, line_i, trend_i, excl_i, flag_i, over_i, under_i, _regions = self._lanes[unit]
        band_lo, band_hi, band = self._bands[unit]
        vb = chart.getPlotItem().getViewBox()
        (x0, x1), (y0, y1) = vb.viewRange()
        px = max(float(vb.width()), 50.0)
        t, y, valid, vt, vy = d["t"], d["y"], d["valid"], d["vt"], d["vy"]
        i0, i1 = np.searchsorted(t, x0), np.searchsorted(t, x1, side="right")
        j0, j1 = np.searchsorted(vt, x0), np.searchsorted(vt, x1, side="right")
        n_view = max(j1 - j0, 0)
        bpp = n_view / px                                    # valid beats per pixel

        # 1 · the trend: a running median over the beats of a few pixels
        # (TREND_PX of them; at least TREND_MIN_BEATS), at about one point
        # per pixel -- smooth enough to read at any zoom.
        w = max(TREND_MIN_BEATS, 2 * int(TREND_PX * bpp / 2) + 1)
        h = w // 2
        n = len(vy)
        if n >= w and n_view > 0:
            step = max(1, int(n_view / px))
            lo_c, hi_c = max(j0 - h, h), min(j1 + h, n - h)
            rows = np.arange(lo_c, hi_c, step)
            if len(rows):
                win = np.lib.stride_tricks.sliding_window_view(vy, w)
                trend_i.setData(vt[rows], np.median(win[rows - h], axis=1))
            else:
                trend_i.setData([], [])
        else:
            trend_i.setData([], [])

        # 2 · every beat when they are few per pixel, else their spread (5th
        # to 95th percentile of the beats of each pixel pair) as a band.
        dense = bool(bpp > RAW_MAX_BPP)
        line_i.setVisible(not dense)
        band.setVisible(dense)
        if dense:
            sel = vy[j0:j1]
            st = vt[j0:j1]
            keep = (sel >= y0) & (sel <= y1)
            sel, st = sel[keep], st[keep]
            bins = max(1, min(len(sel), int(px / 2)))
            k = max(1, len(sel) // bins)
            m = (len(sel) // k) * k
            if m >= k:
                blocks = sel[:m].reshape(-1, k)
                lo_p, hi_p = np.percentile(blocks, BAND_PERCENTILES, axis=1)
                xs = st[:m].reshape(-1, k).mean(axis=1)
                band_lo.setData(xs, lo_p)
                band_hi.setData(xs, hi_p)
            else:
                band_lo.setData([], [])
                band_hi.setData([], [])

        # 4 · the marks: rings at the beat while few are in view, else short
        # ticks along the bottom; the triangles of the beats beyond the view
        # smaller when many.
        span = max(y1 - y0, 1e-9)
        tv, yv_all, vv = t[i0:i1], y[i0:i1], valid[i0:i1]
        ex_t, ex_y = tv[~vv], yv_all[~vv]
        fl_t = (np.asarray(self._spikes, float) if self._spikes is not None
                else np.empty(0))
        fl_t = fl_t[(fl_t >= x0) & (fl_t <= x1)]
        many = bool(len(fl_t) + len(ex_t) > MARKS_MAX)
        if many:
            # Short ticks above the bottom triangles, the flagged ones above
            # the excluded ones: none hides another.
            excl_i.setData(ex_t, np.full(len(ex_t), y0 + 0.07 * span), symbol="|", size=6)
            flag_i.setData(fl_t, np.full(len(fl_t), y0 + 0.12 * span), symbol="|", size=6)
        else:
            excl_i.setData(ex_t, np.clip(ex_y, y0, y1), symbol="x", size=7)
            if len(fl_t):
                idx = np.clip(np.searchsorted(t, fl_t), 0, len(t) - 1)
                flag_i.setData(fl_t, np.clip(y[idx], y0, y1), symbol="o", size=9)
            else:
                flag_i.setData([], [])
        over, under = yv_all > y1, yv_all < y0
        size = 5 if over.sum() + under.sum() > MARKS_MAX else 8
        over_i.setData(tv[over], np.full(int(over.sum()), y1 - 0.02 * span), size=size)
        under_i.setData(tv[under], np.full(int(under.sum()), y0 + 0.02 * span), size=size)

    def _draw_poincare(self) -> None:
        r = self._results
        if r is None or r.get("rr_ms") is None:
            for item in (self.p_points, self.p_ellipse, self.p_identity, self.m_line,
                         self.p_edge):
                item.setData([], [])
            self._p_pairs = None
            self.poincare_beyond = 0
            self.poincare.set_title("Poincaré diagram")
            self.mse.set_title("Multiscale entropy")
            self.poincare.say("Click Analyze to see the Poincaré plot.")
            return
        from ecg.core.analysis import successive_valid_pairs
        s = self._series()
        rr = np.asarray(r["rr_ms"], dtype=float)
        valid = s[3] if s is not None and len(s[3]) == len(rr) else np.isfinite(rr)
        a, b = successive_valid_pairs(rr, valid)
        if len(a) < 1:
            self.poincare.say("Too few valid RR pairs.")
            self._p_pairs = None
            self.p_edge.setData([], [])
            return
        self.poincare.say("")
        self.p_points.setData(a, b)
        rng = robust_range(np.concatenate([a, b]), pad_frac=0.12, min_span=10.0)
        lo, hi = rng if rng is not None else (float(min(a.min(), b.min())),
                                              float(max(a.max(), b.max())))
        self.p_identity.setData([lo, hi], [lo, hi])
        self._p_pairs = (np.asarray(a, float), np.asarray(b, float))
        self.poincare.setXRange(lo, hi, padding=0)
        self.poincare.setYRange(lo, hi, padding=0)
        self.poincare_beyond = int(((a < lo) | (a > hi) | (b < lo) | (b > hi)).sum())
        self._place_poincare_edges()
        nl = r.get("hrv_nonlin")
        sd1 = sd2 = float("nan")
        try:
            sd1 = float(nl["HRV_SD1"].values[0])
            sd2 = float(nl["HRV_SD2"].values[0])
        except Exception as e:
            log.debug("SD1 / SD2 not in the non-linear table: %s", e)
        self.poincare.set_title(
            "Poincaré diagram", f"SD1 {sd1:.1f}  ·  SD2 {sd2:.1f} ms"
            if np.isfinite(sd1) and np.isfinite(sd2) else "")
        if np.isfinite(sd1) and np.isfinite(sd2):
            c = float(np.mean(rr[valid]))
            th = np.linspace(0, 2 * np.pi, 120)
            # SD2 along the identity line, SD1 across it.
            u, v = sd2 * np.cos(th), sd1 * np.sin(th)
            self.p_ellipse.setData(c + (u - v) / np.sqrt(2), c + (u + v) / np.sqrt(2))
        else:
            self.p_ellipse.setData([], [])
        attrs = getattr(nl, "attrs", {}) if nl is not None else {}
        scales, values = attrs.get("mse_scales") or [], attrs.get("mse_values") or []
        point = attrs.get("mse_point_estimate")
        try:
            point = float(point) if point is not None else None
        except (TypeError, ValueError):
            point = None
        self.mse.set_title("Multiscale entropy",
                           f"Σ {point:.2f}" if point is not None and np.isfinite(point)
                           and scales and values else "")
        if scales and values:
            vals = np.asarray(values, float)
            self.m_line.setData(np.asarray(scales, float), vals)
            if np.isfinite(vals).any():
                few_ticks(self.mse.getAxis("left"), 0.0, float(np.nanmax(vals)), 2)
            self.mse.say("")
        else:
            self.m_line.setData([], [])
            self.mse.say("No multiscale entropy (see the status above)")

    def _place_poincare_edges(self) -> None:
        """The pairs outside the view, each as a triangle on the edge it lies
        beyond (the farther side when beyond two), pointing to it."""
        pairs = getattr(self, "_p_pairs", None)
        if pairs is None:
            self.p_edge.setData([], [])
            return
        a, b = pairs
        (x0, x1), (y0, y1) = self.poincare.getPlotItem().getViewBox().viewRange()
        out = (a < x0) | (a > x1) | (b < y0) | (b > y1)
        if not out.any():
            self.p_edge.setData([], [])
            return
        ao, bo = a[out], b[out]
        w, h = max(x1 - x0, 1e-9), max(y1 - y0, 1e-9)
        over_x = np.maximum(x0 - ao, ao - x1) / w
        over_y = np.maximum(y0 - bo, bo - y1) / h
        mx, my = 0.02 * w, 0.02 * h
        xs = np.clip(ao, x0 + mx, x1 - mx)
        ys = np.clip(bo, y0 + my, y1 - my)
        symbols = np.where(over_x >= over_y, np.where(ao > x1, "t2", "t3"),
                           np.where(bo > y1, "t1", "t"))
        self.p_edge.setData(xs, ys, symbol=list(symbols))

    def _draw_psd(self) -> None:
        p = theme.current()
        for item in self._s_bands:
            self.psd.removeItem(item)
        self._s_bands = []
        disp = getattr(self, "_psd", None)
        self.psd.set_title("Power spectrum", self._lfhf_text())
        if not disp:
            self.s_line.setData([], [])
            self.psd.say("Click Analyze to see the power spectrum.")
            return
        if disp.get("withheld"):
            self.s_line.setData([], [])
            self.psd.say(str(disp["withheld"]))
            return
        self.psd.say("")
        f = np.asarray(disp["freqs"], float)
        pw = np.asarray(disp["psd"], float)
        keep = (f > 0) & np.isfinite(pw) & (pw > 0)
        f, pw = f[keep], pw[keep]
        if not len(f):
            self.s_line.setData([], [])
            return
        self.s_line.setData(f, pw)
        colors = (p.LIGHT, p.plot_rr, p.plot_entropy)
        names = ("VLF", "LF", "HF")
        for (band, name, color) in zip(disp["bands"], names, colors):
            lo, hi = float(band[0]), float(band[1])
            region = pg.LinearRegionItem(values=(lo, hi), movable=False,
                                         brush=pg.mkBrush(_alpha(color, 24)),
                                         pen=pg.mkPen(None))
            region.setZValue(-20)
            self.psd.addItem(region)
            label = pg.TextItem(name, color=color if name != "VLF" else p.MUTED,
                                anchor=(0, 0))
            label.setPos(lo, float(np.log10(pw.max())))
            self.psd.addItem(label, ignoreBounds=True)
            self._s_bands += [region, label]
        top = float(disp["bands"][-1][1])
        self.psd.setXRange(0.0, top, padding=0.01)

    def _lfhf_text(self) -> str:
        try:
            v = float((self._results or {})["hrv_freq"]["HRV_LFHF"].values[0])
        except Exception:
            return ""
        return f"LF/HF {v:.2f}" if np.isfinite(v) else ""

    def _draw_hist(self) -> None:
        s = self._series() if self._results is not None else None
        if s is None or not s[3].any():
            self.h_bars.setOpts(x=[], height=[], width=1.0)
            self.h_tri.setData([], [])
            self.h_tri_label.setText("")
            self.hist.set_title("RR distribution")
            self.hist.say("Click Analyze to see the RR distribution.")
            return
        self.hist.say("")
        rr = s[1][s[3]]
        self.hist.set_title("RR distribution", f"{len(rr):,} valid intervals")
        rng = robust_range(rr, pad_frac=0.05, min_span=4.0)
        lo, hi = rng if rng is not None else (float(rr.min()), float(rr.max()))
        # Bins a whole number of the sampling step (RR comes in steps of
        # 1 / fs): finer bins leave every other one empty.
        u = np.unique(np.round(rr, 6))
        step = float(np.min(np.diff(u))) if len(u) > 1 else 0.5
        width = step * max(1, int(np.ceil((hi - lo) / 30.0 / step)))
        edges = np.arange(lo, hi + width, width)
        counts, edges = np.histogram(np.clip(rr, lo, hi), bins=edges)
        centres = (edges[:-1] + edges[1:]) / 2
        self.h_bars.setOpts(x=centres, height=counts, width=width * 0.86)
        self.hist.setXRange(lo, hi, padding=0)
        self.hist.setYRange(0, max(1, int(counts.max())) * 1.08, padding=0)
        self._draw_triangle(rr, float(counts.max()), lo, hi)

    def _draw_triangle(self, rr: np.ndarray, y_top: float, lo: float, hi: float) -> None:
        """PlotController.plot_rr's HTI / TINN overlay: a triangle on the
        mode of NeuroKit2's 1/128 s bins, as wide as TINN, as tall as the
        bars; the two values in the corner. Nothing without HTI."""
        self.h_tri.setData([], [])
        self.h_tri_label.setText("")
        r = self._results or {}
        rt = r.get("hrv_time")
        hti = tinn = None
        try:
            hti = float(rt["HRV_HTI"].values[0])
            tinn = float(rt["HRV_TINN"].values[0])
        except Exception:
            pass
        if not (hti and np.isfinite(hti) and hti > 0 and len(rr) > 3):
            return
        binsize = 1000.0 / 128.0
        edges = np.arange(0, np.nanmax(rr) + binsize, binsize)
        c, edges = np.histogram(rr, bins=edges)
        if not len(c) or c.max() <= 0:
            return
        x_mode = float(edges[int(np.argmax(c))]) + binsize / 2       # the bin's centre
        half = tinn / 2.0 if (tinn and np.isfinite(tinn) and tinn > 0) else binsize
        p = theme.current()
        self.h_tri.setData([x_mode - half, x_mode, x_mode + half], [0, y_top, 0])
        self.h_tri.setPen(pg.mkPen(p.TEXT, width=1, style=QtCore.Qt.PenStyle.DashLine))
        text = f"HTI {hti:.2f}" + (f"  ·  TINN {tinn:.1f} ms"
                                    if tinn and np.isfinite(tinn) else "")
        self.h_tri_label.setText(text)
        self.h_tri_label.setColor(p.TEXT)
        self.h_tri_label.setPos(hi, y_top * 1.07)

    # ── interaction, look ───────────────────────────────────
    def _tacho_clicked(self, ev, chart: "Optional[_Chart]" = None) -> None:
        chart = chart or self.tacho
        if self._results is None:
            return
        if ev.button() == QtCore.Qt.MouseButton.RightButton:
            if self._on_next is not None:       # Tk: right click, the next flagged beat
                self._on_next()
            return
        if self._on_time is None:
            return
        vb = chart.getPlotItem().getViewBox()
        if not vb.sceneBoundingRect().contains(ev.scenePos()):
            return
        self._on_time(float(vb.mapSceneToView(ev.scenePos()).x()))

    def apply_palette(self, p: "theme.Palette") -> None:
        for chart in (self.tacho, self.tacho_rr, self.poincare, self.mse, self.psd, self.hist):
            chart.style(p)
        self.tacho_nav.apply_palette(p)
        # The beat-to-beat band: the lane's colour, pale, no outline.
        for unit, col in (("RR", p.plot_rr), ("HR", p.ACCENT)):
            lo, hi, fill = self._bands[unit]
            fill.setBrush(pg.mkBrush(_alpha(col, 45)))
            for curve in (lo, hi):
                curve.setPen(pg.mkPen(None))
        # Every beat (drawn when zoomed in, the band standing in for it
        # otherwise): light, under the trend, yet readable on its own.
        self.r_line.setPen(pg.mkPen(_alpha(p.plot_rr, 100), width=1))
        # 1 px pens and no grid on the tachograms: a wider pen is drawn segment
        # by segment and a translucent grid on every frame -- with ~72 000
        # beats (2 h) each step of a zoom took ~110 ms.
        # The trend has at most ~2 points per pixel: a wider pen costs nothing.
        self.r_trend.setPen(pg.mkPen(p.plot_rr, width=2))
        # Excluded beats: a cross; flagged beats: a ring -- told apart by
        # their shape, not only their colour.
        self.r_excl.setPen(pg.mkPen(None))
        self.r_excl.setBrush(pg.mkBrush(p.MUTED))
        # The flagged beats: the same orange ring on both lanes.
        self.r_flag.setPen(pg.mkPen(p.ORANGE, width=1.6))
        self.r_flag.setBrush(pg.mkBrush(None))
        for item in (self.r_over, self.r_under):
            item.setPen(pg.mkPen(None))
            item.setBrush(pg.mkBrush(p.MUTED))
        self.t_line.setPen(pg.mkPen(_alpha(p.ACCENT, 110), width=1))
        self.t_trend.setPen(pg.mkPen(p.ACCENT, width=2))
        self.t_excl.setPen(pg.mkPen(None))
        self.t_excl.setBrush(pg.mkBrush(p.MUTED))
        self.t_flag.setPen(pg.mkPen(p.ORANGE, width=1.6))
        self.t_flag.setBrush(pg.mkBrush(None))
        for item in (self.t_over, self.t_under):
            item.setPen(pg.mkPen(None))
            item.setBrush(pg.mkBrush(p.MUTED))
        self.p_edge.setPen(pg.mkPen(None))
        self.p_edge.setBrush(pg.mkBrush(p.MUTED))
        self.p_points.setPen(pg.mkPen(None))
        self.p_points.setBrush(pg.mkBrush(_alpha(p.plot_rr, 90)))
        self.p_identity.setPen(pg.mkPen(p.BORDER2, width=1, style=QtCore.Qt.PenStyle.DashLine))
        # Neutral: red is the heart rate's colour and the alarm's.
        self.p_ellipse.setPen(pg.mkPen(p.TEXT, width=1.4))
        self.m_line.setPen(pg.mkPen(p.plot_entropy, width=1.4))
        self.m_line.setSymbolBrush(pg.mkBrush(p.plot_entropy))
        self.m_line.setSymbolPen(pg.mkPen(None))
        self.s_line.setPen(pg.mkPen(p.TEXT, width=1.4))
        self.h_bars.setOpts(brush=pg.mkBrush(_alpha(p.plot_rr, 190)), pen=pg.mkPen(None))
        if self._results is not None:
            self._draw_tacho()
            self._draw_psd()


__all__ = ["RhythmCharts", "robust_range"]
