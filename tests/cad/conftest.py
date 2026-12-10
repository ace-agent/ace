"""Shared fixtures for cadkit tests.

Temporary working directories are created **inside the repository** (``.scratch/``)
instead of the system temp dir: on this Windows host the sandbox blocks writes
to freshly created temp sub-directories, and CadQuery's STEP writer then fails
silently. See docs/BASELINE.md 3.1.
"""

import shutil
import sys
import uuid
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


@pytest.fixture()
def cad_workdir():
    """Writable, isolated directory for CAD artifacts (STEP files, reports)."""
    directory = REPO_ROOT / ".scratch" / f"pytest-{uuid.uuid4().hex[:8]}"
    directory.mkdir(parents=True, exist_ok=True)
    try:
        yield directory
    finally:
        shutil.rmtree(directory, ignore_errors=True)
