"""CAD Curator: official Delta updates + CAD sidecar metadata and cleanup.

``ace.ace.ACE`` only needs an object that behaves like ``Curator.curate``, so
this wraps the stock Curator instead of editing it: the LLM call, JSON parsing,
validation and ``apply_curator_operations`` all stay official. After the
operations have been applied we

* write structured metadata for each newly added bullet (sidecar JSONL),
* drop near-duplicate additions (Jaccard on normalised tokens),
* promote candidates to ``stable`` once two different tasks confirm them,
* retire bullets whose harmful count dominates,
* prune sections that exceed their capacity,
* append an audit trail so every automated deletion is explainable.
"""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from ace.core import Curator

from .playbook import PlaybookStore

__all__ = ["CadCurator"]


class CadCurator(Curator):
    """Curator wrapper that maintains the CAD playbook sidecar."""

    def __init__(self, *args, store: Optional[PlaybookStore] = None, **kwargs):
        super().__init__(*args, **kwargs)
        self.store = store
        self._summaries: Dict[str, Dict[str, Any]] = {}
        self._lock = threading.Lock()

    def curate(
        self,
        current_playbook: str,
        recent_reflection: str,
        question_context: str,
        current_step: int,
        total_samples: int,
        token_budget: int,
        playbook_stats: Dict[str, Any],
        use_ground_truth: bool = True,
        use_json_mode: bool = False,
        call_id: str = "curate",
        log_dir: Optional[str] = None,
        next_global_id: int = 1,
    ) -> Tuple[str, int, Any, Dict[str, Any]]:
        if isinstance(recent_reflection, str) and recent_reflection.strip().startswith("{"):
            try:
                ref_obj = json.loads(recent_reflection)
            except (ValueError, TypeError):
                ref_obj = None
            if isinstance(ref_obj, dict) and ref_obj.get("skip_curation") is True:
                return (
                    current_playbook,
                    next_global_id,
                    [],
                    {
                        "skipped": "harness_noise",
                        "reason": ref_obj.get("skip_curation_reason"),
                    },
                )

        playbook_after, next_global_id, operations, call_info = super().curate(
            current_playbook=current_playbook,
            recent_reflection=recent_reflection,
            question_context=question_context,
            current_step=current_step,
            total_samples=total_samples,
            token_budget=token_budget,
            playbook_stats=playbook_stats,
            use_ground_truth=use_ground_truth,
            use_json_mode=use_json_mode,
            call_id=call_id,
            log_dir=log_dir,
            next_global_id=next_global_id,
        )

        if self.store is None or not operations:
            return playbook_after, next_global_id, operations, call_info

        try:
            final_text, summary = self.store.apply_curator_output(
                playbook_before=current_playbook,
                playbook_after=playbook_after,
                operations=operations,
                task_context=question_context,
                step=current_step,
            )
        except Exception as exc:  # noqa: BLE001 - never lose an official curation pass
            print(f"Warning: CAD playbook post-processing failed: {type(exc).__name__}: {exc}")
            return playbook_after, next_global_id, operations, call_info

        with self._lock:
            self._summaries[str(call_id)] = summary
        return final_text, next_global_id, operations, call_info

    # -- reporting ----------------------------------------------------------
    def summary_for(self, call_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            return self._summaries.get(str(call_id))

    def curation_stats(self) -> Dict[str, Any]:
        with self._lock:
            summaries = list(self._summaries.values())

        def _count(key: str) -> int:
            return sum(len(summary.get(key, [])) for summary in summaries)

        return {
            "curation_calls": len(summaries),
            "added": _count("added"),
            "deduped": _count("deduped"),
            "promoted": _count("promoted"),
            "retired": _count("retired"),
            "pruned": _count("pruned"),
            "skipped_sections": _count("skipped"),
            "rejected_noise": _count("rejected_noise"),
            "compacted": _count("compacted"),
        }

    def quality_report(self, playbook_text: str) -> Dict[str, Any]:
        if self.store is None:
            return {}
        report = self.store.quality_report(playbook_text)
        report.update(self.curation_stats())
        report["meta_path"] = str(self.store.meta_path)
        report["audit_path"] = str(self.store.audit_path) if self.store.audit_path else None
        return report


def make_store(base_dir: Any, **kwargs: Any) -> PlaybookStore:
    """Create the store used by a run (sidecar + audit next to the results).

    Extra keyword arguments are forwarded to ``PlaybookStore`` (used by the
    ablation switches).
    """
    base = Path(base_dir)
    return PlaybookStore(
        meta_path=base / "playbook_meta.jsonl",
        audit_path=base / "playbook_audit.jsonl",
        **kwargs,
    )
