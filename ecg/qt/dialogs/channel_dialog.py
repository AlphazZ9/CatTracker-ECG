"""The channel to analyse, chosen when a recording is opened (and with
Choose… on the Recording sheet). Every channel of the file is listed: the
analysable ones to pick from, the most ECG-like on top and marked so, the
others greyed out with the reason they cannot be analysed (empty input of a
few ADC steps, flat, under 5 s). Texts and pre-selection: ecg.app.channel_choice."""
from __future__ import annotations

from typing import Optional

from PySide6 import QtCore, QtWidgets

from ecg.app.channel_choice import describe, preselect

NAME_ROLE = QtCore.Qt.ItemDataRole.UserRole


class ChannelChoiceDialog(QtWidgets.QDialog):
    """Pick one channel of *file_name* among *choices* (list_channel_choices
    entries). chosen() after exec(): the name, or None when cancelled."""

    def __init__(self, parent: "Optional[QtWidgets.QWidget]", file_name: str,
                 choices: "list[dict]", current: str = "") -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Channel to analyse — {file_name}")
        self.setModal(True)
        self.setMinimumWidth(520)
        lay = QtWidgets.QVBoxLayout(self)
        head = QtWidgets.QLabel(f"Which channel of <b>{file_name}</b> holds the ECG?")
        head.setWordWrap(True)
        lay.addWidget(head)
        self.list = QtWidgets.QListWidget()
        self.list.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.SingleSelection)
        pick = preselect(choices, current)
        for c in choices:
            item = QtWidgets.QListWidgetItem(f"{c['name']}\n    {describe(c)}")
            item.setData(NAME_ROLE, c["name"])
            if not c.get("analysable"):
                item.setFlags(item.flags() & ~QtCore.Qt.ItemFlag.ItemIsEnabled
                              & ~QtCore.Qt.ItemFlag.ItemIsSelectable)
            self.list.addItem(item)
            if c["name"] == pick:
                self.list.setCurrentItem(item)
        self.list.itemDoubleClicked.connect(lambda _i: self.accept())
        lay.addWidget(self.list, 1)
        hint = QtWidgets.QLabel("Greyed out: channels that cannot be analysed, with the reason. "
                                "Another channel of the file can be loaded later with "
                                "Choose… on the Recording sheet.")
        hint.setProperty("muted", True)
        hint.setWordWrap(True)
        lay.addWidget(hint)
        B = QtWidgets.QDialogButtonBox.StandardButton
        buttons = QtWidgets.QDialogButtonBox(B.Ok | B.Cancel)
        buttons.button(B.Ok).setText("Open this channel")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)
        self._ok = buttons.button(B.Ok)
        self.list.currentItemChanged.connect(lambda *_a: self._update_ok())
        self._update_ok()

    def _update_ok(self) -> None:
        self._ok.setEnabled(self.chosen_name() is not None)

    def chosen_name(self) -> "Optional[str]":
        item = self.list.currentItem()
        if item is None or not item.flags() & QtCore.Qt.ItemFlag.ItemIsEnabled:
            return None
        return str(item.data(NAME_ROLE))

    def chosen(self) -> "Optional[str]":
        return self.chosen_name() if self.result() == QtWidgets.QDialog.DialogCode.Accepted \
            else None
