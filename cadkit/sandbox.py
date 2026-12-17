"""Program policy checks and isolated subprocess execution.

Safety model (deliberately conservative, honestly limited):

* Static AST policy rejects obviously dangerous programs *before* any process
  is started: non-whitelisted imports, dangerous builtins (``open``, ``eval``,
  ``exec``, ...), dunder attribute access.
* The program runs in a **separate process** with its own working directory,
  a scrubbed environment (HOME/TEMP redirected into the workdir), a wall-clock
  timeout and truncated output capture.
* This is **not** a strong sandbox. A determined program can still exhaust CPU
  or memory inside its time slice. OS/container-level isolation is out of
  scope for the MVP and must be stated as such in the paper.
"""

from __future__ import annotations

import ast
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

__all__ = [
    "ProgramRejected",
    "check_program_source",
    "build_child_env",
    "run_child",
    "MAX_PROGRAM_BYTES",
]

#: Modules the generated CadQuery programs may import.
ALLOWED_IMPORT_ROOTS = frozenset({"cadquery", "math", "copy"})

#: Builtins that would break the isolation assumptions.
FORBIDDEN_CALLS = frozenset(
    {
        "open",
        "exec",
        "eval",
        "compile",
        "__import__",
        "input",
        "globals",
        "locals",
        "vars",
        "dir",
        "getattr",
        "setattr",
        "delattr",
        "breakpoint",
        "exit",
        "quit",
        "help",
        "memoryview",
    }
)

#: Names that expose the interpreter internals.
FORBIDDEN_NAMES = frozenset({"__builtins__", "__loader__", "__spec__", "__import__"})

MAX_PROGRAM_BYTES = 256 * 1024
MAX_AST_NODES = 20_000
MAX_OUTPUT_BYTES = 20_000


class ProgramRejected(ValueError):
    """Raised when a generated program violates the static policy."""

    def __init__(self, violations: List[str]):
        self.violations = list(violations)
        super().__init__("; ".join(self.violations))


def check_program_source(source: str) -> List[str]:
    """Return a list of policy violations (empty list means accepted).

    Syntax errors are reported as violations too, so callers can classify them
    without spawning a process.
    """
    violations: List[str] = []

    if len(source.encode("utf-8")) > MAX_PROGRAM_BYTES:
        violations.append(f"program exceeds {MAX_PROGRAM_BYTES} bytes")
        return violations

    try:
        tree = ast.parse(source, filename="program.py")
    except SyntaxError as exc:
        return [f"syntax error at line {exc.lineno}: {exc.msg}"]

    node_count = sum(1 for _ in ast.walk(tree))
    if node_count > MAX_AST_NODES:
        violations.append(f"program has {node_count} AST nodes (limit {MAX_AST_NODES})")
        return violations

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".")[0]
                if root not in ALLOWED_IMPORT_ROOTS:
                    violations.append(
                        f"line {node.lineno}: import of '{alias.name}' is not allowed"
                    )
        elif isinstance(node, ast.ImportFrom):
            root = (node.module or "").split(".")[0]
            if root not in ALLOWED_IMPORT_ROOTS:
                violations.append(
                    f"line {node.lineno}: import from '{node.module}' is not allowed"
                )
        elif isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Name) and func.id in FORBIDDEN_CALLS:
                violations.append(f"line {node.lineno}: call to '{func.id}' is not allowed")
        elif isinstance(node, ast.Attribute):
            if node.attr.startswith("_"):
                violations.append(
                    f"line {node.lineno}: attribute access '{node.attr}' is not allowed"
                )
        elif isinstance(node, ast.Name):
            if node.id in FORBIDDEN_NAMES:
                violations.append(f"line {node.lineno}: name '{node.id}' is not allowed")

    return violations


def build_child_env(workdir: Path) -> Dict[str, str]:
    """Build a scrubbed environment for the CAD subprocess.

    ``USERPROFILE`` is required on Windows: CadQuery/OCCT expands ``~`` and
    raises ``RuntimeError: Could not determine home directory`` without it
    (verified locally, see docs/BASELINE.md).
    """
    repo_root = str(Path(__file__).resolve().parents[1])
    scratch = workdir / "tmp"
    scratch.mkdir(parents=True, exist_ok=True)
    env = {
        "PATH": os.environ.get("PATH", ""),
        "SYSTEMROOT": os.environ.get("SYSTEMROOT", ""),
        "PYTHONPATH": repo_root,
        "PYTHONIOENCODING": "utf-8",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONHASHSEED": "0",
        "TEMP": str(scratch),
        "TMP": str(scratch),
        "HOME": str(scratch),
        "USERPROFILE": str(scratch),
    }
    return env


def run_child(
    args: List[str],
    *,
    cwd: Path,
    timeout_s: float,
    max_output_bytes: int = MAX_OUTPUT_BYTES,
) -> Dict[str, Any]:
    """Run a trusted entry point (e.g. ``-m cadkit.runner``) with isolation."""
    started = time.time()
    try:
        completed = subprocess.run(
            args,
            cwd=str(cwd),
            env=build_child_env(cwd),
            capture_output=True,
            text=True,
            timeout=timeout_s,
        )
    except subprocess.TimeoutExpired as exc:
        return {
            "returncode": None,
            "timed_out": True,
            "duration_s": time.time() - started,
            "stdout_tail": _tail(exc.stdout, max_output_bytes),
            "stderr_tail": _tail(exc.stderr, max_output_bytes),
            "error": f"timeout after {timeout_s}s",
        }
    except OSError as exc:  # interpreter missing, cwd gone, ...
        return {
            "returncode": None,
            "timed_out": False,
            "duration_s": time.time() - started,
            "stdout_tail": "",
            "stderr_tail": "",
            "error": f"{type(exc).__name__}: {exc}",
        }

    return {
        "returncode": completed.returncode,
        "timed_out": False,
        "duration_s": time.time() - started,
        "stdout_tail": _tail(completed.stdout, max_output_bytes),
        "stderr_tail": _tail(completed.stderr, max_output_bytes),
        "error": None,
    }


def _tail(value: Any, max_bytes: int) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        value = value.decode("utf-8", errors="replace")
    value = value.strip()
    if len(value) > max_bytes:
        return "..." + value[-max_bytes:]
    return value


def child_python() -> str:
    """Interpreter used for CAD subprocesses (same env as the parent)."""
    return sys.executable
