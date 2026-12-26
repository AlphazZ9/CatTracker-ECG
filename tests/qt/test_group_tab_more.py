"""Group tab in Qt, Tom ECG Analysis 6.5.0: All vs reference (Δ % of the
reference, every segment in the figure), By Condition (conditions guessed
from the file names), Choose recordings… and Add segment files…, with no
recording open."""
from __future__ import annotations

import pandas as pd
from PySide6 import QtWidgets

from ecg.app.group_helpers import FIG_ALL_SEGMENTS, FIG_PAIR
from ecg.io import group_compare as gc
from ecg.io import group_conditions as gcond
from ecg.io import group_data as gd
from ecg.qt.main_window import MainWindow
from tests.io.test_group_conditions import _table as cond_table
from tests.io.test_group_segments_vs_reference import _table as ref_table


def _window(qtbot, monkeypatch):
    w = MainWindow()
    qtbot.addWidget(w)
    monkeypatch.setattr(QtWidgets.QMessageBox, "critical",
                        staticmethod(lambda *a, **k: (_ for _ in ()).throw(
                            AssertionError(f"message box: {a[1:]}"))))
    return w


def test_all_vs_reference_and_every_segment_in_the_figure(qtbot, tmp_path, monkeypatch):
    p = tmp_path / "g.xlsx"
    _sh, an = ref_table(p)
    gd.save_animals(str(p), an)
    w = _window(qtbot, monkeypatch)
    g = w.group
    assert not g.buttons["add"].isEnabled()             # no recording open: none needed
    assert "No recording open" in g.lbl_rec.text()
    assert g.load(str(p))
    g.cb_by.setCurrentText(gc.BY_GROUP)
    g.cb_an.setCurrentText(gc.AN_SEGMENTS)
    g.cb_pairs.setCurrentText(gc.PAIRS_REF)
    assert g.lbl_cmp.text() == "Reference" and not g.cb_b.isEnabled() and g.chk_pct.isEnabled()
    g.cb_a.setCurrentText("Pre Stim")
    sh, an = gd.read_sheets(str(p)), gd.animals_frame(gd.read_sheets(str(p)))
    ref = gc.analyse_segments(sh, an, gc.BY_GROUP, "Pre Stim", g.cb_b.currentText(), None,
                              pairs=gc.PAIRS_REF, leave_out=True, pct=False)
    pd.testing.assert_frame_equal(g.res.display, ref.display)
    g.chk_pct.setChecked(True)
    ref = gc.analyse_segments(sh, an, gc.BY_GROUP, "Pre Stim", g.cb_b.currentText(), None,
                              pairs=gc.PAIRS_REF, leave_out=True, pct=True)
    pd.testing.assert_frame_equal(g.res.display, ref.display)
    assert g.res.figure.get("kind") == "segments"
    # One pair on 3 segments: the figure offers every segment at once.
    g.cb_pairs.setCurrentText(gc.PAIRS_ONE)
    assert not g.chk_pct.isEnabled()
    assert g.cb_fig_view.isVisibleTo(g) and g.cb_fig_view.currentText() == FIG_ALL_SEGMENTS
    assert g.res.figure["all_segments"]["kind"] == "segments"
    g.cb_fig_view.setCurrentText(FIG_PAIR)
    assert not g.fig_all
    out = tmp_path / "fig.png"
    monkeypatch.setattr(QtWidgets.QFileDialog, "getSaveFileName",
                        staticmethod(lambda *a, **k: (str(out), "")))
    g.save_figure()
    assert out.exists()


def test_by_condition_with_conditions_from_the_file_names(qtbot, tmp_path, monkeypatch):
    p = tmp_path / "g.xlsx"
    cond_table(p, n=4, set_conditions=False)
    w = _window(qtbot, monkeypatch)
    g = w.group
    assert g.load(str(p))
    assert g.tbl_animals.horizontalHeaderItem(4).text() == "Condition"
    g.guess_conditions()
    assert set(g.animals["condition"]) == {"DMX", "NA"}
    assert set(gd.animals_frame(gd.read_sheets(str(p)))["condition"]) == {"DMX", "NA"}
    g.cb_by.setCurrentText(gcond.BY_CONDITION)
    g.cb_an.setCurrentText(gc.AN_WHOLE)
    sh = gd.read_sheets(str(p))
    ref = gcond.analyse_whole_by_condition(sh, gd.animals_frame(sh), None)
    pd.testing.assert_frame_equal(g.res.display, ref.display)
    g.cb_an.setCurrentText(gc.AN_SEGMENTS)
    assert g.res is not None and g.res.by == gcond.BY_CONDITION
    g.cb_an.setCurrentText(gc.AN_TIME)
    assert g.res is None and "By Condition works on" in g.lbl_notes.text()


def test_choose_recordings_and_add_segment_files(qtbot, tmp_path, monkeypatch):
    from ecg.io.group_sessions import AS_SAVED
    from tests.qt.test_group_sessions_qt import _saved
    a = _saved(tmp_path, "a 1146.smr", "1146", "F", "BNST")
    b = _saved(tmp_path, "b 206.smr", "206", "m", "Other")
    w = _window(qtbot, monkeypatch)
    g = w.group
    reviews = []
    monkeypatch.setattr(g, "show_review", lambda title, review: reviews.append(review))
    g.choose_recordings([a, b], AS_SAVED)
    assert g.sheets is not None and g.path == "" and len(g.animals) == 2
    assert "2 recordings added" in g.lbl_msg.text() and reviews
    # The Compare segments results of two mice, exported as Excel.
    from ecg.io import segment_export as se
    from tests.io.test_segment_import import _shifted
    from tests.io.test_segment_export import _result
    res = _result(3)
    f1, f2 = tmp_path / "m1 - segments.xlsx", tmp_path / "m2 - segments.xlsx"
    se.write_xlsx(res, str(f1))
    se.write_xlsx(_shifted(res, 300.0, "M2", "D:/x/1721M.mat"), str(f2))
    bad = tmp_path / "other.xlsx"
    pd.DataFrame({"x": [1]}).to_excel(bad, index=False)
    reviews.clear()
    g.add_segment_files([str(f1), str(f2), str(bad)])
    assert len(g.animals) == 4 and "2 segment files added" in g.lbl_msg.text()
    assert "1 left out" in g.lbl_msg.text() and reviews
    tags = gc.segment_tags(g.sheets[gd.SHEET_SEGMENTS])
    assert tags == ["Before", "After", "Late"]
