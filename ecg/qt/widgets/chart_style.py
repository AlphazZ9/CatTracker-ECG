# -*- coding: utf-8 -*-
"""
ecg.qt.widgets.chart_style
--------------------------
The one look of the PyQtGraph charts, after the Matplotlib figures of the Tk
interface (ecg.app.plots.style_axes): a light grid on the major ticks only,
quiet grey axes, tick labels smaller than the text around them, and a bold
title on the left that carries the chart's key figures.

The grid is opaque (a light colour, not a translucent dark one), drawn
on the major ticks only (a few lines per chart, which cost nothing next to
the data) and under the data, never across a curve. Its lines are vertical
only, on the x ticks: the horizontal ones made the charts busy, and the y
tick labels carry the values.
"""
from __future__ import annotations

from html import escape
from typing import Optional

import pyqtgraph as pg
from PySide6 import QtGui, QtWidgets

from ecg.qt import theme

TICK_SCALE = 0.85         # tick labels: this share of the application's text
TITLE_SCALE = 0.95        # chart titles: bold, a little under the text
# Major ticks only (each one a grid line): pyqtgraph's own count of them,
# made for its minor labels too, left two or three labels on a chart.
TICK_DENSITY = 1.8


def tick_font() -> QtGui.QFont:
    f = QtGui.QFont(QtWidgets.QApplication.font())
    f.setPointSizeF(max(7.0, f.pointSizeF() * TICK_SCALE))
    return f


def style_plot(plot: "pg.PlotItem", p: "theme.Palette", grid: bool = True,
               axes: "tuple[str, ...]" = ("left", "bottom")) -> None:
    """Grid, axis lines, tick labels and axis titles of *plot* in palette *p*."""
    font = tick_font()
    label_css = {"color": p.MUTED, "font-size": f"{font.pointSizeF():.1f}pt"}
    for name in axes:
        ax = plot.getAxis(name)
        # Only an x axis (bottom / top) draws grid lines: they are vertical.
        lines = grid and name in ("bottom", "top")
        ax.setPen(pg.mkPen(p.BORDER2))
        ax.setTextPen(pg.mkPen(p.MUTED))
        # The grid lines are the major ticks drawn across the plot, in the
        # tick pen: a light colour at full opacity.
        ax.setTickPen(pg.mkPen(p.GRID if lines else p.BORDER2))
        ax.setGrid(255 if lines else False)
        # Under the plot's data: pyqtgraph puts the axes (and so the grid
        # lines they draw across the plot) above the view (its z is -100),
        # and the grid cut through every curve. The tick labels lie outside
        # the view: no change for them.
        ax.setZValue(plot.getViewBox().zValue() - 1 if lines else 0.5)
        if not getattr(ax, "_own_density", False):
            # A density a widget set itself (a lane a few tens of pixels
            # high) is kept, scaled as the others.
            ax._own_density = True
            ax.setTickDensity(TICK_DENSITY * getattr(ax, "_tickDensity", 1.0))
        ax.setStyle(tickFont=font, maxTickLevel=0, tickAlpha=255 if lines else None,
                    tickTextOffset=4)
        if ax.labelText or ax.labelUnits:
            ax.labelStyle = label_css
            ax._updateLabel()


def set_title(plot: "pg.PlotItem", title: str, detail: str = "",
              p: "Optional[theme.Palette]" = None) -> None:
    """A bold *title* on the left of *plot*, then *detail* (its key figures)
    in normal weight, as the Tk figures' titles ("RR Intervals · mean ...")."""
    p = p or theme.current()
    if not title:
        plot.setTitle(None)
        return
    size = QtWidgets.QApplication.font().pointSizeF() * TITLE_SCALE
    html = (f"<span style='font-weight:600; color:{p.TEXT}'>{escape(title)}</span>")
    if detail:
        html += (f"<span style='color:{p.MUTED}'>&nbsp;&nbsp;·&nbsp;&nbsp;"
                 f"{escape(detail)}</span>")
    plot.setTitle(html, justify="left", size=f"{size:.1f}pt")
    # pyqtgraph keeps 30 px for a title: one line of it is enough.
    f = QtGui.QFont(QtWidgets.QApplication.font())
    f.setPointSizeF(size)
    h = QtGui.QFontMetrics(f).height() + 6
    plot.titleLabel.setMaximumHeight(h)
    plot.layout.setRowFixedHeight(0, h)


__all__ = ["set_title", "style_plot", "tick_font"]
