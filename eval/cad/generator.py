"""CAD Generator wrapper with Always-On + Top-K Playbook retrieval."""

from __future__ import annotations

import threading
from typing import Any, Callable, Dict, List, Optional, Tuple

from ace.core import Generator

from .retriever import PlaybookRetriever

__all__ = ["CadGenerator"]


class CadGenerator(Generator):
    """Generator that retrieves a concise, task-relevant playbook subset per call."""

    def __init__(
        self,
        *args,
        retriever: Optional[PlaybookRetriever] = None,
        meta_loader: Optional[Callable[[], Dict[str, Dict[str, Any]]]] = None,
        **kwargs,
    ):
        super().__init__(*args, **kwargs)
        self.retriever = retriever
        self.meta_loader = meta_loader
        self._retrievals: Dict[str, Dict[str, Any]] = {}
        self._lock = threading.Lock()

    def generate(
        self,
        question: str,
        playbook: str,
        context: str = "",
        reflection: str = "(empty)",
        use_json_mode: bool = False,
        call_id: str = "gen",
        log_dir: Optional[str] = None,
    ) -> Tuple[str, List[str], Dict[str, Any]]:
        selected_playbook = playbook
        if self.retriever is not None and (playbook or "").strip():
            meta = None
            if self.meta_loader is not None:
                try:
                    meta = self.meta_loader()
                except Exception:  # noqa: BLE001 - retrieval degrades gracefully without meta
                    meta = None
            selected_playbook, report = self.retriever.select(
                playbook,
                question=question,
                context=context,
                meta=meta,
            )
            with self._lock:
                self._retrievals[str(call_id)] = report

        return super().generate(
            question=question,
            playbook=selected_playbook,
            context=context,
            reflection=reflection,
            use_json_mode=use_json_mode,
            call_id=call_id,
            log_dir=log_dir,
        )

    def retrieval_for(self, call_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            return self._retrievals.get(str(call_id))

    def retrieval_stats(self) -> Dict[str, Any]:
        with self._lock:
            items = list(self._retrievals.values())
        if not items:
            return {"retrieval_calls": 0}
        n = len(items)
        return {
            "retrieval_calls": n,
            "avg_total_entries": round(sum(i["total_entries"] for i in items) / n, 2),
            "avg_selected_entries": round(sum(i["selected_count"] for i in items) / n, 2),
            "avg_dropped_noise": round(sum(i["dropped_noise_count"] for i in items) / n, 2),
            "avg_tokens_before": round(sum(i["approx_tokens_before"] for i in items) / n, 1),
            "avg_tokens_after": round(sum(i["approx_tokens_after"] for i in items) / n, 1),
        }
