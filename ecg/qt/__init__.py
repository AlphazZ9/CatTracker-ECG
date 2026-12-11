"""
ecg.qt -- the PySide6 interface, the only one since 7.0.0.

Run with ``python -m ecg`` (or ``python -m ecg.qt``). The scientific code
(ecg.core, ecg.io, ecg.services) and the application layer (ecg.app) know
nothing of it.

Layout
    app.py           QApplication, theme, main window
    main_window.py   header, tabs, progress
    theme.py         light / dark palettes + style sheet
    workers.py       background jobs: QThreadPool, progress, cancellation
    widgets/         ECG plot (PyQtGraph), Matplotlib canvas
    tabs/            one module per tab

Nothing in ecg.core / ecg.io / ecg.services imports this package.
"""
