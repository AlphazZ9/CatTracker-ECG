# -*- coding: utf-8 -*-
"""
ecg.qt.widgets.chart_nav
------------------------
The Tk toolbar of the ECG trace (Matplotlib's: Home, Back, Forward, Pan,
Zoom, Save, and the pointer's coordinates) for charts of rhythm_charts
(the RR and HR tachograms), which zoom as the trace: the plain wheel zooms
the time around the pointer.

Home brings every chart back to the view it was drawn with; Back / Forward
go through the views the tools made (a box zoom, a pan); Save writes the
charts, one under the other, to a PNG image.

The bar keeps its room but is drawn only while the pointer is over the
charts or the bar, or a tool (Pan, Zoom) is on: the page stays quiet.
"""
from __future__ import annotations

from typing import Optional

from PySide6 import QtCore, QtGui, QtWidgets

from ecg.qt import theme


class ChartNav(QtWidgets.QToolBar):
    """The toolbar of *charts*: [(chart, value name, unit)], their time axes
    linked (the tachograms)."""

    def __init__(self, charts: "list[tuple]", parent: "Optional[QtWidgets.QWidget]" = None) -> None:
        super().__init__(parent)
        self._charts = [c for c, _n, _u in charts]
        self._names = {id(c): (n, u) for c, n, u in charts}
        self._hist: "list[list]" = []
        self._i = 0
        self._mode = ""
        self.setIconSize(QtCore.QSize(16, 16))
        self.setMovable(False)
        self.setFloatable(False)
        self.setToolButtonStyle(QtCore.Qt.ToolButtonStyle.ToolButtonIconOnly)
        self.act_home = self.addAction("Home", self.go_home)
        self.act_home.setToolTip("Home: back to the whole charts")
        self.act_back = self.addAction("Back", self.go_back)
        self.act_back.setToolTip("Back to the previous view")
        self.act_forward = self.addAction("Forward", self.go_forward)
        self.act_forward.setToolTip("Forward to the next view")
        self.addSeparator()
        self.act_pan = self.addAction("Pan")
        self.act_pan.setCheckable(True)
        self.act_pan.setToolTip("Pan: drag to move the view (both axes), right drag to "
                                "stretch it")
        self.act_pan.toggled.connect(lambda on: self._toggled("pan", on))
        self.act_zoom = self.addAction("Zoom")
        self.act_zoom.setCheckable(True)
        self.act_zoom.setToolTip("Zoom to rectangle: drag a box to zoom in, with the right "
                                 "button to zoom out (a flat box: time only, a narrow one: "
                                 "height only)")
        self.act_zoom.toggled.connect(lambda on: self._toggled("zoom", on))
        self.addSeparator()
        self.act_save = self.addAction("Save", lambda: self.save_image())
        self.act_save.setToolTip("Save the charts as an image (PNG)")
        spacer = QtWidgets.QWidget()
        spacer.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding,
                             QtWidgets.QSizePolicy.Policy.Preferred)
        self.addWidget(spacer)
        # A fixed size: its new text on every move of the pointer does not
        # lay the page out again.
        self.lbl_coords = QtWidgets.QLabel("")
        self.lbl_coords.setProperty("muted", True)
        self.lbl_coords.setAlignment(QtCore.Qt.AlignmentFlag.AlignRight
                                     | QtCore.Qt.AlignmentFlag.AlignVCenter)
        fm = self.lbl_coords.fontMetrics()
        self.lbl_coords.setFixedSize(fm.horizontalAdvance("t = 00,000.0 s    HR = 000.0 bpm") + 16,
                                     fm.height() + 4)
        self._coords_action = self.addWidget(self.lbl_coords)
        for chart in self._charts:
            chart._box.nav = self
            chart._box.time_wheel = True
            chart._plain_wheel = True
            chart.setToolTip("Wheel: zoom the time · drag: move · the bar below: Home, "
                             "Back, Forward, Pan, Zoom, Save")
            chart.scene().sigMouseMoved.connect(lambda pos, c=chart: self._moved(c, pos))
        self.apply_palette(theme.current())
        self.reset()
        # Drawn only while wanted (its room kept: nothing moves on hover).
        self._fx = QtWidgets.QGraphicsOpacityEffect(self)
        self.setGraphicsEffect(self._fx)
        self._hide_timer = QtCore.QTimer(self, singleShot=True, interval=400)
        self._hide_timer.timeout.connect(self._update_shown)
        for w in (*self._charts, self):
            w.installEventFilter(self)
        self._update_shown()

    # ── shown on hover ──────────────────────────────────────
    def wanted(self) -> bool:
        """The pointer over the charts or the bar, or a tool on."""
        if self._mode:
            return True
        return any(w.underMouse() for w in (*self._charts, self))

    def _update_shown(self) -> None:
        self._fx.setOpacity(1.0 if self.wanted() else 0.0)

    def eventFilter(self, obj, ev):  # noqa: N802 (Qt name)
        kind = ev.type()
        if kind == QtCore.QEvent.Type.Enter:
            self._hide_timer.stop()
            self._fx.setOpacity(1.0)
        elif kind == QtCore.QEvent.Type.Leave:
            self._hide_timer.start()               # to the bar without a flicker
        return False

    # ── views ───────────────────────────────────────────────
    def _views(self) -> list:
        return [c._box.viewRange() for c in self._charts]

    def full_x(self) -> "tuple[float, float]":
        """The time span the charts were drawn with (the wheel stays in it)."""
        home = getattr(self._charts[0], "_home", None)
        if home is not None:
            return float(home[0][0]), float(home[0][1])
        (x0, x1), _y = self._charts[0]._box.viewRange()
        return float(x0), float(x1)

    def reset(self) -> None:
        """The charts were drawn (or brought home): no earlier views."""
        self._hist = [self._views()]
        self._i = 0
        self._sync()

    def mark(self) -> None:
        """Before a tool changes the view: the view it starts from (e.g. one
        the wheel made) is what Back comes back to."""
        if self._views() != self._hist[self._i]:
            self.push()

    def push(self) -> None:
        """Keep the view a tool just made, for Back / Forward."""
        del self._hist[self._i + 1:]
        self._hist.append(self._views())
        self._i = len(self._hist) - 1
        self._sync()

    def _apply(self, views: list) -> None:
        for chart, ((x0, x1), (y0, y1)) in zip(self._charts, views):
            chart._box.setRange(xRange=(x0, x1), yRange=(y0, y1), padding=0)
        self._sync()

    def go_home(self) -> None:
        for chart in self._charts:
            chart.go_home()
        self.reset()

    def go_back(self) -> None:
        if self._i > 0:
            self._i -= 1
            self._apply(self._hist[self._i])

    def go_forward(self) -> None:
        if self._i < len(self._hist) - 1:
            self._i += 1
            self._apply(self._hist[self._i])

    def _sync(self) -> None:
        self.act_back.setEnabled(self._i > 0)
        self.act_forward.setEnabled(self._i < len(self._hist) - 1)

    # ── tools ───────────────────────────────────────────────
    def _toggled(self, mode: str, on: bool) -> None:
        if on:
            self.set_mode(mode)
        elif self._mode == mode:
            self.set_mode("")

    def mode(self) -> str:
        return self._mode

    def set_mode(self, mode: str) -> None:
        """"pan", "zoom" or "" (none: a drag moves the time)."""
        mode = mode if mode in ("pan", "zoom") else ""
        self._mode = mode
        for act, m in ((self.act_pan, "pan"), (self.act_zoom, "zoom")):
            act.blockSignals(True)
            act.setChecked(mode == m)
            act.blockSignals(False)
        if hasattr(self, "_fx"):
            self._update_shown()
        shape = {"pan": QtCore.Qt.CursorShape.SizeAllCursor,
                 "zoom": QtCore.Qt.CursorShape.CrossCursor}.get(mode)
        for chart in self._charts:
            chart._box.mode = mode
            if shape is None:
                chart.unsetCursor()
            else:
                chart.setCursor(shape)

    def add_widget(self, widget: QtWidgets.QWidget) -> None:
        """A page's widget on the bar, before the coordinates (a legend)."""
        self.insertWidget(self._coords_action, widget)

    def _moved(self, chart, pos) -> None:
        vb = chart._box
        if not vb.sceneBoundingRect().contains(pos):
            self.lbl_coords.setText("")
            return
        pt = vb.mapSceneToView(pos)
        name, unit = self._names[id(chart)]
        self.lbl_coords.setText(f"t = {pt.x():,.1f} s    {name} = {pt.y():.1f} {unit}")

    def save_image(self, path: "Optional[str]" = None) -> "Optional[str]":
        """The charts, one under the other, as shown, to a PNG file (asked
        for when *path* is None); the path written."""
        if path is None:
            path, _f = QtWidgets.QFileDialog.getSaveFileName(
                self, "Save the charts", "tachograms.png", "PNG image (*.png)")
            if not path:
                return None
        shots = [c.grab() for c in self._charts]
        dpr = max(s.devicePixelRatio() for s in shots)
        width = max(s.width() / s.devicePixelRatio() for s in shots)       # logical pixels
        height = sum(s.height() / s.devicePixelRatio() for s in shots)
        out = QtGui.QPixmap(int(round(width * dpr)), int(round(height * dpr)))
        out.setDevicePixelRatio(dpr)
        out.fill(QtGui.QColor(theme.current().PANEL))
        painter = QtGui.QPainter(out)
        y = 0.0
        for shot in shots:
            painter.drawPixmap(QtCore.QPointF(0.0, y), shot)
            y += shot.height() / shot.devicePixelRatio()
        painter.end()
        out.save(path, "PNG")
        return path

    def apply_palette(self, p: "theme.Palette") -> None:
        from ecg.qt.widgets.ecg_plot import nav_icon
        for act, name in ((self.act_home, "home"), (self.act_back, "back"),
                          (self.act_forward, "forward"), (self.act_pan, "move"),
                          (self.act_zoom, "zoom_to_rect"), (self.act_save, "filesave")):
            act.setIcon(nav_icon(name, p.is_dark, p.MUTED))
        for chart in self._charts:
            box = chart._box.rbScaleBox
            box.setPen(QtGui.QPen(QtGui.QColor(p.TEXT), 1, QtCore.Qt.PenStyle.DashLine))
            c = QtGui.QColor(p.TEXT)
            c.setAlpha(18)
            box.setBrush(QtGui.QBrush(c))
