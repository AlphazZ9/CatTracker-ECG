"""A visible keyboard focus (WCAG 2.4.7), as a browser's :focus-visible.

Qt's style sheets draw no focus mark on the app's flat buttons and tabs, so
a keyboard user cannot see where Tab went. The widget that takes the focus
from the keyboard (Tab / Shift+Tab) gets the dynamic property
``kbfocus=true``, which the theme's style sheet draws as an accent ring; a
mouse click takes it away, so clicking draws no ring.

The filter sits on the window's QWindow, which sees only the window's input
events (not every paint), so it costs nothing measurable."""

from __future__ import annotations

from typing import Optional

from PySide6 import QtCore, QtWidgets

PROP = "kbfocus"
_KEYS = (QtCore.Qt.Key.Key_Tab, QtCore.Qt.Key.Key_Backtab)


def _restyle(w: QtWidgets.QWidget) -> None:
    st = w.style()
    st.unpolish(w)
    st.polish(w)
    w.update()


class FocusRing(QtCore.QObject):
    """Marks the keyboard-focused widget of *window* (see the module)."""

    def __init__(self, window: QtWidgets.QWidget) -> None:
        super().__init__(window)
        self._keyboard = False
        self._marked: Optional[QtWidgets.QWidget] = None
        window.winId()                       # the QWindow exists from here
        handle = window.windowHandle()
        if handle is not None:
            handle.installEventFilter(self)
        QtWidgets.QApplication.instance().focusChanged.connect(self._focus_changed)

    def eventFilter(self, obj, event) -> bool:  # noqa: N802 (Qt API)
        t = event.type()
        if t == QtCore.QEvent.Type.KeyPress and event.key() in _KEYS:
            self._keyboard = True
        elif t == QtCore.QEvent.Type.MouseButtonPress:
            self._keyboard = False
            self._mark(None)
        return False

    def _focus_changed(self, _old, new) -> None:
        self._mark(new if self._keyboard and isinstance(new, QtWidgets.QWidget) else None)

    def _mark(self, w: Optional[QtWidgets.QWidget]) -> None:
        if w is self._marked:
            return
        old, self._marked = self._marked, w
        try:
            if old is not None and old.property(PROP):
                old.setProperty(PROP, False)
                _restyle(old)
        except RuntimeError:                 # the widget was deleted
            pass
        if w is not None:
            w.setProperty(PROP, True)
            _restyle(w)

    @property
    def marked(self) -> Optional[QtWidgets.QWidget]:
        return self._marked
