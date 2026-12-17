"""Static program policy and child-environment tests (no subprocess spawned)."""

from pathlib import Path

import pytest

from cadkit.sandbox import build_child_env, check_program_source


GOOD_PROGRAM = """
import cadquery as cq
import math

result = cq.Workplane("XY").box(60, 40, 10).edges("|Z").fillet(math.sqrt(9))
"""


def test_allowed_program_passes():
    assert check_program_source(GOOD_PROGRAM) == []


@pytest.mark.parametrize(
    "program",
    [
        "import os\nresult = None",
        "from os import path\nresult = None",
        "import subprocess\nresult = None",
        "import socket\nresult = None",
    ],
)
def test_non_whitelisted_imports_are_rejected(program):
    violations = check_program_source(program)

    assert violations
    assert "not allowed" in violations[0]


@pytest.mark.parametrize(
    "program",
    [
        "result = open('x.txt')",
        "result = eval('1+1')",
        "result = exec('x=1')",
        "result = __import__('os')",
        "result = getattr(1, 'real')",
    ],
)
def test_dangerous_calls_are_rejected(program):
    violations = check_program_source(program)

    assert violations
    assert "not allowed" in violations[0]


def test_dunder_attribute_access_is_rejected():
    violations = check_program_source("result = ().__class__")

    assert violations
    assert "__class__" in violations[0]


def test_syntax_error_is_reported_with_line():
    violations = check_program_source("result = (\n")

    assert violations
    assert violations[0].startswith("syntax error at line")


def test_oversized_program_is_rejected():
    program = "result = None\n" + "# padding\n" * 40_000

    violations = check_program_source(program)

    assert violations
    assert "exceeds" in violations[0]


def test_child_env_redirects_home_and_temp_into_workdir(cad_workdir):
    env = build_child_env(cad_workdir)

    for key in ("HOME", "TEMP", "TMP", "USERPROFILE"):
        assert Path(env[key]).is_relative_to(cad_workdir), key

    # CadQuery/OCCT expands '~', which needs USERPROFILE on Windows
    assert "USERPROFILE" in env
    assert Path(env["USERPROFILE"]).is_dir()
    assert env["PYTHONHASHSEED"] == "0"
    assert env["PYTHONPATH"]
    assert Path(env["PYTHONPATH"]).is_dir()


def test_copy_import_is_allowed_for_reference_programs():
    from cadkit.sandbox import check_program_source

    source = "import cadquery as cq\nimport copy\nresult = copy.deepcopy(cq.Workplane('XY').box(1, 1, 1))\n"
    assert check_program_source(source) == []
