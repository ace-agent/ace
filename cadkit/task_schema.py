"""CAD task schema and the mapping onto ACE's sample contract.

One task is a declarative record: natural-language instruction, units,
coordinate system, constraints, tolerances, optional reference model and
output format. Nothing here executes code or talks to an LLM, so the schema
can be validated in tests and reused by the executor, the validator and the
ACE data adapter.

ACE sample contract (see docs/ACE_CODEBASE_MAP.md 4.1): each sample is
``{"context": str, "question": str, "target": str}`` and
``answer_is_correct(predicted, target)`` only receives **strings**. Therefore
``target`` carries the machine-readable constraint payload as a JSON string.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

__all__ = [
    "CadTask",
    "TaskValidationError",
    "VALID_UNITS",
    "VALID_OUTPUT_FORMATS",
    "load_task",
    "load_tasks",
    "parse_target",
]

VALID_UNITS = ("mm", "cm", "m", "in")
VALID_OUTPUT_FORMATS = ("step", "none")

_REQUIRED_FIELDS = ("task_id", "instruction")
_ALLOWED_KEYS = {
    "task_id",
    "instruction",
    "units",
    "coordinate_system",
    "constraints",
    "tolerances",
    "reference_model",
    "output_format",
    "metadata",
}


class TaskValidationError(ValueError):
    """Raised when a task record is malformed."""

    def __init__(self, task_id: Any, errors: List[str]):
        self.task_id = task_id
        self.errors = list(errors)
        super().__init__(f"invalid CAD task {task_id!r}: " + "; ".join(self.errors))


@dataclass(frozen=True)
class CadTask:
    """A single CAD task definition."""

    task_id: str
    instruction: str
    units: str = "mm"
    coordinate_system: Dict[str, Any] = field(default_factory=dict)
    constraints: Dict[str, Any] = field(default_factory=dict)
    tolerances: Dict[str, float] = field(default_factory=dict)
    reference_model: Optional[str] = None
    output_format: str = "step"
    metadata: Dict[str, Any] = field(default_factory=dict)

    # -- validation ---------------------------------------------------------
    def validate(self) -> List[str]:
        """Return a list of problems (empty when the task is usable)."""
        errors: List[str] = []

        for name in _REQUIRED_FIELDS:
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                errors.append(f"'{name}' must be a non-empty string")

        if self.units not in VALID_UNITS:
            errors.append(f"'units' must be one of {list(VALID_UNITS)}, got {self.units!r}")

        if self.output_format not in VALID_OUTPUT_FORMATS:
            errors.append(
                f"'output_format' must be one of {list(VALID_OUTPUT_FORMATS)}, "
                f"got {self.output_format!r}"
            )

        for name in ("coordinate_system", "constraints", "tolerances", "metadata"):
            value = getattr(self, name)
            if not isinstance(value, dict):
                errors.append(f"'{name}' must be an object, got {type(value).__name__}")

        if isinstance(self.tolerances, dict):
            for key, value in self.tolerances.items():
                if not isinstance(value, (int, float)) or isinstance(value, bool):
                    errors.append(f"tolerance '{key}' must be numeric, got {value!r}")
                elif value < 0:
                    errors.append(f"tolerance '{key}' must be >= 0, got {value!r}")

        if self.reference_model is not None and not isinstance(self.reference_model, str):
            errors.append("'reference_model' must be a string path or null")

        return errors

    # -- (de)serialisation ---------------------------------------------------
    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    def to_json(self, *, indent: int = 2) -> str:
        return json.dumps(self.to_dict(), indent=indent, ensure_ascii=False, sort_keys=True)

    @classmethod
    def from_dict(cls, raw: Dict[str, Any]) -> "CadTask":
        if not isinstance(raw, dict):
            raise TaskValidationError(None, [f"task must be an object, got {type(raw).__name__}"])

        unknown = set(raw) - _ALLOWED_KEYS
        if unknown:
            raise TaskValidationError(
                raw.get("task_id"), [f"unknown field(s): {sorted(unknown)}"]
            )

        missing = [name for name in _REQUIRED_FIELDS if name not in raw]
        if missing:
            raise TaskValidationError(raw.get("task_id"), [f"missing field(s): {missing}"])

        task = cls(
            task_id=raw["task_id"],
            instruction=raw["instruction"],
            units=raw.get("units", "mm"),
            coordinate_system=raw.get("coordinate_system") or {},
            constraints=raw.get("constraints") or {},
            tolerances=raw.get("tolerances") or {},
            reference_model=raw.get("reference_model"),
            output_format=raw.get("output_format", "step"),
            metadata=raw.get("metadata") or {},
        )
        errors = task.validate()
        if errors:
            raise TaskValidationError(task.task_id, errors)
        return task

    # -- ACE adapter ---------------------------------------------------------
    def constraints_payload(self) -> Dict[str, Any]:
        """Machine-readable payload stored in ``sample["target"]``."""
        return {
            "task_id": self.task_id,
            "units": self.units,
            "constraints": self.constraints,
            "tolerances": self.tolerances,
            "output_format": self.output_format,
        }

    def to_sample(self) -> Dict[str, Any]:
        """Map the task onto ACE's ``{context, question, target}`` contract.

        * ``question`` - the instruction plus a human-readable constraint list.
        * ``context``  - structured JSON summary (also what the Curator sees).
        * ``target``   - JSON string with the grading payload (see
          :meth:`constraints_payload`).

        Metadata keys starting with ``_`` are private: they are kept in
        ``others["metadata"]`` but **never** sent to the model. Use them for
        oracle information such as expected face counts, which would otherwise
        leak the answer into the prompt and let the Curator memorise it.
        """
        public_metadata = {
            key: value for key, value in self.metadata.items() if not key.startswith("_")
        }
        private_metadata = {
            key: value for key, value in self.metadata.items() if key.startswith("_")
        }

        constraint_lines = [
            f"- {name}: {json.dumps(value, ensure_ascii=False, sort_keys=True)}"
            for name, value in self.constraints.items()
        ] or ["- (none)"]

        question_parts = [
            self.instruction.strip(),
            f"Units: {self.units}",
        ]
        if self.coordinate_system:
            question_parts.append(
                "Coordinate system: "
                + json.dumps(self.coordinate_system, ensure_ascii=False, sort_keys=True)
            )
        question_parts.append("Design constraints:")
        question_parts.extend(constraint_lines)
        question_parts.append(f"Output format: {self.output_format}")

        context = json.dumps(
            {
                "task_id": self.task_id,
                "units": self.units,
                "coordinate_system": self.coordinate_system,
                "constraints": self.constraints,
                "tolerances": self.tolerances,
                "output_format": self.output_format,
                "reference_model": self.reference_model,
                "metadata": public_metadata,
            },
            ensure_ascii=False,
            sort_keys=True,
            indent=2,
        )

        return {
            "context": context,
            "question": "\n".join(question_parts),
            "target": json.dumps(self.constraints_payload(), ensure_ascii=False, sort_keys=True),
            "others": {
                "task_id": self.task_id,
                "metadata": self.metadata,
                "public_metadata": public_metadata,
                "private_metadata": private_metadata,
            },
        }


def parse_target(target: str) -> Dict[str, Any]:
    """Parse the grading payload stored in ``sample["target"]``.

    Never raises: a non-JSON target yields an empty payload so that a malformed
    dataset row becomes a grading failure instead of crashing evaluation.
    """
    if isinstance(target, dict):
        return dict(target)
    empty = {
        "task_id": None,
        "constraints": {},
        "tolerances": {},
        "units": "mm",
        "output_format": "step",
    }
    try:
        parsed = json.loads(target)
    except (TypeError, ValueError):
        return dict(empty)
    if not isinstance(parsed, dict):
        return dict(empty)
    parsed.setdefault("constraints", {})
    parsed.setdefault("tolerances", {})
    parsed.setdefault("units", "mm")
    parsed.setdefault("output_format", "step")
    return parsed


def load_task(path: Any) -> CadTask:
    """Load one task from a JSON file."""
    raw = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    return CadTask.from_dict(raw)


def load_tasks(path: Any) -> List[CadTask]:
    """Load tasks from JSONL, a JSON array, ``{"tasks": [...]}`` or one task object."""
    target = Path(path)
    text = target.read_text(encoding="utf-8-sig")

    if target.suffix.lower() == ".jsonl":
        records: Iterable[Dict[str, Any]] = [
            json.loads(line) for line in text.splitlines() if line.strip()
        ]
    else:
        parsed = json.loads(text)
        if isinstance(parsed, list):
            records = parsed
        elif isinstance(parsed, dict) and isinstance(parsed.get("tasks"), list):
            records = parsed["tasks"]
        elif isinstance(parsed, dict) and "task_id" in parsed:
            records = [parsed]
        else:
            raise TaskValidationError(
                None,
                ["JSON file must contain a task object, a list, or {'tasks': [...]}"],
            )

    return [CadTask.from_dict(record) for record in records]
