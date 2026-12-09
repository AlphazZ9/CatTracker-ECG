# -*- coding: utf-8 -*-
"""
ecg.qt.dialogs.suggest_dialog
-----------------------------
Annotations > Suggest from channels (the Tk AnnotationSuggestDialog): the
file's marker / keyboard channels and the stimulus pulses of its other
channels, read in a background job (ecg.services.
annotation_suggest_service.collect); the user ticks the ones to add and
can rename them. Keyboard keys and whole channels can be unticked to
ignore them, here and in Compare segments' Stim marker list (remembered
between sessions: ecg.io.marker_prefs).
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Callable, Optional

from PySide6 import QtCore, QtWidgets

from ecg.io import marker_prefs
from ecg.qt import theme
from ecg.services import annotation_suggest_service as svc

if TYPE_CHECKING:
    from ecg.qt.main_window import MainWindow


class SuggestDialog(QtWidgets.QDialog):
    """The suggestions, each with a tick and an editable label; Add selected
    calls *on_add(list of annotations)*."""

    def __init__(self, parent: QtWidgets.QWidget, window: "MainWindow",
                 on_add: "Callable[[list[dict]], None]") -> None:
        super().__init__(parent)
        self.setWindowTitle("Suggest annotations from channels")
        self.resize(720, 460)
        self._on_add = on_add
        self.suggestions: "list[dict]" = []
        lay = QtWidgets.QVBoxLayout(self)
        self.lbl = QtWidgets.QLabel("Reading the marker, keyboard and stimulus channels…")
        self.lbl.setWordWrap(True)
        self.lbl.setProperty("muted", True)
        lay.addWidget(self.lbl)
        # Channels, then keyboard keys: untick one to ignore it.
        self._ignored: "set[str]" = marker_prefs.load_ignored_keys()
        self._ignored_ch: "set[str]" = marker_prefs.load_ignored_channels()
        self._found: "list[dict]" = []
        self._read: "list[str]" = []
        self._keys: "dict[str, int]" = {}
        self.chan_checks: "dict[str, QtWidgets.QCheckBox]" = {}
        self.key_checks: "dict[str, QtWidgets.QCheckBox]" = {}
        self._chan_row = QtWidgets.QWidget()
        self._chan_row.setLayout(QtWidgets.QHBoxLayout())
        self._chan_row.layout().setContentsMargins(0, 0, 0, 0)
        self._keys_row = QtWidgets.QWidget()
        self._keys_row.setLayout(QtWidgets.QHBoxLayout())
        self._keys_row.layout().setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self._chan_row)
        lay.addWidget(self._keys_row)
        self._chan_row.hide()
        self._keys_row.hide()
        self.table = QtWidgets.QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Start (s)", "End (s)", "Label"])
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setStretchLastSection(True)
        lay.addWidget(self.table, 1)
        bar = QtWidgets.QHBoxLayout()
        for text, on in (("Tick all", True), ("Untick all", False)):
            b = QtWidgets.QPushButton(text)
            b.clicked.connect(lambda _c=False, v=on: self.tick(v))
            bar.addWidget(b)
        hint = QtWidgets.QLabel("A lone marker lasts 1 s; a train spans its markers or pulses.")
        hint.setProperty("muted", True)
        bar.addWidget(hint, 1)
        close = QtWidgets.QPushButton("Close")
        close.clicked.connect(self.reject)
        bar.addWidget(close)
        self.btn_add = QtWidgets.QPushButton("Add selected")
        self.btn_add.setProperty("primary", True)
        self.btn_add.setEnabled(False)
        self.btn_add.clicked.connect(self.add)
        bar.addWidget(self.btn_add)
        lay.addLayout(bar)

        sig = window.recording.signal
        t = sig.time
        t_max = float(t[-1]) if t is not None and len(t) else None
        args = (sig.filepath, sig.channel, sig.crop, t_max,
                list(window.recording.analysis.annotations))
        window.run_job("Suggest annotations", lambda progress_cb=None: svc.collect(*args),
                       on_done=self.show_result, on_end=self._ended)
        self._got = False

    def _ended(self) -> None:
        if not self._got and self.lbl.text().startswith("Reading"):
            self.show_result("Could not read the channels (see the status bar).")

    def show_result(self, result: "tuple | str") -> None:
        self._got = True
        self.table.setRowCount(0)
        self.suggestions = []
        if isinstance(result, str):
            self.lbl.setText(result)
            self.lbl.setStyleSheet(f"color: {theme.readable(theme.current().ORANGE)};")
            return
        found, read = result[0], result[1]
        keys = result[2] if len(result) > 2 else {}
        self._found, self._read, self._keys = list(found), list(read), dict(keys)
        self._show_channels()
        self._show_keys()
        self._show_rows()

    @staticmethod
    def _fill_row(row: QtWidgets.QWidget, title: str, items: "list[tuple[str, str, bool]]",
                  hint: str, on_toggle: "Callable[[str, bool], None]"
                  ) -> "dict[str, QtWidgets.QCheckBox]":
        lay = row.layout()
        while lay.count():
            w = lay.takeAt(0).widget()
            if w is not None:
                w.deleteLater()
        checks: "dict[str, QtWidgets.QCheckBox]" = {}
        row.setVisible(bool(items))
        if not items:
            return checks
        head = QtWidgets.QLabel(title)
        head.setProperty("muted", True)
        lay.addWidget(head)
        for name, text, on in items:
            cb = QtWidgets.QCheckBox(text)
            cb.setChecked(on)
            cb.toggled.connect(lambda v, n=name: on_toggle(n, v))
            lay.addWidget(cb)
            checks[name] = cb
        note = QtWidgets.QLabel(hint)
        note.setProperty("muted", True)
        lay.addWidget(note, 1)
        return checks

    def _show_channels(self) -> None:
        counts: "dict[str, int]" = {}
        for s in self._found:
            counts[s.get("source", "")] = counts.get(s.get("source", ""), 0) + 1
        chans = [c for c in self._read if c] + [c for c in counts if c and c not in self._read]
        self.chan_checks = self._fill_row(
            self._chan_row, "Channels:",
            [(c, f"{c} ({counts.get(c, 0)})", c not in self._ignored_ch) for c in chans],
            "untick a channel of no use for events (also in Compare segments; remembered)",
            lambda c, v: QtCore.QTimer.singleShot(0, lambda: self.set_channel(c, v)))

    def _show_keys(self) -> None:
        self.key_checks = self._fill_row(
            self._keys_row, "Keyboard keys:",
            [(k, f"'{k}' \u00d7{n}", k not in self._ignored) for k, n in self._keys.items()],
            "untick a key to ignore it (also in Compare segments' Stim marker list; "
            "remembered)",
            lambda k, v: QtCore.QTimer.singleShot(0, lambda: self.set_key(k, v)))

    def set_channel(self, channel: str, keep: bool) -> None:
        if keep:
            self._ignored_ch.discard(channel)
        else:
            self._ignored_ch.add(channel)
        marker_prefs.save_ignored_channels(self._ignored_ch)
        self._show_channels()
        self._show_rows()

    def set_key(self, key: str, keep: bool) -> None:
        if keep:
            self._ignored.discard(key)
        else:
            self._ignored.add(key)
        marker_prefs.save_ignored_keys(self._ignored)
        self._show_keys()
        self._show_rows()

    def _visible(self) -> "list[dict]":
        return [s for s in self._found
                if s.get("source", "") not in self._ignored_ch
                and not marker_prefs.is_ignored(s.get("source", ""), s.get("code", ""),
                                                self._ignored)]

    def _show_rows(self) -> None:
        self.table.setRowCount(0)
        found, read = self._visible(), self._read
        hidden = len(self._found) - len(found)
        self.suggestions = []
        if not found:
            self.btn_add.setEnabled(False)
            self.lbl.setText(f"Every suggestion is of an ignored key or channel ({hidden}): "
                             "tick it above to see them." if hidden else
                             "No marker, keyboard or stimulus-pulse event that is not "
                             "annotated already." if read else
                             "This file has no marker or keyboard channel and no channel of "
                             "stimulus pulses (Spike2 .smr or its MATLAB export).")
            return
        self.lbl.setProperty("muted", False)
        self.lbl.setText(f"{len(found)} suggestion{'s' if len(found) != 1 else ''} from "
                         f"{', '.join(read)}: untick the ones to leave out, edit a label "
                         "if needed."
                         + (f" ({hidden} of ignored keys or channels hidden)" if hidden else ""))
        self.table.setRowCount(len(found))
        flags = QtCore.Qt.ItemFlag
        for i, s in enumerate(found):
            for c, text in enumerate((f"{s['t_start']:.3f}", f"{s['t_end']:.3f}")):
                item = QtWidgets.QTableWidgetItem(text)
                item.setFlags(flags.ItemIsEnabled | flags.ItemIsSelectable
                              | (flags.ItemIsUserCheckable if c == 0 else flags.NoItemFlags))
                if c == 0:
                    item.setCheckState(QtCore.Qt.CheckState.Checked)
                self.table.setItem(i, c, item)
            self.table.setItem(i, 2, QtWidgets.QTableWidgetItem(s["label"]))
        self.table.resizeColumnsToContents()
        self.suggestions = list(found)
        self.btn_add.setEnabled(True)

    def tick(self, on: bool) -> None:
        state = QtCore.Qt.CheckState.Checked if on else QtCore.Qt.CheckState.Unchecked
        for i in range(self.table.rowCount()):
            self.table.item(i, 0).setCheckState(state)

    def picked(self) -> "list[tuple[dict, str]]":
        return [(s, self.table.item(i, 2).text()) for i, s in enumerate(self.suggestions)
                if self.table.item(i, 0).checkState() == QtCore.Qt.CheckState.Checked]

    def add(self) -> None:
        out = svc.to_annotations(self.picked())
        if out:
            self._on_add(out)
        self.accept()


def open_suggestions(manager: QtWidgets.QWidget, window: "MainWindow",
                     on_add: "Callable[[list[dict]], None]") -> "Optional[SuggestDialog]":
    if not window.recording.signal.filepath:
        QtWidgets.QMessageBox.information(manager, "Suggest annotations",
                                          "Open a recording first.")
        return None
    dlg = SuggestDialog(manager, window, on_add)
    dlg.show()
    return dlg
