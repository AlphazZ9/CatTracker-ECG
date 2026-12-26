"""The experiment of a recording, asked when it is opened (ecg.io.experiments;
Tom ECG Analysis 6.5.0's ecg/ui/experiment_dialog.py): one of the
experiments of this computer, a new one (a name and a date), or none (an
isolated recording). Each experiment of the list can be renamed (its saved
recordings follow) or taken out of the list."""
from __future__ import annotations

from typing import Any, Callable, Optional

from PySide6 import QtWidgets

from ecg.io import experiments as ex

NONE = "\x00none"        # the choice "No experiment"


class ExperimentDialog(QtWidgets.QDialog):
    """Use: *on_choose(experiment or None)*; Cancel / closing keeps what was
    there. Rename calls *on_rename(old, new)*, Delete *on_delete(name)*."""

    def __init__(self, parent: Any, filename: str, current: str,
                 on_choose: "Callable[[Optional[ex.Experiment]], None]",
                 on_rename: "Optional[Callable[[str, str], None]]" = None,
                 on_delete: "Optional[Callable[[str], None]]" = None,
                 busy: "Optional[Callable[[], bool]]" = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Experiment of this recording")
        self._on_choose, self._on_rename, self._on_delete = on_choose, on_rename, on_delete
        self._busy = busy or (lambda: False)
        self._exps: "dict[str, ex.Experiment]" = {}
        lay = QtWidgets.QVBoxLayout(self)
        title = QtWidgets.QLabel(filename)
        title.setStyleSheet("font-weight: 600;")
        lay.addWidget(title)
        intro = QtWidgets.QLabel(
            "Which experiment is this recording part of? The app keeps the list and offers "
            "it again at each file; the Group tab then builds the comparison from the mice "
            "of an experiment (From an experiment…).")
        intro.setWordWrap(True)
        intro.setProperty("muted", True)
        lay.addWidget(intro)
        self._group = QtWidgets.QButtonGroup(self)
        self._box = QtWidgets.QWidget()
        self._box_lay = QtWidgets.QVBoxLayout(self._box)
        self._box_lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self._box)

        new = QtWidgets.QGroupBox("New experiment")
        row = QtWidgets.QHBoxLayout(new)
        row.addWidget(QtWidgets.QLabel("Name"))
        self.ent_name = QtWidgets.QLineEdit()
        self.ent_name.setPlaceholderText("e.g. Opto BNST")
        self.ent_name.returnPressed.connect(self._create)
        row.addWidget(self.ent_name, 1)
        row.addWidget(QtWidgets.QLabel("Date"))
        self.ent_date = QtWidgets.QLineEdit(ex.today())
        self.ent_date.setMaximumWidth(110)
        row.addWidget(self.ent_date)
        self.btn_create = QtWidgets.QPushButton("Create")
        self.btn_create.clicked.connect(self._create)
        row.addWidget(self.btn_create)
        lay.addWidget(new)

        bar = QtWidgets.QDialogButtonBox()
        self.btn_use = bar.addButton("Use", QtWidgets.QDialogButtonBox.ButtonRole.AcceptRole)
        self.btn_use.setDefault(True)
        bar.addButton(QtWidgets.QDialogButtonBox.StandardButton.Cancel)
        bar.accepted.connect(self._ok)
        bar.rejected.connect(self.reject)
        lay.addWidget(bar)
        self.fill_list(current)

    # ── the list ──
    def fill_list(self, select: str = "") -> None:
        while self._box_lay.count():
            item = self._box_lay.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()
        for b in list(self._group.buttons()):
            self._group.removeButton(b)
        exps = ex.known()
        self._exps = {e.name: e for e in exps}
        pick = None
        for e in exps:
            if select and select != NONE and ex._same(e.name, select):
                pick = e.name
                break
        if pick is None and exps and not select:
            pick = exps[0].name                       # the last used
        self.radios: "dict[str, QtWidgets.QRadioButton]" = {}
        self.rows: "dict[str, QtWidgets.QWidget]" = {}
        for e in exps:
            w = QtWidgets.QWidget()
            self.rows[e.name] = w
            self._show_row(w, e)
            self._box_lay.addWidget(w)
        self.rb_none = QtWidgets.QRadioButton("No experiment (isolated recording)")
        self.rb_none.setProperty("exp", NONE)
        self._group.addButton(self.rb_none)
        self._box_lay.addWidget(self.rb_none)
        (self.radios.get(pick) if pick else self.rb_none).setChecked(True)

    def _clear(self, w: QtWidgets.QWidget) -> QtWidgets.QHBoxLayout:
        lay = w.layout()
        if lay is None:
            lay = QtWidgets.QHBoxLayout(w)
            lay.setContentsMargins(0, 0, 0, 0)
        while lay.count():
            item = lay.takeAt(0)
            if item.widget() is not None:
                if item.widget() in self._group.buttons():
                    self._group.removeButton(item.widget())
                item.widget().deleteLater()
        return lay

    def _show_row(self, w: QtWidgets.QWidget, e: "ex.Experiment") -> None:
        lay = self._clear(w)
        rb = QtWidgets.QRadioButton(e.label)
        rb.setProperty("exp", e.name)
        self._group.addButton(rb)
        self.radios[e.name] = rb
        lay.addWidget(rb, 1)
        ren = QtWidgets.QPushButton("Rename")
        ren.clicked.connect(lambda: self.edit(e))
        lay.addWidget(ren)
        dele = QtWidgets.QPushButton("Delete")
        dele.clicked.connect(lambda: self.delete(e))
        lay.addWidget(dele)

    def edit(self, e: "ex.Experiment") -> None:
        """The row as a name and a date to change, OK / Cancel."""
        w = self.rows[e.name]
        was = self.chosen_name()
        lay = self._clear(w)
        ent_n = QtWidgets.QLineEdit(e.name)
        ent_d = QtWidgets.QLineEdit(e.date)
        ent_d.setMaximumWidth(110)
        lay.addWidget(ent_n, 1)
        lay.addWidget(ent_d)

        def ok() -> None:
            self.rename(e, ent_n.text(), ent_d.text(), was)
        btn_ok = QtWidgets.QPushButton("OK")
        btn_ok.clicked.connect(ok)
        btn_cancel = QtWidgets.QPushButton("Cancel")
        btn_cancel.clicked.connect(lambda: self.fill_list(was or NONE))
        lay.addWidget(btn_ok)
        lay.addWidget(btn_cancel)
        ent_n.returnPressed.connect(ok)
        ent_d.returnPressed.connect(ok)
        ent_n.setFocus()
        self.editing = (ent_n, ent_d, ok)              # tests

    def rename(self, e: "ex.Experiment", name: str, day: str,
               picked: "Optional[str]" = None) -> None:
        if self._busy():
            # A Save Session under way would write the old name back.
            QtWidgets.QMessageBox.information(
                self, "Experiment", "Wait for the current operation (a session being "
                "saved...) to end, then rename.")
            return
        picked = self.chosen_name() if picked is None else picked
        try:
            new = ex.rename(e.name, name, day)
        except (OSError, ValueError) as exc:
            QtWidgets.QMessageBox.critical(self, "Experiment", str(exc))
            return
        if self._on_rename is not None and new.name != e.name:
            self._on_rename(e.name, new.name)
        self.fill_list(new.name if picked == e.name else (picked or NONE))

    def delete(self, e: "ex.Experiment") -> None:
        n = ex.recordings_of(e.name)
        held = (f"\n\nIts {n} saved recording{'s' if n != 1 else ''} keep their session and "
                f"the name “{e.name}”: create the experiment again with that name to find "
                "them." if n else "")
        B = QtWidgets.QMessageBox.StandardButton
        if QtWidgets.QMessageBox.question(self, "Delete the experiment",
                                          f"Take “{e.label}” out of the list?{held}",
                                          B.Yes | B.No, B.No) != B.Yes:
            return
        picked = self.chosen_name()
        ex.delete(e.name)
        if self._on_delete is not None:
            self._on_delete(e.name)
        self.fill_list(NONE if picked == e.name else (picked or NONE))

    def _create(self) -> None:
        name = self.ent_name.text().strip()
        if not name:
            QtWidgets.QMessageBox.warning(self, "Experiment", "Type the experiment's name.")
            return
        try:
            exp = ex.create(name, self.ent_date.text().strip())
        except (OSError, ValueError) as exc:
            QtWidgets.QMessageBox.critical(self, "Experiment", str(exc))
            return
        self.ent_name.clear()
        self.fill_list(exp.name)

    def chosen_name(self) -> "Optional[str]":
        b = self._group.checkedButton()
        name = b.property("exp") if b is not None else None
        return None if name in (None, NONE) else str(name)

    def chosen(self) -> "Optional[ex.Experiment]":
        name = self.chosen_name()
        return self._exps.get(name) if name else None

    def _ok(self) -> None:
        exp = self.chosen()
        self.accept()
        self._on_choose(exp)
