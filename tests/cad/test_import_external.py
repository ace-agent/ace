"""External dataset importer: code cleaning, unit handling, rejection paths."""

import importlib.util
import json
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]


def _load_importer():
    spec = importlib.util.spec_from_file_location(
        "import_external_tasks", REPO_ROOT / "scripts" / "import_external_tasks.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


importer = _load_importer()


def test_clean_code_strips_fences_and_prose():
    raw = "Here is the program:\n```python\nimport cadquery as cq\nresult = cq.Workplane('XY').box(1, 1, 1)\n```\nDone."

    cleaned = importer.clean_code(raw)

    assert cleaned.startswith("import cadquery as cq")
    assert "```" not in cleaned
    assert cleaned.endswith("\n")


def test_clean_code_drops_leading_prose_without_fences():
    raw = "Sure! This builds a box.\nimport cadquery as cq\nresult = cq.Workplane('XY').box(2, 2, 2)\n"

    cleaned = importer.clean_code(raw)

    assert cleaned.splitlines()[0] == "import cadquery as cq"


def test_missing_fields_are_rejected_without_running_code(cad_workdir):
    outcome = importer.import_record(
        {"input": "a box"},
        index=0,
        run_root=cad_workdir,
        timeout_s=10,
        source="test",
        license_name="CC0",
    )

    assert outcome["status"] == "rejected"
    assert outcome["reason"] == "missing_description_or_code"


def test_overlong_description_is_rejected(cad_workdir):
    outcome = importer.import_record(
        {"input": "x" * 5000, "output": "result = None"},
        index=0,
        run_root=cad_workdir,
        timeout_s=10,
        source="test",
        license_name="CC0",
    )

    assert outcome["status"] == "rejected"
    assert outcome["reason"] == "description_too_long"


def test_valid_record_is_converted_with_derived_constraints(cad_workdir):
    record = {
        "input": "A 20 x 10 x 5 mm block with a 4 mm through hole in the centre.",
        "output": (
            "import cadquery as cq\n"
            "result = cq.Workplane('XY').box(20, 10, 5)"
            ".faces('>Z').workplane().hole(4)\n"
        ),
    }

    outcome = importer.import_record(
        record,
        index=7,
        run_root=cad_workdir,
        timeout_s=120,
        source="unit-test",
        license_name="CC0-1.0",
        units="mm",
    )

    assert outcome["status"] == "ok", outcome
    task = outcome["task"]
    assert task["task_id"] == "ext-00007"
    assert task["units"] == "mm"
    assert task["constraints"]["expected_solid_count"] == 1
    assert task["constraints"]["holes"]["diameter"] == pytest.approx(4.0, abs=1e-6)
    assert task["metadata"]["source"] == "unit-test"
    assert task["metadata"]["license"] == "CC0-1.0"
    # only a hash of the reference program is kept, never the code itself
    assert "import cadquery" not in json.dumps(task["metadata"])
    assert len(task["metadata"]["reference_program_sha256"]) == 64


def test_unexecutable_program_is_rejected(cad_workdir):
    outcome = importer.import_record(
        {"input": "a box", "output": "import cadquery as cq\nresult = 1 / 0\n"},
        index=1,
        run_root=cad_workdir,
        timeout_s=60,
        source="test",
        license_name="CC0",
    )

    assert outcome["status"] == "rejected"
    assert outcome["reason"].startswith("execution:")


def test_unit_scale_tolerances(cad_workdir):
    """Text2CAD models are normalised, so tolerances must not be millimetres."""
    record = {
        "input": "A unit-scale block 0.2 x 0.1 x 0.05 with a 0.04 hole.",
        "output": (
            "import cadquery as cq\n"
            "result = cq.Workplane('XY').box(0.2, 0.1, 0.05)"
            ".faces('>Z').workplane().hole(0.04)\n"
        ),
    }

    outcome = importer.import_record(
        record,
        index=2,
        run_root=cad_workdir,
        timeout_s=120,
        source="unit-test",
        license_name="CC0",
        units="m",
    )

    assert outcome["status"] == "ok", outcome
    assert outcome["task"]["units"] == "m"
    assert outcome["task"]["tolerances"]["length"] == pytest.approx(0.001)
