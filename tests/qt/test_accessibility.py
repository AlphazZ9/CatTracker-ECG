"""The audit's first corrections: status texts that read (WCAG 1.4.3), a
visible keyboard focus (2.4.7), states told apart by their shape and not
only their colour (1.4.1), one name for the flagged beats."""
import pytest
from PySide6 import QtCore, QtGui, QtWidgets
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
