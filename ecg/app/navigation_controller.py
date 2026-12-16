# -*- coding: utf-8 -*-
"""
navigation_controller.py
-------------------------
NavigationController -- the Events tab's zoom: stepping it left/right and
selecting an event (its window, then app._draw_arr_detail()). The Tk detail
view's navigation (arrow keys, minimap, wheel zoom, Go to, spike stepping)
is gone: the Qt Signal & Detection tab has its own.
"""
from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from ecg.core.models import event_kind_label
from ecg.app.state import MIN_VIEW_WINDOW_S
from ecg.app.theme import BLUE_DARK, BORDER, TEXT

if TYPE_CHECKING:
    from typing import Any as ECGApp     # the interface's app object

log = logging.getLogger("ecg")


class NavigationController:
    def __init__(self, app: "ECGApp") -> None:
        self.app = app

    def arr_navigate(self, direction: int) -> None:
        app = self.app
        if app.signal.time is None:
            return
        step = app.analysis.arr_win * 0.7
        max_t = max(0.0, float(app.signal.time[-1]) - app.analysis.arr_win)
        app.analysis.arr_nav_pos = max(0.0, min(max_t, app.analysis.arr_nav_pos + direction * step))
        app._draw_arr_detail()

    def select_arrhythmia_event(self, idx: int) -> None:
        """Highlight selected card and load the ECG window for this event."""
        app = self.app
        events = app.analysis.arrhythmia_events
        if not events or idx < 0 or idx >= len(events):
            return

        # Highlight selected card, reset others
        for i, w in enumerate(app._arr_card_widgets):
            try:
                w.configure(border_color=BLUE_DARK if i == idx else BORDER)
            except Exception as e:
                log.debug("card border_color configure failed: %s", e)

        app.analysis.arr_selected_idx = idx
        ev = events[idx]

        # Compute window: centre on episode with ±1.5 s padding
        try:
            win = float(app.ent_arr_win.get())
        except Exception:
            win = 3.0
        app.analysis.arr_win = max(MIN_VIEW_WINDOW_S, win)

        padding = max(app.analysis.arr_win * 0.25, 0.5)
        ep_dur  = max(ev.duration_s, 0.1)
        t_centre = ev.t_start + ep_dur / 2
        t_start  = max(0.0, t_centre - app.analysis.arr_win / 2)
        if app.signal.time is not None:
            t_start = min(t_start, max(0.0, float(app.signal.time[-1]) - app.analysis.arr_win))
        # Expand window if episode is longer than current win
        if ep_dur + 2 * padding > app.analysis.arr_win:
            app.analysis.arr_win = min(ep_dur + 2 * padding, 30.0)
            t_start = max(0.0, ev.t_start - padding)

        # draw_arr_detail() re-reads the window from the entry box, so write
        # the (possibly expanded) window back -- otherwise the expansion
        # above is silently undone and the long episode is cut off.
        try:
            app.ent_arr_win.delete(0, "end")
            app.ent_arr_win.insert(0, f"{app.analysis.arr_win:.2f}")
        except Exception as _exc:
            log.debug("ent_arr_win update failed: %s", _exc)

        app.analysis.arr_nav_pos = t_start
        app._draw_arr_detail()

        # Update title bar
        sev_icon = {"alert": "🔴", "warning": "🟠", "info": "🔵"}.get(ev.severity, "·")
        app.lbl_arr_event_title.configure(  # type: ignore[union-attr]
            text=f"{sev_icon}  #{idx+1}  {event_kind_label(ev.kind)}"
                 f"  —  {ev.t_start:.2f} s → {ev.t_end:.2f} s  ({ev.hr_mean:.0f} bpm)",
            text_color=TEXT,
        )
