"""The version is written once, in ecg/__init__.py; everything else reads it."""
import re
import subprocess
import sys
from pathlib import Path

import ecg

ROOT = Path(__file__).resolve().parent.parent
SEMVER = re.compile(r"^\d+\.\d+\.\d+$")


def test_version_is_semver():
    assert SEMVER.match(ecg.__version__)


def test_setup_py_reads_the_package_version():
    out = subprocess.run([sys.executable, "setup.py", "--version"], cwd=ROOT,
                         capture_output=True, text=True, check=True).stdout
    assert out.strip().splitlines()[-1] == ecg.__version__


def test_no_other_file_writes_a_version_number():
    setup_py = (ROOT / "setup.py").read_text(encoding="utf-8")
    spec = (ROOT / "packaging" / "ecg.spec").read_text(encoding="utf-8")
    assert not re.search(r'version\s*=\s*"\d', setup_py)
    assert not re.search(r'VERSION\s*=.*"\d+\.\d+\.\d+"', spec)


def test_build_workflow_checks_the_tag_against_the_package():
    workflow = (ROOT / ".github" / "workflows" / "build-apps.yml").read_text(encoding="utf-8")
    assert "Check the tag against ecg/__init__.py" in workflow


def _as_tuple(v):
    return tuple(int(x) for x in v.split("."))


def test_docs_name_no_version_ahead_of_the_code():
    # "Since 7.5.0 ..." in the docs while the code said 7.4.0 is how the
    # numbers drifted apart: a behaviour documented for a version not out yet.
    current = _as_tuple(ecg.__version__)
    ahead = []
    for doc in sorted((ROOT / "docs").glob("*.md")):
        text = doc.read_text(encoding="utf-8")
        for m in re.finditer(r"(?<![\w.])([5-9]\.\d+\.\d+)(?![\w.])", text):
            if _as_tuple(m.group(1)) > current:
                ahead.append(f"{doc.name}: {m.group(1)}")
    assert not ahead, ahead
