"""ACE DataProcessor for CAD tasks.

This is the adapter between ACE's text-in/text-out evaluation loop and the
deterministic CAD pipeline in ``cadkit``:

    ACE sample (context, question, target)
        target -> CadTask constraints (JSON string)
        Generator.final_answer -> CadQuery program (string)
        answer_is_correct(program, target)
            -> cadkit.executor.execute_program(...)
            -> status == "success" AND constraints.passed

Critical implementation details (see docs/ACE_CODEBASE_MAP.md 4.2):

* ``answer_is_correct`` is called at least twice per sample (once per sample,
  then again inside ``evaluate_accuracy``). Results are cached by
  ``(program, target)`` so the CAD kernel runs once.
* CAD execution is serialised with a lock: a run already costs ~1.8 s and
  ``test_workers`` parallelises LLM calls, not geometry.
* Evidence is retained so that the Phase 4 geometry-grounded Reflector can pull
  the report for the exact (program, target) pair under reflection.
"""

from __future__ import annotations

import hashlib
import json
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional

from cadkit.evidence import build_reflection_brief
from cadkit.executor import execute_program, make_run_dir
from cadkit.task_schema import CadTask, parse_target

__all__ = ["DataProcessor", "load_data"]


def load_data(data_path: str) -> List[Dict[str, Any]]:
    """Load tasks from a JSONL / JSON file."""
    path = Path(data_path)
    if not path.exists():
        raise FileNotFoundError(f"Data file not found: {data_path}")

    if path.suffix.lower() == ".jsonl":
        records = [
            json.loads(line)
            for line in path.read_text(encoding="utf-8-sig").splitlines()
            if line.strip()
        ]
    else:
        parsed = json.loads(path.read_text(encoding="utf-8-sig"))
        records = parsed if isinstance(parsed, list) else parsed.get("tasks", [])

    print(f"Loaded {len(records)} samples from {data_path}")
    return records


class DataProcessor:
    """CAD task adapter for ACE (process / grade / aggregate)."""

    def __init__(
        self,
        task_name: str,
        run_root: str = "./results/cad_runs",
        timeout_s: float = 120.0,
        verify_roundtrip: bool = True,
        feedback_mode: str = "evidence",
        grading_mode: str = "constraints",
    ):
        """
        Args:
            task_name: dataset name (e.g. ``cad_seed``), used for reporting only.
            run_root: directory that receives one folder per execution.
            timeout_s: wall-clock timeout for a single CAD program.
            verify_roundtrip: check STEP export/re-import consistency per run.
            feedback_mode: ``evidence`` sends the geometry brief to the Reflector
                (B4); ``text`` sends the official ACE sentence instead (B3).
            grading_mode: ``constraints`` grades geometry (default);
                ``execution`` only requires the program to run (ablation A4).
        """
        if feedback_mode not in ("evidence", "text"):
            raise ValueError(f"feedback_mode must be 'evidence' or 'text', got {feedback_mode!r}")
        if grading_mode not in ("constraints", "execution"):
            raise ValueError(
                f"grading_mode must be 'constraints' or 'execution', got {grading_mode!r}"
            )
        self.task_name = task_name
        self.run_root = Path(run_root)
        self.timeout_s = timeout_s
        self.verify_roundtrip = verify_roundtrip
        self.feedback_mode = feedback_mode
        self.grading_mode = grading_mode

        self._lock = threading.Lock()
        self._results: Dict[str, Dict[str, Any]] = {}
        self._errors: Dict[str, str] = {}

    # ------------------------------------------------------------------
    # 1. data preparation
    # ------------------------------------------------------------------
    def process_task_data(self, raw_data: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Convert raw task records into ACE samples ``{context, question, target}``."""
        samples: List[Dict[str, Any]] = []
        for raw in raw_data:
            task = raw if isinstance(raw, CadTask) else CadTask.from_dict(raw)
            sample = task.to_sample()
            sample["others"] = {
                "task_id": task.task_id,
                "difficulty": task.metadata.get("difficulty"),
                "tags": task.metadata.get("tags", []),
                "metadata": task.metadata,
            }
            samples.append(sample)
        print(f"Prepared {len(samples)} CAD samples for task '{self.task_name}'")
        return samples

    # ------------------------------------------------------------------
    # 2. grading
    # ------------------------------------------------------------------
    @staticmethod
    def _cache_key(program: str, target: str) -> str:
        digest = hashlib.sha256()
        digest.update(program.encode("utf-8", errors="replace"))
        digest.update(b"\x00")
        digest.update(target.encode("utf-8", errors="replace"))
        return digest.hexdigest()

    @staticmethod
    def _task_from_target(target: Any) -> CadTask:
        """Rebuild the grading task from the payload carried in ``target``."""
        payload = parse_target(target)
        return CadTask(
            task_id=str(payload.get("task_id") or "unknown"),
            instruction="(reconstructed from sample target)",
            units=payload.get("units", "mm"),
            constraints=payload.get("constraints") or {},
            tolerances=payload.get("tolerances") or {},
            output_format=payload.get("output_format", "step"),
        )

    def _execute(self, program: str, target: Any) -> Dict[str, Any]:
        """Run (or fetch) the execution result for one program/target pair."""
        key = self._cache_key(program, str(target))
        with self._lock:
            cached = self._results.get(key)
            if cached is not None:
                return cached

            task = self._task_from_target(target)
            run_dir = self.run_root / task.task_id / key[:12]
            result = execute_program(
                program,
                task=task,
                workdir=run_dir,
                timeout_s=self.timeout_s,
                verify_roundtrip=self.verify_roundtrip,
            )
            self._results[key] = result
            return result

    def answer_is_correct(self, predicted: str, ground_truth: str) -> bool:
        """True only when the program executed *and* the geometry matched."""
        try:
            result = self._execute(predicted, ground_truth)
        except Exception as exc:  # noqa: BLE001 - one bad sample must not stop evaluation
            key = self._cache_key(str(predicted), str(ground_truth))
            self._errors[key] = f"{type(exc).__name__}: {exc}"
            print(f"CAD grading error: {self._errors[key]}")
            return False

        if self.grading_mode == "execution":
            # Ablation A4: geometry checks only produce evidence, not the verdict.
            return result["status"] == "success"
        return result["status"] == "success" and result["constraints"]["passed"] is True

    def evaluate_accuracy(self, out: List[str], target: List[str]) -> float:
        """Accuracy over cached executions (no CAD program is run twice)."""
        if len(out) != len(target):
            raise ValueError("Predictions and ground truths must have same length")
        if not out:
            return 0.0

        correct = sum(
            1 for predicted, truth in zip(out, target)
            if self.answer_is_correct(predicted, truth)
        )
        return correct / len(out)

    # ------------------------------------------------------------------
    # 3. reporting helpers (used by run.py and Phase 4 reflection)
    # ------------------------------------------------------------------
    def build_environment_feedback(
        self,
        *,
        question: str,
        prediction: str,
        target: str,
        is_correct: bool,
    ) -> str:
        """Geometry evidence brief handed to the Reflector (Phase 4 hook).

        Uses the cached execution for ``(prediction, target)``; the CAD kernel is
        never run twice for the same program within one training step.

        In ``text`` feedback mode (baseline B3) the official ACE sentence is
        returned instead, so the only difference to B4 is the presence of
        geometry evidence.
        """
        verdict = "correct" if is_correct else "incorrect"

        if self.feedback_mode == "text":
            return (
                "Predicted answer matches ground truth"
                if is_correct
                else "Predicted answer does not match ground truth"
            )

        result = self.evidence_for(prediction, target)

        if result is None:
            return json.dumps(
                {
                    "verdict": verdict,
                    "note": "no CAD execution evidence available for this prediction",
                    "evidence_refs": ["verdict"],
                },
                ensure_ascii=False,
                indent=2,
            )

        brief = build_reflection_brief(result["report"], task=self._task_from_target(target))
        brief["verdict"] = verdict
        refs = brief.setdefault("evidence_refs", [])
        if "verdict" not in refs:
            refs.append("verdict")
        return json.dumps(brief, ensure_ascii=False, indent=2)

    def evidence_for(self, predicted: str, target: str) -> Optional[Dict[str, Any]]:
        """Execution result for a (program, target) pair, if it has been run."""
        cached = self._results.get(self._cache_key(predicted, target))
        if cached is None:
            cached = self._results.get(self._cache_key(predicted, str(target)))
        return cached

    def stats(self) -> Dict[str, Any]:
        """Aggregate execution/failure statistics over all runs."""
        with self._lock:
            results = list(self._results.values())

        by_status: Dict[str, int] = {}
        by_failure: Dict[str, int] = {}
        passed = 0
        for result in results:
            status = result["status"]
            by_status[status] = by_status.get(status, 0) + 1
            failure = result.get("failure_type")
            if failure:
                by_failure[failure] = by_failure.get(failure, 0) + 1
            if status == "success" and result["constraints"]["passed"] is True:
                passed += 1

        return {
            "task_name": self.task_name,
            "executions": len(results),
            "graded_correct": passed,
            "by_status": by_status,
            "by_failure_type": by_failure,
            "errors": dict(self._errors),
        }

    def write_summary(self, path: Any) -> Path:
        """Write the aggregate statistics plus one record per execution."""
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        with self._lock:
            records = [
                {
                    "status": result["status"],
                    "failure_type": result["failure_type"],
                    "constraints_passed": result["constraints"]["passed"],
                    "failed_checks": result["constraints"]["failed_checks"],
                    "task_id": result["report"]["task_id"],
                    "workdir": result["workdir"],
                    "program_sha256": hashlib.sha256(
                        Path(result["program_path"]).read_bytes()
                    ).hexdigest(),
                }
                for result in self._results.values()
            ]
        payload = {"stats": self.stats(), "executions": records}
        target.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        return target

    def make_run_root(self, base: Any, prefix: str) -> Path:
        """Create a per-run root directory (wraps ``cadkit.executor.make_run_dir``)."""
        return make_run_dir(base, prefix=prefix)
