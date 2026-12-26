"""Opening a file asks which channel to analyse (from Tom ECG Analysis): no
channel called "ECG" is assumed. A file with one analysable channel takes it;
otherwise the channels are listed, the most ECG-like first; a preference
opens that one directly; Choose… on the Recording sheet loads another."""
from pathlib import Path

import numpy as np
import pytest
import scipy.io

from ecg.io import channel_prefs

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "synthetic_mouse_ecg.mat"


@pytest.fixture
def window(qtbot):
    from ecg.qt.main_window import MainWindow
    w = MainWindow()
    qtbot.addWidget(w)
    yield w
    w.jobs.wait(5000)


@pytest.fixture
def two_channel_file(tmp_path):
    """The fixture's ECG under another name, a second ECG-like channel, an
    empty input (a few ADC steps) and a flat one."""
    from ecg.io.loaders import load_mat_signal
    ecg = np.asarray(load_mat_signal(str(FIXTURE), "ECG")[0], dtype=np.float64)
    rng = np.random.default_rng(0)
    path = tmp_path / "rig.mat"
    scipy.io.savemat(path, {
        "Lead_II": ecg,
        "Lead_I": 0.8 * ecg + 0.01 * rng.standard_normal(len(ecg)),
        "Unused": rng.integers(0, 6, len(ecg)).astype(np.float64),
        "Flat": np.zeros(len(ecg)),
        "fs": 2000,
    })
    return path


def _raw_loaded(w):
    return w.recording.signal.raw is not None


def test_single_analysable_channel_is_taken_without_asking(qtbot, window, monkeypatch):
    asked = []
    monkeypatch.setattr(window, "ask_channel", lambda *a: asked.append(a) or None)
    window.open_path(str(FIXTURE))
    qtbot.waitUntil(lambda: _raw_loaded(window), timeout=30000)
    assert not asked
    assert window.figures.ent_channel.get() == "ECG"
    assert window.recording.signal.channel == "ECG"
    assert not window.needs_channel_choice()


def test_the_channels_are_listed_and_the_one_picked_is_loaded(qtbot, window, monkeypatch,
                                                              two_channel_file):
    channel_prefs.save({"open_most_ecg_like": False})     # asked each time (Settings)
    asked = []

    def ask(name, choices, current):
        asked.append(choices)
        return "Lead_I"
    monkeypatch.setattr(window, "ask_channel", ask)
    window.open_path(str(two_channel_file))
    qtbot.waitUntil(lambda: _raw_loaded(window), timeout=30000)
    names = [c["name"] for c in asked[0]]
    assert set(names[:2]) == {"Lead_I", "Lead_II"}            # analysable first
    unusable = {c["name"]: c["reason"] for c in asked[0] if not c["analysable"]}
    assert unusable["Flat"] == "flat"
    assert "empty input" in unusable["Unused"]
    assert window.recording.signal.channel == "Lead_I"


def test_cancel_loads_nothing_and_detect_asks_again(qtbot, window, monkeypatch,
                                                    two_channel_file):
    channel_prefs.save({"open_most_ecg_like": False})     # asked each time (Settings)
    answers = [None, "Lead_II"]
    monkeypatch.setattr(window, "ask_channel", lambda *a: answers.pop(0))
    window.open_path(str(two_channel_file))
    qtbot.waitUntil(lambda: not answers[1:], timeout=30000)
    window.jobs.wait(10000)
    qtbot.wait(50)
    assert not _raw_loaded(window)
    assert window.needs_channel_choice()
    assert "No channel chosen" in window.statusBar().currentMessage()
    window.detection.detect()
    qtbot.waitUntil(lambda: window.recording.detection.rpeaks_ok is not None, timeout=60000)
    assert window.recording.signal.channel == "Lead_II"


def test_the_most_ecg_like_channel_opens_directly_by_default(qtbot, window, monkeypatch,
                                                             two_channel_file):
    assert channel_prefs.open_most_ecg_like()
    monkeypatch.setattr(window, "ask_channel",
                        lambda *a: pytest.fail("asked despite the preference"))
    window.open_path(str(two_channel_file))
    qtbot.waitUntil(lambda: _raw_loaded(window), timeout=30000)
    assert window.recording.signal.channel in ("Lead_I", "Lead_II")
    assert "looks most like an ECG" in window.statusBar().toolTip()


def test_choose_loads_another_channel_of_the_open_file(qtbot, window, monkeypatch,
                                                       two_channel_file):
    channel_prefs.save({"open_most_ecg_like": False})     # asked each time (Settings)
    answers = ["Lead_II", "Lead_I"]
    monkeypatch.setattr(window, "ask_channel", lambda *a: answers.pop(0))
    window.open_path(str(two_channel_file))
    qtbot.waitUntil(lambda: _raw_loaded(window), timeout=30000)
    assert window.recording.signal.channel == "Lead_II"
    window.change_channel()
    qtbot.waitUntil(lambda: window.recording.signal.channel == "Lead_I", timeout=30000)
    assert window.recording.signal.filepath == str(two_channel_file)


def test_channel_dialog_greys_out_what_cannot_be_analysed(qtbot):
    from PySide6 import QtCore
    from ecg.qt.dialogs.channel_dialog import ChannelChoiceDialog
    choices = [
        {"name": "A", "fs": 2000, "n": 10, "duration_s": 600.0, "analysable": True,
         "reason": "", "ecg_score": 100.0},
        {"name": "B", "fs": 2000, "n": 10, "duration_s": 2.0, "analysable": False,
         "reason": "too short (2.0 s)", "ecg_score": 0.0},
    ]
    dlg = ChannelChoiceDialog(None, "x.mat", choices, current="")
    qtbot.addWidget(dlg)
    assert dlg.chosen_name() == "A"
    assert "looks like an ECG" in dlg.list.item(0).text()
    b = dlg.list.item(1)
    assert not b.flags() & QtCore.Qt.ItemFlag.ItemIsEnabled
    assert "too short" in b.text()


def test_open_menu_offers_change_channel(qtbot, window, monkeypatch):
    called = []
    monkeypatch.setattr(window, "change_channel", lambda: called.append(1))
    window._fill_recent_menu()
    act = next(a for a in window.menu_recent.actions() if a.text() == "Change channel…")
    assert not act.isEnabled()                          # no recording open
    window.recording.signal.filepath = str(FIXTURE)
    window._fill_recent_menu()
    act = next(a for a in window.menu_recent.actions() if a.text() == "Change channel…")
    assert act.isEnabled()
    act.trigger()
    assert called == [1]
    window.recording.signal.filepath = None
