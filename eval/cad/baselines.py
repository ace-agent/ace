"""Baseline agents for the B0-B2 control groups (Phase 6).

B0/B1/B2 must not reflect or update the playbook, but ACE's training loop always
calls ``reflector.reflect`` and, every ``curator_frequency`` steps,
``curator.curate``. Instead of special-casing the loop, we inject agents that
answer with "nothing": the official pipeline then runs unchanged, which keeps the
comparison fair (same number of generations, same execution budget).

Both classes are duck-typed to the parts of the interface ACE uses; they do not
subclass the real agents, so they can never make a network call.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

__all__ = ["NoOpReflector", "NoOpCurator", "EMPTY_REFLECTION"]

EMPTY_REFLECTION = "(empty)"


class NoOpReflector:
    """Returns an empty reflection and never tags bullets."""

    model = "noop-reflector"

    def __init__(self, *args, **kwargs):
        self.calls = 0

    def reflect(
        self,
        question: str = "",
        reasoning_trace: str = "",
        predicted_answer: str = "",
        ground_truth: Optional[str] = None,
        environment_feedback: str = "",
        bullets_used: str = "",
        use_ground_truth: bool = True,
        use_json_mode: bool = False,
        call_id: str = "reflect",
        log_dir: Optional[str] = None,
    ) -> Tuple[str, List[Dict[str, str]], Dict[str, Any]]:
        self.calls += 1
        return EMPTY_REFLECTION, [], {"role": "reflector", "call_id": call_id, "skipped": True}

    def reflection_stats(self) -> Dict[str, Any]:
        return {
            "reflections": 0,
            "dropped_items": 0,
            "lessons": 0,
            "observations": 0,
            "evidence_available": 0,
            "skipped_calls": self.calls,
        }


class NoOpCurator:
    """Returns the playbook untouched and never calls the API."""

    model = "noop-curator"

    def __init__(self, *args, **kwargs):
        self.calls = 0

    def curate(
        self,
        current_playbook: str,
        recent_reflection: str = "",
        question_context: str = "",
        current_step: int = 0,
        total_samples: int = 0,
        token_budget: int = 0,
        playbook_stats: Optional[Dict[str, Any]] = None,
        use_ground_truth: bool = True,
        use_json_mode: bool = False,
        call_id: str = "curate",
        log_dir: Optional[str] = None,
        next_global_id: int = 1,
    ) -> Tuple[str, int, List[Dict[str, Any]], Dict[str, Any]]:
        self.calls += 1
        return current_playbook, next_global_id, [], {
            "role": "curator",
            "call_id": call_id,
            "skipped": True,
        }

    def quality_report(self, playbook_text: str) -> Dict[str, Any]:
        return {
            "entries_total": 0,
            "by_section": {},
            "by_status": {},
            "by_type": {},
            "parametric_entries": 0,
            "non_parametric_rate": 0.0,
            "evidence_covered": 0,
            "evidence_coverage_rate": 0.0,
            "avg_confidence": 0.0,
            "orphan_meta_ids": [],
            "untracked_bullet_ids": [],
            "curation_calls": 0,
            "skipped_curation_calls": self.calls,
        }

    def curation_stats(self) -> Dict[str, Any]:
        return {"curation_calls": 0, "skipped_curation_calls": self.calls}
