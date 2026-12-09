"""The audit's first corrections: status texts that read (WCAG 1.4.3), a
visible keyboard focus (2.4.7), states told apart by their shape and not
only their colour (1.4.1), one name for the flagged beats."""
import pytest
from PySide6 import QtCore, QtWidgets
from PySide6.QtTest import QTest

from ecg.qt import theme
from ecg.qt.widgets.focus_ring import PROP, FocusRing
from ecg.qt.widgets.shell import state_pixmap


@pytest.mark.parametrize("p", [theme.LIGHT, theme.DARK], ids=["light", "dark"])
def test_status_colours_read_as_text_on_the_background(p):
    for name in ("GREEN", "ORANGE", "RED", "BLUE", "ACCENT", "MUTED"):
        c = theme.readable(getattr(p, name), p)
        assert theme.contrast(c, p.BG) >= 4.5, name
    # white on the filled accent (hero, primary buttons): AA in both themes
    assert theme.contrast("#FFFFFF", p.ACCENT_FILL) >= 4.5
    assert theme.contrast("#FFFFFF", p.ACCENT_FILL_HOVER) >= 4.5
    # a colour that already reads is kept as it is
    assert theme.readable(p.TEXT, p) == p.TEXT


def test_state_marks_differ_by_shape_not_only_colour(qtbot):
    """Each state drawn in one colour still gives a different mark."""
    p = theme.LIGHT
    masks = []
    for state in ("up to date", "out of date", "computing", "not computed"):
        img = state_pixmap(state, p, 10).toImage()
        masks.append(tuple(img.pixelColor(x, y).alpha() > 128
                           for y in range(img.height()) for x in range(img.width())))
    assert len(set(masks)) == 4


def test_keyboard_focus_draws_a_ring_and_a_click_does_not(qtbot):
    w = QtWidgets.QWidget()
    lay = QtWidgets.QVBoxLayout(w)
    a, b = QtWidgets.QPushButton("A"), QtWidgets.QPushButton("B")
    for btn in (a, b):
        btn.setFocusPolicy(QtCore.Qt.FocusPolicy.StrongFocus)
        lay.addWidget(btn)
    qtbot.addWidget(w)
    ring = FocusRing(w)
    w.show()
    w.activateWindow()
    qtbot.waitExposed(w)
    a.setFocus()
    QTest.keyClick(w.windowHandle(), QtCore.Qt.Key.Key_Tab)
    qtbot.waitUntil(lambda: b.hasFocus())
    assert b.property(PROP) is True and ring.marked is b
    QTest.mouseClick(w.windowHandle(), QtCore.Qt.MouseButton.LeftButton,
                     QtCore.Qt.KeyboardModifier.NoModifier,
                     a.mapTo(w, a.rect().center()))
    assert not b.property(PROP) and ring.marked is None


def test_the_theme_styles_the_keyboard_focus():
    css = theme.style_sheet(theme.LIGHT)
    assert 'QPushButton[kbfocus="true"]' in css and 'QTabBar[kbfocus="true"]' in css


def test_long_status_messages_are_shortened_whole_in_the_tooltip():
    from ecg.qt.main_window import status_short
    long = ("AV-delay check on (PR is a rolling median of 32 beats: only a run of "
            "long PR intervals counts as a block, not one beat)")
    assert status_short(long) == "AV-delay check on…"
    assert status_short("Peaks detected.") == "Peaks detected."
    assert len(status_short("word " * 40)) <= 91


def test_ticked_boxes_are_neutral_and_readable(qtbot):
    for p in (theme.LIGHT, theme.DARK):
        assert p.CONTROL != p.ACCENT
        assert theme.contrast(p.CONTROL, p.BG) >= 3.0          # a UI component
        assert theme.contrast("#FFFFFF", p.CONTROL) >= 3.0     # its white tick
    assert "QCheckBox::indicator:checked { background: " + theme.LIGHT.CONTROL \
        in theme.style_sheet(theme.LIGHT)


def test_header_menus_settings_legend_and_group_mark(qtbot):
    from ecg.qt.main_window import MainWindow, shortcuts_html
    w = MainWindow()
    qtbot.addWidget(w)
    w.resize(1440, 900)
    w.show()
    qtbot.waitExposed(w)
    assert w.btn_more.text() == "More" and w.btn_export.text() == "Export"
    assert w.btn_recent.text() == "Recent"
    assert w.btn_settings_top.isVisible() and w.btn_settings_top.accessibleName() == "Settings"
    w._fit_tab_legend()
    bar = w.tabs.tabBar()
    label = w._legend.findChildren(QtWidgets.QLabel)[1]
    if w._legend.isVisible():                          # on the tabs' line
        y_tab = bar.mapTo(w, bar.tabRect(1).center()).y()
        y_leg = label.mapTo(w, label.rect().center()).y()
        assert abs(y_tab - y_leg) <= 2
    names = [w.tabs.tabText(i) for i in range(w.tabs.count())]
    w.refresh_tab_states()
    assert not w.tabs.tabIcon(names.index("Group")).isNull()
    assert "[ / ]" in shortcuts_html() and "Insert" in shortcuts_html()
    assert w.busy_band.isHidden()
