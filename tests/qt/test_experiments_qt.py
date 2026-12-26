"""The recording's experiment in the Qt interface (ecg.app.experiment_controller,
ecg.qt.dialogs.experiment_dialog): asked once the file is loaded, shown in
the header (click to change), renamed or deleted from the dialog, and
brought back by a restored session without asking."""
from pathlib import Path

import pytest

from ecg.io import experiments as ex
from ecg.qt.main_window import MainWindow

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "tests" / "fixtures" / "synthetic_mouse_ecg.mat"


@pytest.fixture
def window(qtbot):
    w = MainWindow()
    qtbot.addWidget(w)
    yield w
    dlg = getattr(w, "experiment_dialog", None)
    if dlg is not None:
        dlg.close()
    w.jobs.cancel_all()
    w.jobs.wait(5000)


def _open(qtbot, w):
    w.open_path(str(FIXTURE), check_session=False)
    qtbot.waitUntil(lambda: getattr(w, "experiment_dialog", None) is not None
                    and w.experiment_dialog.isVisible(), timeout=60000)
    return w.experiment_dialog


def test_asked_at_open_then_shown_in_the_header(qtbot, window):
    dlg = _open(qtbot, window)
    assert dlg.rb_none.isChecked()                       # nothing known yet
    dlg.ent_name.setText("Opto BNST")
    dlg.ent_date.setText("2026-12-20")
    dlg.btn_create.click()
    assert dlg.chosen_name() == "Opto BNST"
    dlg.btn_use.click()
    assert window.figures.ent_project_name.get() == "Opto BNST"
    assert window.btn_experiment.text() == "Experiment: Opto BNST"
    assert window.lbl_file.text().startswith("[Opto BNST]")
    assert [e.name for e in ex.known()] == ["Opto BNST"]
    # Not asked again for the same file (another channel of it)...
    window.figures.after = lambda ms, fn=None: fn() if fn else None
    from ecg.app import experiment_controller
    window.experiment_dialog = None
    experiment_controller.after_open(window.figures)
    assert window.experiment_dialog is None
    # ...but the header button asks again; No experiment clears it.
    window.btn_experiment.click()
    dlg = window.experiment_dialog
    assert dlg.chosen_name() == "Opto BNST"
    dlg.rb_none.setChecked(True)
    dlg.btn_use.click()
    assert window.figures.ent_project_name.get() == ""
    assert window.btn_experiment.text() == "No experiment"


def test_rename_and_delete_from_the_dialog(qtbot, window, monkeypatch):
    from PySide6 import QtWidgets
    ex.create("Pilot", "2026-12-01")
    dlg = _open(qtbot, window)
    assert dlg.chosen_name() == "Pilot"                  # the last used, offered first
    dlg.btn_use.click()
    assert window.figures.ent_project_name.get() == "Pilot"
    window.btn_experiment.click()
    dlg = window.experiment_dialog
    dlg.edit(ex.find("Pilot"))
    ent_n, ent_d, ok = dlg.editing
    ent_n.setText("Pilot 2")
    ok()
    assert ex.find("Pilot") is None and ex.find("Pilot 2") is not None
    assert window.figures.ent_project_name.get() == "Pilot 2"   # the recording follows
    assert dlg.chosen_name() == "Pilot 2"
    monkeypatch.setattr(QtWidgets.QMessageBox, "question",
                        staticmethod(lambda *a, **k: QtWidgets.QMessageBox.StandardButton.Yes))
    dlg.delete(ex.find("Pilot 2"))
    assert ex.known() == [] and dlg.chosen_name() is None


def test_a_restored_session_brings_its_experiment_back(qtbot, window, monkeypatch):
    from ecg.app import experiment_controller
    exp = ex.create("Chocs", "2026-12-02")
    ex.create("Other", "")
    window.open_path(str(FIXTURE), check_session=False)
    asked = []
    monkeypatch.setattr(window, "show_experiment_dialog", lambda *a: asked.append(a))
    window.figures._ask_experiment = window.show_experiment_dialog
    window.figures.after = lambda ms, fn=None: fn() if fn else None
    window.figures._experiment_asked_for = None
    experiment_controller.after_open(window.figures, "Chocs")
    assert asked == [] and window.figures.ent_project_name.get() == "Chocs"
    assert ex.known()[0] == exp                          # used last


def test_the_channel_window_also_asks_the_experiment(qtbot, window):
    """One window at open: the experiment chosen with the channel is applied
    once the file is loaded, and no experiment dialog follows."""
    from ecg.app import experiment_controller
    from ecg.app.channel_choice import EXP_NEW, EXP_NONE, experiment_values
    from ecg.qt.dialogs.channel_dialog import ChannelChoiceDialog
    a = ex.create("Opto", "2026-12-03")
    choices = [{"name": "ECG", "analysable": True, "ecg_score": 0.9, "fs": 1000.0},
               {"name": "Resp", "analysable": True, "ecg_score": 0.1, "fs": 1000.0}]
    dlg = ChannelChoiceDialog(window, "f.mat", choices, experiments=ex.known())
    qtbot.addWidget(dlg)
    assert [dlg.cb_experiment.itemText(i) for i in range(dlg.cb_experiment.count())] \
        == experiment_values([a]) == ["Opto (2026-12-03)", EXP_NONE, EXP_NEW]
    assert dlg.chosen_experiment() == "Opto"              # the last used
    assert ChannelChoiceDialog(window, "f.mat", choices).chosen_experiment() is None
    window.open_path(str(FIXTURE), check_session=False)
    window.figures.after = lambda ms, fn=None: fn() if fn else None
    experiment_controller.chosen_at_open(window.figures, str(FIXTURE), "Opto")
    window.experiment_dialog = None
    experiment_controller.after_open(window.figures)
    assert window.experiment_dialog is None
    assert window.figures.ent_project_name.get() == "Opto"
