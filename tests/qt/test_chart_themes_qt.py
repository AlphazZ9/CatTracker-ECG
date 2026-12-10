"""Settings > Chart colours: the charts, the figures and the exported
figures in the chosen theme's colours, the interface's own unchanged, the
choice kept for the next runs."""
import json

from PySide6 import QtWidgets

from ecg.app import compare_helpers
from ecg.app import theme as fig_theme
from ecg.core import chart_themes as ct
from ecg.qt import theme
from ecg.qt.main_window import MainWindow


def test_classic_is_the_apps_own_palette(qtbot):
    app = QtWidgets.QApplication.instance()
    assert theme.apply(app, "Light", 1.0, "Classic") == theme.LIGHT
    assert theme.apply(app, "Dark", 1.0) == theme.DARK
    theme.apply(app, "Light", 1.0)


def test_choosing_a_theme_recolours_charts_and_figures_not_the_chrome(qtbot):
    theme.PREFS_PATH.parent.mkdir(parents=True, exist_ok=True)
    w = MainWindow()
    qtbot.addWidget(w)
    app = QtWidgets.QApplication.instance()
    theme.apply(app, "Light", 1.0)
    w.settings.cb_chart_theme.setCurrentText("Okabe-Ito")
    p = theme.current()
    slots = ct.resolved("Okabe-Ito", False, theme.LIGHT.CARD)
    assert (p.plot_rr, p.plot_rpeak, p.plot_filtered) == (slots["blue"], slots["red"],
                                                          slots["purple"])
    assert p.ACCENT == theme.LIGHT.ACCENT and p.BG == theme.LIGHT.BG      # the chrome
    assert "Okabe" in w.settings.lbl_chart_theme.text()
    # the figures: their globals and the modules that copied them
    fig = ct.figure_colors("Okabe-Ito", False, fig_theme.PLOT["bg"])
    assert fig_theme.BLUE == slots["blue"] and fig_theme.TEAL == fig["TEAL"]
    assert compare_helpers.segment_color(1) == fig["ORANGE_DARK"]
    assert json.loads(theme.PREFS_PATH.read_text())["chart_theme"] == "Okabe-Ito"
    assert theme.load_prefs()["chart_theme"] == "Okabe-Ito"
    # dark mode keeps the theme, lifted to read on the dark cards
    w.toggle_theme()
    p = theme.current()
    assert p.is_dark and p.plot_rr == ct.resolved("Okabe-Ito", True, theme.DARK.CARD)["blue"]
    assert ct.contrast(p.plot_rr, p.CARD) >= 3
    w.toggle_theme()
    w.settings.cb_chart_theme.setCurrentText("Classic")
    assert theme.current() == theme.LIGHT
    assert fig_theme.BLUE == fig_theme.ThemeConfig.PRESETS["Light"]["BLUE"]


def test_exported_figures_follow_the_theme_on_white(qtbot):
    w = MainWindow()
    qtbot.addWidget(w)
    app = QtWidgets.QApplication.instance()
    theme.apply(app, "Light", 1.0)
    w.settings.cb_chart_theme.setCurrentText("Tol Vibrant")
    w.toggle_theme()                                   # on screen: dark
    screen_blue = fig_theme.BLUE
    paper = ct.resolved("Tol Vibrant", False, "#FFFFFF")
    with fig_theme.publication_style() as plot:
        assert fig_theme.BLUE == paper["blue"] != screen_blue
        assert compare_helpers.BLUE == paper["blue"]
        assert plot["filtered"] == paper["purple"] and plot["bg"] == "#FFFFFF"
    assert fig_theme.BLUE == screen_blue and compare_helpers.BLUE == screen_blue
    w.toggle_theme()


def test_a_classic_export_keeps_the_light_colours(qtbot):
    light = fig_theme.ThemeConfig.PRESETS["Light"]
    with fig_theme.light_plot_theme():
        assert (fig_theme.BLUE, fig_theme.RED) == (light["BLUE"], light["RED"])
        assert fig_theme.ORANGE_DARK == fig_theme._EXTENDED_PALETTE_BASE["ORANGE_DARK"]
