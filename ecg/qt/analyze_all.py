# -*- coding: utf-8 -*-
"""
ecg.qt.analyze_all
------------------
Analyze all: every module of the recording, one after the other, in the
background (ported from the Tk application, its P1-6).

Before, "Analyze all" ran the core analysis, then Frequency and Non-linear
HRV (and the epochs when their auto-run was on); Time course (autonomic),
Morphology & Intervals, Events and Breathing each waited for a click on
their own tab. Now the chain goes on with

    core (+ frequency, non-linear) -> epochs -> autonomic -> intervals
    -> events -> breathing

Events after Intervals: the classification uses the PR intervals, and
measuring them afterwards marks it out of date. Intervals and Breathing can
be left out (Settings, "Analyze all includes"; ecg.io.analyze_all_prefs).

Each step starts what its own tab's button starts -- same jobs, same checks
of the peaks and window a result was computed on -- and the next one starts
once nothing runs any more. A step already up to date is skipped. A step
that fails or cannot run does not stop the chain (its own message and the
log say why); the status line ends with what is up to date and what is not.
Only a core analysis that does not complete stops it. Opening another
recording stops it; so does Stop (the Analyze all button reads Stop while
the chain runs, Ctrl+R too), after the step under way, whose result is kept.
The tab shown does not change.
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Callable, Optional

from PySide6 import QtCore

from ecg.app.freshness import UP_TO_DATE
from ecg.io import analyze_all_prefs

if TYPE_CHECKING:
    from ecg.qt.main_window import MainWindow

log = logging.getLogger("ecg")

POLL_MS = 100
IDLE_TICKS = 3            # nothing running for this many polls: the step is over
CORE_IDLE_TICKS = 50      # the core step, when its end was not signalled (a job failed)
START_DELAY_MS = 300      # a job started through a timer has started by then
STOP_LABEL = "Stop"
RUN_LABEL = "Analyze all"


@dataclass(frozen=True)
class Step:
    key: str
    label: str
    start: Callable[[], None]
    done: Callable[[], bool]          # its result is up to date


def _up_to_date(win: Any, *modules: str) -> Callable[[], bool]:
    return lambda: all(win.figures.freshness.status(m).state == UP_TO_DATE for m in modules)


def build_steps(win: "MainWindow", prefs: "Optional[dict[str, bool]]" = None) -> "list[Step]":
    """The steps in their order, without those left out in *prefs*."""
    prefs = prefs if prefs is not None else analyze_all_prefs.load()
    ctl = win.figures.analysis_ctrl
    steps = [
        Step("core", "Core analysis", win.analyze,
             _up_to_date(win, "core", "frequency", "nonlinear")),
        Step("epochs", "Epochs", ctl.compute_epochs, _up_to_date(win, "epochs")),
        Step("autonomic", "Autonomic", lambda: ctl.compute_autonomic(),
             _up_to_date(win, "autonomic")),
        Step("intervals", "Intervals", win.morphology.measure, _up_to_date(win, "intervals")),
        Step("events", "Events", ctl.run_arrhythmia_analysis, _up_to_date(win, "events")),
        Step("breathing", "Breathing", lambda: _start_breathing(win),
             lambda: win.breathing.state() == UP_TO_DATE),
    ]
    return [s for s in steps if prefs.get(s.key, True)]


def _start_breathing(win: Any) -> None:
    """What opening the tab does (auto-tuned the first time, the session's
    settings when it brought some); out of date: again with the settings
    shown."""
    tab = win.breathing
    if tab.current() is None:
        tab.shown()
    else:
        tab.run(tune=False)


def left_out_labels(prefs: "dict[str, bool]") -> "tuple[str, ...]":
    names = {"intervals": "Intervals", "breathing": "Breathing"}
    return tuple(names[k] for k in analyze_all_prefs.OPTIONAL_STEPS if not prefs.get(k, True))


class AnalyzeAllPipeline:
    """Runs *steps* one after the other on the Qt event loop of *win*."""

    def __init__(self, win: Any, steps: "list[Step]", left_out: "tuple[str, ...]" = ()) -> None:
        self.win = win
        self.steps = steps
        self.left_out = left_out
        self.outcome: "dict[str, str]" = {}      # key -> "done" | "skipped" | "not computed"
        self.timings: "dict[str, float]" = {}    # key -> seconds the step took
        self.running = False
        self.cancelled = False
        self.current: Optional[int] = None
        self.core_ended = False                  # set by MainWindow at the end of Analyze
        self.stopped: Optional[str] = None       # why it stopped early (None: it ran through)
        self._gen: Optional[int] = None
        self._t0 = 0.0
        self._step_t0 = 0.0

    # ── public ──────────────────────────────────────────────────────────
    def start(self) -> None:
        self.running = True
        self._t0 = time.monotonic()
        self._gen = self.win.generation
        log.info("Analyze all: %s", ", ".join(s.label for s in self.steps))
        self._show_stop()
        self._run(0)

    def cancel(self) -> None:
        """Stop after the step under way (its result is kept)."""
        if self.running and not self.cancelled:
            self.cancelled = True
            log.info("Analyze all: stop asked")
            self.win.set_status("Analyze all: stopping after the step under way…")

    # ── chain ───────────────────────────────────────────────────────────
    def _busy(self) -> bool:
        win = self.win
        return bool(win._active or getattr(win, "_analyzing", False)
                    or getattr(win.breathing, "_busy", False))

    def _recording_changed(self) -> bool:
        return self.win.generation != self._gen

    def _later(self, ms: int, fn: Callable[[], None]) -> None:
        QtCore.QTimer.singleShot(ms, fn)

    def _run(self, i: int) -> None:
        if self._recording_changed():
            self._finish(stopped="another recording was opened")
            return
        if self.cancelled:
            self._finish(stopped="stopped")
            return
        if i >= len(self.steps):
            self._finish()
            return
        step = self.steps[i]
        self.current = i
        if i > 0 and step.done():                 # computed already, on these peaks
            self.outcome[step.key] = "skipped"
            self._run(i + 1)
            return
        self.win.set_status(f"Analyze all — {i + 1}/{len(self.steps)} {step.label}…")
        self._step_t0 = time.monotonic()
        try:
            step.start()
        except Exception:                          # its own message may not have shown
            log.exception("Analyze all: %s could not start", step.label)
        self._later(START_DELAY_MS, lambda: self._wait(i, 0))

    def _wait(self, i: int, idle: int) -> None:
        if self._recording_changed():
            self._finish(stopped="another recording was opened")
            return
        step = self.steps[i]
        idle = 0 if self._busy() else idle + 1
        # Analyze draws between its jobs (core, frequency, non-linear): it is
        # over when its chain says so -- or, if a job of it failed, once
        # nothing has run for CORE_IDLE_TICKS.
        need = IDLE_TICKS if (step.key != "core" or self.core_ended) else CORE_IDLE_TICKS
        if idle < need:
            self._later(POLL_MS, lambda: self._wait(i, idle))
            return
        self.timings[step.key] = round(time.monotonic() - self._step_t0
                                       - need * POLL_MS / 1000.0, 2)
        ok = False
        try:
            ok = bool(step.done())
        except Exception:
            log.exception("Analyze all: state of %s not read", step.label)
        self.outcome[step.key] = "done" if ok else "not computed"
        if not ok:
            log.warning("Analyze all: %s not computed (see its tab)", step.label)
        if step.key == "core" and not ok:
            self._finish(stopped="the core analysis did not complete")
            return
        self._run(i + 1)

    # ── end ─────────────────────────────────────────────────────────────
    def summary(self, stopped: "Optional[str]" = None) -> "tuple[str, bool]":
        """(status text, warn) of the chain's end."""
        n = len(self.steps)
        ok = [s for s in self.steps if self.outcome.get(s.key) in ("done", "skipped")]
        failed = [s.label for s in self.steps if self.outcome.get(s.key) == "not computed"]
        not_run = [s.label for s in self.steps if s.key not in self.outcome]
        secs = time.monotonic() - self._t0
        parts = [f"{len(ok)}/{n} up to date ({secs:.0f} s)"]
        if failed:
            parts.append("not computed: " + ", ".join(failed) + " (see their tabs and the log)")
        if not_run and stopped:
            parts.append("not run: " + ", ".join(not_run))
        if self.left_out:
            parts.append("left out: " + ", ".join(self.left_out) + " (Settings)")
        if not stopped:
            head = "Analyze all done"
        elif stopped == "stopped":
            head = "Analyze all stopped"
        else:
            head = f"Analyze all stopped — {stopped}"
        return f"{head}: " + "; ".join(parts), not (len(ok) == n and not stopped)

    def _finish(self, stopped: "Optional[str]" = None) -> None:
        self.running = False
        self.stopped = stopped
        self.current = None
        text, warn = self.summary(stopped)
        log.info(text)
        if stopped != "another recording was opened":
            self.win.set_status(text, warn=warn)
        self._restore_button()
        done = getattr(self.win, "_analyze_all_finished", None)
        if callable(done):
            done(self)

    # ── the Analyze all button reads Stop while the chain runs ─────────
    def _show_stop(self) -> None:
        btn = self.win.btn_analyze
        btn.setText(STOP_LABEL)
        btn.setToolTip("Stop Analyze all after the step under way (its result is kept)")

    def _restore_button(self) -> None:
        btn = self.win.btn_analyze
        btn.setText(RUN_LABEL)
        btn.setToolTip("")
