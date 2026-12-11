"""
setup.py -- minimal setup for development install.

    pip install -e .

This makes `python -m ecg` and `import ecg` work from anywhere.
"""
import re
from pathlib import Path

from setuptools import setup, find_packages

# The version lives in one place, ecg/__init__.py; read as text so that
# installing does not import the package.
_INIT = (Path(__file__).resolve().parent / "ecg" / "__init__.py").read_text(encoding="utf-8")
VERSION = re.search(r'^__version__ = "([^"]+)"', _INIT, re.M).group(1)

setup(
    name="ecg-analysis",
    version=VERSION,
    description="Mouse cardiac ECG analysis toolkit",
    packages=find_packages(include=["ecg", "ecg.*"]),
    package_data={"ecg.app": ["assets/*", "assets/fonts/*"]},   # icon, images, Inter
    python_requires=">=3.10",
    install_requires=[
        "matplotlib",
        "numpy",
        "pandas",
        "scipy",
        "neurokit2",
        "openpyxl",
        "Pillow",
        "scikit-learn",
        "skops",
        "PyWavelets",
        "PySide6-Essentials",
        "pyqtgraph",
    ],
    extras_require={
        "h5": ["h5py"],
        "prism": ["pzfx"],
    },
    entry_points={
        "console_scripts": [
            "ecg-analysis=ecg.__main__:main",
        ],
    },
)
