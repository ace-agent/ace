"""Trusted entry point executed inside the CAD subprocess.

Usage::

    python -m cadkit.runner <workdir>

Reads ``<workdir>/program.py`` (untrusted, generated) and ``<workdir>/task.json``
(trusted spec), executes the program, exports STEP, inspects the geometry and
writes ``<workdir>/runner_result.json``.

Grading (constraint validation) deliberately happens in the trusted parent
process, not here.
"""

from __future__ import annotations

import json
import sys
import time
import traceback
from pathlib import Path
from typing import Any, Dict, Optional

RESULT_FILENAME = "runner_result.json"
PROGRAM_FILENAME = "program.py"
TASK_FILENAME = "task.json"
STEP_FILENAME = "model.step"


def _write_result(workdir: Path, payload: Dict[str, Any]) -> None:
    (workdir / RESULT_FILENAME).write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True),
        encoding="utf-8",
    )


def _classify(exc: BaseException) -> str:
    """Map an exception to the project's failure taxonomy."""
    name = type(exc).__name__
    module = getattr(type(exc), "__module__", "") or ""
    if module.startswith("OCP") or name.startswith(("StdFail_", "BRep", "Standard_")):
        return "kernel_operation_failed"
    if "NotDone" in name:
        return "kernel_operation_failed"
    return "runtime_error"


def _describe(exc: BaseException) -> Dict[str, Any]:
    return {
        "type": type(exc).__name__,
        "module": getattr(type(exc), "__module__", ""),
        "message": str(exc),
        "traceback_tail": traceback.format_exc()[-2000:],
    }


def _exportable(result: Any, shape: Any) -> Any:
    """Return something ``cadquery.exporters.export`` accepts."""
    import cadquery as cq

    if isinstance(result, cq.Workplane):
        return result
    wrapped = getattr(result, "wrapped", None)
    if wrapped is not None:
        return result
    return cq.Shape.cast(shape)


def main(argv: Optional[list] = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv:
        print("usage: python -m cadkit.runner <workdir>", file=sys.stderr)
        return 2

    workdir = Path(argv[0]).resolve()
    started = time.time()
    payload: Dict[str, Any] = {
        "status": "unknown",
        "exception": None,
        "inspection": None,
        "step": None,
        "roundtrip": None,
        "duration_s": 0.0,
    }

    try:
        from cadkit.geometry_inspector import coerce_shape, inspect_shape
        from cadkit.sandbox import check_program_source
        from cadkit.step_io import compare_reports, export_step, import_step

        task = json.loads((workdir / TASK_FILENAME).read_text(encoding="utf-8"))
        source = (workdir / PROGRAM_FILENAME).read_text(encoding="utf-8")

        violations = check_program_source(source)
        if violations:
            payload["status"] = (
                "syntax_error" if violations[0].startswith("syntax error") else "forbidden_api"
            )
            payload["exception"] = {"type": "ProgramPolicy", "violations": violations}
            payload["duration_s"] = time.time() - started
            _write_result(workdir, payload)
            return 0

        # Execute the generated program inside this (already isolated) process.
        import cadquery as cq

        namespace: Dict[str, Any] = {"__name__": "__cad_program__", "cq": cq}
        exec(compile(source, PROGRAM_FILENAME, "exec"), namespace)  # noqa: S102 - sandboxed child

        if "result" not in namespace:
            payload["status"] = "no_result"
            payload["exception"] = {
                "type": "MissingResult",
                "message": "program must assign its final geometry to a variable named 'result'",
            }
            payload["duration_s"] = time.time() - started
            _write_result(workdir, payload)
            return 0

        raw_result = namespace["result"]
        try:
            shape = coerce_shape(raw_result)
        except TypeError as exc:
            payload["status"] = "invalid_result"
            payload["exception"] = _describe(exc)
            payload["duration_s"] = time.time() - started
            _write_result(workdir, payload)
            return 0

        if shape is None:
            payload["status"] = "null_shape"
            payload["exception"] = {"type": "EmptyShape", "message": "program produced no geometry"}
            payload["duration_s"] = time.time() - started
            _write_result(workdir, payload)
            return 0

        inspection = inspect_shape(shape, units=task.get("units", "mm"))
        payload["inspection"] = inspection

        if task.get("output_format", "step") == "step":
            step_path = workdir / STEP_FILENAME
            export_result = export_step(_exportable(raw_result, shape), step_path)
            payload["step"] = export_result
            if not export_result["success"]:
                payload["status"] = "step_export_failure"
                payload["exception"] = {
                    "type": "StepExportFailure",
                    "message": export_result.get("error") or "STEP export failed",
                }
                payload["duration_s"] = time.time() - started
                _write_result(workdir, payload)
                return 0

            if task.get("verify_roundtrip", True):
                after = inspect_shape(import_step(step_path), units=task.get("units", "mm"))
                differences = compare_reports(inspection, after)
                payload["roundtrip"] = {"differences": differences}
                # 1e-6 was too strict for filleted / swept shapes: a valid mug
                # body + folded handle re-imported with a 1.2e-6 relative
                # volume difference (all other checks identical) and was
                # rejected. 1e-4 (0.01%) still catches real geometry loss.
                passed = (
                    differences["solid_count_equal"]
                    and differences["volume_rel_error"] <= 1e-4
                    and differences["bbox_max_abs_error"] <= 1e-6
                    and after["shape"]["is_valid"]
                )
                payload["roundtrip"]["passed"] = bool(passed)
                if not passed:
                    payload["status"] = "step_roundtrip_mismatch"
                    payload["duration_s"] = time.time() - started
                    _write_result(workdir, payload)
                    return 0

        payload["status"] = "success"
        payload["duration_s"] = time.time() - started
        _write_result(workdir, payload)
        return 0

    except BaseException as exc:  # noqa: BLE001 - reported, never swallowed
        payload["status"] = _classify(exc)
        payload["exception"] = _describe(exc)
        payload["duration_s"] = time.time() - started
        try:
            _write_result(workdir, payload)
        except Exception:
            traceback.print_exc()
        return 0


if __name__ == "__main__":  # pragma: no cover - exercised via subprocess
    raise SystemExit(main())
