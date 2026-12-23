"""CAD playbook layer: sidecar metadata, parameterisation checks, curation passes.

The official playbook is a flat text file whose lines look like::

    [cfs-00003] helpful=2 harmful=0 :: Prefer extrude(both=True) for through cuts

That format is parsed by ``playbook_utils.parse_playbook_line`` and re-written by
``update_bullet_counts``/``apply_curator_operations``, so it must not change.
Structured knowledge (applicability, evidence, status, parameterisation) lives
in a **sidecar** JSONL keyed by bullet id, which is exactly the "compatible
extension / bypass metadata" strategy from the research plan (§5, Phase 5).

Responsibilities:
    * ``CAD_SECTIONS``           - the nine CAD sections and their bullet-id slugs
    * ``initial_playbook_text``  - template for a fresh CAD playbook
    * ``detect_task_specific_numbers`` / ``is_parametric``
                                 - flag entries that memorise one task's numbers
    * ``PlaybookStore``          - sidecar I/O, dedup, promotion, retirement,
                                   pruning and a quality report
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from playbook_utils import parse_playbook_line
from utils import get_section_slug

from .noise_filter import (
    MAX_RULE_CHARS,
    MAX_RULE_SENTENCES,
    classify_playbook_noise,
    compact_rule_text,
)

__all__ = [
    "CAD_SECTIONS",
    "DEFAULT_MAX_ENTRIES_PER_SECTION",
    "DEFAULT_DEDUP_THRESHOLD",
    "PlaybookStore",
    "initial_playbook_text",
    "parse_entries",
    "remove_entries",
    "replace_entry_content",
    "numbers_in",
    "detect_task_specific_numbers",
    "is_parametric",
    "has_parameter_word",
    "jaccard",
    "normalize_tokens",
    "section_slug",
]

#: CAD sections -> the bullet-id slug produced by ``utils.get_section_slug``.
#: Slugs must be at least three lowercase letters, otherwise
#: ``Generator._extract_bullet_ids_regex`` cannot see the bullets.
CAD_SECTIONS: Dict[str, str] = {
    "CAD_DESIGN_RULES": "cdr",
    "CAD_MODELING_RECIPES": "cmr",
    "CAD_FEATURE_STRATEGIES": "cfs",
    "CAD_SELECTION_STRATEGIES": "css",
    "CAD_FAILURE_PATTERNS": "cfp",
    "CAD_RECOVERY_STRATEGIES": "crs",
    "CAD_KERNEL_KNOWLEDGE": "ckk",
    "CAD_VALIDATION_RULES": "cvr",
    "CAD_CASE_MEMORY": "ccm",
}

DEFAULT_MAX_ENTRIES_PER_SECTION = 40
DEFAULT_DEDUP_THRESHOLD = 0.85
DEFAULT_MIN_TASK_IDS_FOR_STABLE = 2
DEFAULT_RETIREMENT_MARGIN = 2
#: Numbers at or below this magnitude are treated as generic counts, not
#: task-specific dimensions (e.g. "2 walls", "4 vertical edges").
IGNORE_SMALL_NUMBERS = 2.0

_NUMBER_RE = re.compile(r"-?\d+(?:\.\d+)?")
_WORD_RE = re.compile(r"[a-z0-9_]+")
_PARAMETER_WORDS = (
    "radius",
    "diameter",
    "thickness",
    "width",
    "length",
    "height",
    "area",
    "volume",
    "x*y*z",
)


# ---------------------------------------------------------------------------
# sections & template
# ---------------------------------------------------------------------------
def section_slug(section_name: str) -> str:
    """Slug ACE would assign to a section header."""
    normalized = section_name.strip().lower().replace(" ", "_").replace("&", "and")
    return get_section_slug(normalized)


def initial_playbook_text(sections: Sequence[str] = tuple(CAD_SECTIONS)) -> str:
    """Build an empty playbook containing the given sections."""
    return "\n\n".join(f"## {name}" for name in sections) + "\n"


# ---------------------------------------------------------------------------
# parsing
# ---------------------------------------------------------------------------
def parse_entries(playbook_text: str) -> List[Dict[str, Any]]:
    """Parse playbook lines into ordered entries carrying their section."""
    entries: List[Dict[str, Any]] = []
    section = "UNSECTED"
    for line in playbook_text.splitlines():
        stripped = line.strip()
        if stripped.startswith("##"):
            section = stripped[2:].strip()
            continue
        parsed = parse_playbook_line(line)
        if not parsed:
            continue
        entries.append(
            {
                "id": parsed["id"],
                "helpful": parsed["helpful"],
                "harmful": parsed["harmful"],
                "content": parsed["content"],
                "section": section,
            }
        )
    return entries


def remove_entries(playbook_text: str, ids: Iterable[str]) -> Tuple[str, List[str]]:
    """Delete bullet lines by id, preserving section headers and blank lines."""
    drop = set(ids)
    if not drop:
        return playbook_text, []

    kept: List[str] = []
    removed: List[str] = []
    for line in playbook_text.splitlines():
        parsed = parse_playbook_line(line)
        if parsed and parsed["id"] in drop:
            removed.append(parsed["id"])
            continue
        kept.append(line)
    return "\n".join(kept), removed


def replace_entry_content(playbook_text: str, bullet_id: str, new_content: str) -> str:
    """Replace the text content of one bullet while preserving id and counters."""
    lines: List[str] = []
    for line in playbook_text.splitlines():
        parsed = parse_playbook_line(line)
        if parsed and parsed["id"] == bullet_id:
            lines.append(
                f"[{parsed['id']}] helpful={parsed['helpful']} harmful={parsed['harmful']} :: {new_content}"
            )
        else:
            lines.append(line)
    return "\n".join(lines) + ("\n" if playbook_text.endswith("\n") else "")


# ---------------------------------------------------------------------------
# parameterisation
# ---------------------------------------------------------------------------
def numbers_in(text: Any) -> List[float]:
    """All numbers appearing in ``text`` (ints and decimals, signs preserved)."""
    if not isinstance(text, str):
        return []
    return [float(match) for match in _NUMBER_RE.findall(text)]


def detect_task_specific_numbers(
    content: str,
    task_numbers: Iterable[float],
    *,
    ignore_small: float = IGNORE_SMALL_NUMBERS,
) -> List[float]:
    """Numbers in ``content`` that also appear in the current task.

    These are the memorised constants: they only make sense for one task and
    must not become a general rule.
    """
    specific: List[float] = []
    task_values = [float(value) for value in task_numbers if abs(float(value)) > ignore_small]
    for number in numbers_in(content):
        if abs(number) <= ignore_small:
            continue
        for value in task_values:
            if abs(number - value) <= max(1e-9, abs(value) * 1e-6):
                specific.append(number)
                break
    return specific


def has_parameter_word(content: str) -> bool:
    """True when the content uses parameterised phrasing instead of literals."""
    lowered = content.lower()
    return any(word in lowered for word in _PARAMETER_WORDS)


def is_parametric(content: str, task_numbers: Iterable[float]) -> bool:
    """A rule is parametric when it contains no task-specific constant."""
    return not detect_task_specific_numbers(content, task_numbers)


# ---------------------------------------------------------------------------
# similarity
# ---------------------------------------------------------------------------
def normalize_tokens(text: str) -> Set[str]:
    return set(_WORD_RE.findall(text.lower()))


def jaccard(left: Set[str], right: Set[str]) -> float:
    if not left or not right:
        return 0.0
    return len(left & right) / len(left | right)


# ---------------------------------------------------------------------------
# store
# ---------------------------------------------------------------------------
class PlaybookStore:
    """Owns the sidecar metadata and the deterministic curation passes."""

    def __init__(
        self,
        meta_path: Any,
        audit_path: Any = None,
        *,
        max_entries_per_section: int = DEFAULT_MAX_ENTRIES_PER_SECTION,
        dedup_threshold: float = DEFAULT_DEDUP_THRESHOLD,
        min_task_ids_for_stable: int = DEFAULT_MIN_TASK_IDS_FOR_STABLE,
        retirement_margin: int = DEFAULT_RETIREMENT_MARGIN,
        ablate_applicability: bool = False,
        ablate_curation_passes: bool = False,
        filter_noise: bool = True,
        enforce_concise: bool = True,
        max_rule_chars: int = MAX_RULE_CHARS,
        max_rule_sentences: int = MAX_RULE_SENTENCES,
    ):
        self.meta_path = Path(meta_path)
        self.audit_path = Path(audit_path) if audit_path is not None else None
        self.max_entries_per_section = max_entries_per_section
        self.dedup_threshold = dedup_threshold
        self.min_task_ids_for_stable = min_task_ids_for_stable
        self.retirement_margin = retirement_margin
        # Ablation switches (Phase 7B): keep storage, disable one mechanism.
        self.ablate_applicability = ablate_applicability
        self.ablate_curation_passes = ablate_curation_passes
        self.filter_noise = filter_noise
        self.enforce_concise = enforce_concise
        self.max_rule_chars = max_rule_chars
        self.max_rule_sentences = max_rule_sentences

    # -- sidecar I/O --------------------------------------------------------
    def load_meta(self) -> Dict[str, Dict[str, Any]]:
        if not self.meta_path.exists():
            return {}
        meta: Dict[str, Dict[str, Any]] = {}
        for line in self.meta_path.read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(record, dict) and record.get("id"):
                meta[record["id"]] = record
        return meta

    def save_meta(self, meta: Dict[str, Dict[str, Any]]) -> None:
        self.meta_path.parent.mkdir(parents=True, exist_ok=True)
        lines = [
            json.dumps(meta[key], ensure_ascii=False, sort_keys=True)
            for key in sorted(meta)
        ]
        self.meta_path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")

    def _audit(self, **record: Any) -> None:
        if self.audit_path is None:
            return
        self.audit_path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.audit_path, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")

    # -- curation passes ----------------------------------------------------
    def apply_curator_output(
        self,
        *,
        playbook_before: str,
        playbook_after: str,
        operations: List[Dict[str, Any]],
        task_context: Any = None,
        step: int = 0,
    ) -> Tuple[str, Dict[str, Any]]:
        """Attach metadata to newly added bullets, then dedup/promote/prune.

        Returns the (possibly rewritten) playbook text and a summary of actions.
        """
        task_id, task_numbers = self._task_facts(task_context)
        before_ids = {entry["id"] for entry in parse_entries(playbook_before)}
        after_entries = parse_entries(playbook_after)
        new_entries = [entry for entry in after_entries if entry["id"] not in before_ids]
        add_operations = [op for op in operations if isinstance(op, dict) and op.get("type") == "ADD"]

        meta = self.load_meta()
        summary: Dict[str, Any] = {
            "added": [],
            "deduped": [],
            "promoted": [],
            "retired": [],
            "pruned": [],
            "skipped": [],
            "rejected_noise": [],
            "compacted": [],
        }

        accepted: List[Dict[str, Any]] = []
        drop_ids: List[str] = []
        replacements: List[Tuple[str, str]] = []

        # ``apply_curator_operations`` appends bullets section by section, so the
        # text order of new bullets is not the operation order. Pair by content.
        for entry, operation in _pair_operations(new_entries, add_operations):
            content = entry["content"]
            section = entry["section"]
            operation_meta = (
                operation.get("meta") if isinstance((operation or {}).get("meta"), dict) else {}
            )

            if operation is None:
                # A new bullet that no ADD operation produced: leave it in the
                # playbook but untracked, so the drift shows up in the report.
                summary["skipped"].append(
                    {"id": entry["id"], "reason": "no_matching_operation"}
                )
                self._audit(
                    action="skip",
                    step=step,
                    bullet_id=entry["id"],
                    reason="no_matching_operation",
                )
                continue

            if self.filter_noise:
                noise_cat = classify_playbook_noise(content)
                if noise_cat is not None:
                    drop_ids.append(entry["id"])
                    summary["rejected_noise"].append({"id": entry["id"], "reason": noise_cat})
                    self._audit(
                        action="reject_noise",
                        step=step,
                        bullet_id=entry["id"],
                        section=section,
                        reason=noise_cat,
                        task_id=task_id,
                    )
                    continue

            if self.enforce_concise:
                compacted, changed = compact_rule_text(
                    content,
                    max_sentences=self.max_rule_sentences,
                    max_chars=self.max_rule_chars,
                )
                if changed:
                    replacements.append((entry["id"], compacted))
                    summary["compacted"].append(
                        {
                            "id": entry["id"],
                            "chars_before": len(content),
                            "chars_after": len(compacted),
                        }
                    )
                    self._audit(
                        action="compact",
                        step=step,
                        bullet_id=entry["id"],
                        section=section,
                        chars_before=len(content),
                        chars_after=len(compacted),
                        task_id=task_id,
                    )
                    content = compacted
                    entry = {**entry, "content": compacted}

            existing = [
                item
                for item in list(parse_entries(playbook_before)) + accepted
                if item["section"] == section
            ]
            duplicate_of = (
                None if self.ablate_curation_passes else self._find_duplicate(content, existing)
            )

            if duplicate_of is not None:
                self._merge_evidence(
                    meta,
                    duplicate_of,
                    task_id=task_id,
                    refs=operation_meta.get("evidence_refs"),
                    confidence=operation_meta.get("confidence"),
                )
                drop_ids.append(entry["id"])
                summary["deduped"].append({"id": entry["id"], "duplicate_of": duplicate_of})
                self._audit(
                    action="dedup",
                    step=step,
                    bullet_id=entry["id"],
                    duplicate_of=duplicate_of,
                    task_id=task_id,
                )
                continue

            specific = detect_task_specific_numbers(content, task_numbers)
            record = {
                "id": entry["id"],
                "section": section,
                "type": operation_meta.get("type") or f"cad_{section.lower()}",
                "applicability": operation_meta.get("applicability") or {},
                "evidence": {
                    "task_ids": [task_id] if task_id else [],
                    "refs": list(operation_meta.get("evidence_refs") or []),
                    "result": "verified_by_kernel",
                },
                "confidence": _clamp(operation_meta.get("confidence")),
                "status": "candidate",
                "parametric": not specific,
                "task_specific_numbers": specific,
                "has_parameter_word": has_parameter_word(content),
                "created_step": step,
                "version": 1,
            }
            if self.ablate_applicability:
                record["applicability"] = {}
            meta[entry["id"]] = record
            accepted.append(entry)
            summary["added"].append(entry["id"])
            self._audit(
                action="add",
                step=step,
                bullet_id=entry["id"],
                section=section,
                parametric=record["parametric"],
                task_id=task_id,
            )

        text = playbook_after
        for bullet_id, new_content in replacements:
            text = replace_entry_content(text, bullet_id, new_content)
        if drop_ids:
            text, _ = remove_entries(text, drop_ids)

        if not self.ablate_curation_passes:
            text = self._promote(text, meta, summary, step)
            text = self._retire(text, meta, summary, step)
            text = self._prune(text, meta, summary, step)

        self.save_meta(meta)
        return text, summary

    # -- individual passes --------------------------------------------------
    def _find_duplicate(
        self,
        content: str,
        existing_entries: Sequence[Dict[str, Any]],
    ) -> Optional[str]:
        tokens = normalize_tokens(content)
        normalized = " ".join(sorted(tokens))
        for entry in existing_entries:
            other_tokens = normalize_tokens(entry["content"])
            if len(tokens) < 5 or len(other_tokens) < 5:
                if " ".join(sorted(other_tokens)) == normalized:
                    return entry["id"]
                continue
            if jaccard(tokens, other_tokens) >= self.dedup_threshold:
                return entry["id"]
        return None

    def _merge_evidence(
        self,
        meta: Dict[str, Dict[str, Any]],
        bullet_id: str,
        *,
        task_id: Optional[str],
        refs: Optional[Iterable[str]],
        confidence: Any,
    ) -> None:
        record = meta.setdefault(
            bullet_id,
            {
                "id": bullet_id,
                "section": None,
                "type": "cad_unknown",
                "applicability": {},
                "evidence": {"task_ids": [], "refs": [], "result": "verified_by_kernel"},
                "confidence": _clamp(confidence),
                "status": "candidate",
                "parametric": True,
                "task_specific_numbers": [],
                "has_parameter_word": False,
                "created_step": 0,
                "version": 1,
            },
        )
        task_ids = record.setdefault("evidence", {}).setdefault("task_ids", [])
        if task_id and task_id not in task_ids:
            task_ids.append(task_id)
        refs_list = record["evidence"].setdefault("refs", [])
        for ref in refs or []:
            if ref not in refs_list:
                refs_list.append(ref)
        if confidence is not None:
            record["confidence"] = max(float(record.get("confidence", 0.0)), _clamp(confidence))
        record["version"] = int(record.get("version", 1)) + 1

    def _promote(
        self,
        text: str,
        meta: Dict[str, Dict[str, Any]],
        summary: Dict[str, Any],
        step: int,
    ) -> str:
        present = {entry["id"] for entry in parse_entries(text)}
        for bullet_id, record in meta.items():
            if bullet_id not in present or record.get("status") == "stable":
                continue
            task_ids = record.get("evidence", {}).get("task_ids", [])
            if len(set(task_ids)) >= self.min_task_ids_for_stable:
                record["status"] = "stable"
                summary["promoted"].append(bullet_id)
                self._audit(action="promote", step=step, bullet_id=bullet_id, task_ids=task_ids)
        return text

    def _retire(
        self,
        text: str,
        meta: Dict[str, Dict[str, Any]],
        summary: Dict[str, Any],
        step: int,
    ) -> str:
        drop: List[str] = []
        for entry in parse_entries(text):
            if entry["harmful"] >= entry["helpful"] + self.retirement_margin and entry["harmful"] > 0:
                drop.append(entry["id"])
                record = meta.setdefault(entry["id"], {"id": entry["id"]})
                record["status"] = "retired"
                summary["retired"].append(entry["id"])
                self._audit(
                    action="retire",
                    step=step,
                    bullet_id=entry["id"],
                    helpful=entry["helpful"],
                    harmful=entry["harmful"],
                )
        if not drop:
            return text
        new_text, _ = remove_entries(text, drop)
        return new_text

    def _prune(
        self,
        text: str,
        meta: Dict[str, Dict[str, Any]],
        summary: Dict[str, Any],
        step: int,
    ) -> str:
        entries = parse_entries(text)
        by_section: Dict[str, List[Dict[str, Any]]] = {}
        for entry in entries:
            by_section.setdefault(entry["section"], []).append(entry)

        drop: List[str] = []
        for section, items in by_section.items():
            overflow = len(items) - self.max_entries_per_section
            if overflow <= 0:
                continue
            candidates = [
                item
                for item in items
                if meta.get(item["id"], {}).get("status") != "stable"
            ]
            if not candidates:
                summary["skipped"].append({"section": section, "reason": "all_entries_stable"})
                continue
            candidates.sort(
                key=lambda item: (
                    item["helpful"] - item["harmful"],
                    -int(meta.get(item["id"], {}).get("created_step", 0)),
                )
            )
            for item in candidates[:overflow]:
                drop.append(item["id"])
                record = meta.setdefault(item["id"], {"id": item["id"]})
                record["status"] = "retired"
                summary["pruned"].append(item["id"])
                self._audit(
                    action="prune",
                    step=step,
                    bullet_id=item["id"],
                    section=section,
                    reason="section_capacity",
                )
        if not drop:
            return text
        new_text, _ = remove_entries(text, drop)
        return new_text

    # -- context helpers ----------------------------------------------------
    @staticmethod
    def _task_facts(task_context: Any) -> Tuple[Optional[str], List[float]]:
        """Extract the task id and the numbers that belong to this task."""
        if isinstance(task_context, dict):
            text = json.dumps(task_context, ensure_ascii=False, sort_keys=True)
            task_id = task_context.get("task_id")
        elif isinstance(task_context, str):
            text = task_context
            task_id = None
            try:
                parsed = json.loads(task_context)
                if isinstance(parsed, dict):
                    task_id = parsed.get("task_id")
            except (ValueError, TypeError):
                pass
        else:
            return None, []
        return task_id, numbers_in(text)

    # -- reporting ----------------------------------------------------------
    def quality_report(self, playbook_text: str) -> Dict[str, Any]:
        """Summarise the playbook: coverage, parameterisation, evidence, drift."""
        entries = parse_entries(playbook_text)
        meta = self.load_meta()
        ids = [entry["id"] for entry in entries]

        by_section: Dict[str, int] = {}
        by_status: Dict[str, int] = {}
        by_type: Dict[str, int] = {}
        parametric = 0
        tracked = 0
        evidence_covered = 0
        noise_entries = 0
        total_chars = 0
        confidences: List[float] = []

        for entry in entries:
            by_section[entry["section"]] = by_section.get(entry["section"], 0) + 1
            total_chars += len(entry.get("content") or "")
            if classify_playbook_noise(entry.get("content") or "") is not None:
                noise_entries += 1
            record = meta.get(entry["id"], {})
            status = record.get("status", "untracked")
            by_status[status] = by_status.get(status, 0) + 1
            entry_type = record.get("type", "untracked")
            by_type[entry_type] = by_type.get(entry_type, 0) + 1
            if record:
                tracked += 1
            if record.get("parametric") is True:
                parametric += 1
            if record.get("evidence", {}).get("task_ids"):
                evidence_covered += 1
            if isinstance(record.get("confidence"), (int, float)):
                confidences.append(float(record["confidence"]))

        total = len(entries)
        return {
            "entries_total": total,
            "tracked_entries": tracked,
            "by_section": by_section,
            "by_status": by_status,
            "by_type": by_type,
            "parametric_entries": parametric,
            # Rate is computed over *tracked* entries: untracked bullets (e.g. a
            # static baseline playbook) are not measured claims.
            "non_parametric_rate": ((tracked - parametric) / tracked) if tracked else 0.0,
            "evidence_covered": evidence_covered,
            "evidence_coverage_rate": (evidence_covered / total) if total else 0.0,
            "avg_confidence": (sum(confidences) / len(confidences)) if confidences else 0.0,
            "noise_entries": noise_entries,
            "avg_rule_chars": round(total_chars / total, 1) if total else 0.0,
            "orphan_meta_ids": sorted(set(meta) - set(ids)),
            "untracked_bullet_ids": [bullet for bullet in ids if bullet not in meta],
        }


def _clamp(value: Any) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.5
    return round(min(max(number, 0.0), 1.0), 3)


def _pair_operations(
    new_entries: Sequence[Dict[str, Any]],
    add_operations: Sequence[Dict[str, Any]],
) -> List[Tuple[Dict[str, Any], Optional[Dict[str, Any]]]]:
    """Pair new playbook bullets with the ADD operations that produced them.

    ``apply_curator_operations`` writes bullets grouped by section, so operation
    order and text order can differ. Match on exact content first, then on the
    normalised token set, and fall back to "no operation" (metadata still gets
    the defaults) rather than silently attaching the wrong meta.
    """
    remaining = list(add_operations)
    pairs: List[Tuple[Dict[str, Any], Optional[Dict[str, Any]]]] = []

    for entry in new_entries:
        content = entry["content"].strip()
        match = next(
            (op for op in remaining if str(op.get("content", "")).strip() == content),
            None,
        )
        if match is None:
            entry_tokens = normalize_tokens(content)
            match = next(
                (
                    op
                    for op in remaining
                    if normalize_tokens(str(op.get("content", ""))) == entry_tokens
                ),
                None,
            )
        if match is not None:
            remaining.remove(match)
        pairs.append((entry, match))

    return pairs
