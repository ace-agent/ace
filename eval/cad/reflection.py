"""Evidence-grounded reflection for CAD (Phase 4).

Two responsibilities:

1. **Validate** the Reflector's JSON against the geometry brief: every
   observation must cite an ``evidence_ref`` that exists in the brief, every
   lesson must carry applicability plus at least one valid ref, and delta
   sections must be ones the playbook actually has. Invalid items are dropped
   (and counted) instead of silently entering the context.
2. **Wrap** the stock Reflector so ACE receives the cleaned reflection text
   while the official ``bullet_tags`` extraction keeps working unchanged.
"""

from __future__ import annotations

import json
import threading
from typing import Any, Dict, List, Optional, Tuple

from ace.core import Reflector

from .noise_filter import classify_playbook_noise, is_harness_noise_execution

__all__ = [
    "ALLOWED_SECTIONS",
    "MAX_DELTA_ITEMS",
    "parse_reflection",
    "extract_brief",
    "validate_reflection",
    "render_reflection",
    "CadReflector",
]

#: Sections that exist in the current (official) empty playbook.
ALLOWED_SECTIONS = (
    "strategies_and_insights",
    "formulas_and_calculations",
    "code_snippets_and_templates",
    "common_mistakes_to_avoid",
    "problem_solving_heuristics",
    "context_clues_and_indicators",
    "others",
)

MAX_DELTA_ITEMS = 2
VALID_TAGS = ("helpful", "harmful", "neutral")


# ---------------------------------------------------------------------------
# parsing
# ---------------------------------------------------------------------------
def _extract_json_object(text: str) -> Optional[Dict[str, Any]]:
    """Return the first balanced JSON object in ``text`` (tolerant of prose)."""
    if not isinstance(text, str):
        return None
    try:
        parsed = json.loads(text.strip())
        return parsed if isinstance(parsed, dict) else None
    except (json.JSONDecodeError, AttributeError):
        pass

    start = text.find("{")
    while start != -1:
        depth = 0
        in_string = False
        escaped = False
        for index in range(start, len(text)):
            char = text[index]
            if in_string:
                if escaped:
                    escaped = False
                elif char == "\\":
                    escaped = True
                elif char == '"':
                    in_string = False
                continue
            if char == '"':
                in_string = True
            elif char == "{":
                depth += 1
            elif char == "}":
                depth -= 1
                if depth == 0:
                    try:
                        parsed = json.loads(text[start:index + 1])
                    except json.JSONDecodeError:
                        break
                    if isinstance(parsed, dict):
                        return parsed
                    break
        start = text.find("{", start + 1)
    return None


def parse_reflection(response: str) -> Optional[Dict[str, Any]]:
    """Parse a Reflector response into a dict, or ``None`` when unusable."""
    return _extract_json_object(response)


def extract_brief(environment_feedback: Any) -> Optional[Dict[str, Any]]:
    """Parse the geometry brief from ``environment_feedback`` (None if absent)."""
    if isinstance(environment_feedback, dict):
        return environment_feedback
    if not isinstance(environment_feedback, str):
        return None
    brief = _extract_json_object(environment_feedback)
    if not brief or "evidence_refs" not in brief:
        return None
    return brief


# ---------------------------------------------------------------------------
# validation
# ---------------------------------------------------------------------------
def validate_reflection(
    reflection: Dict[str, Any],
    brief: Optional[Dict[str, Any]],
    *,
    filter_noise: bool = True,
) -> Dict[str, Any]:
    """Filter a reflection against the brief and return the accepted items.

    Unknown or missing evidence references cause the item to be dropped, which
    is recorded in ``dropped`` so that "how often did the model hallucinate"
    can be measured per run. When ``filter_noise=True``, harness/emission noise
    executions drop all lessons/deltas and set ``skip_curation=True``.
    """
    refs = set((brief or {}).get("evidence_refs") or [])
    evidence_available = bool(refs)
    dropped: List[Dict[str, str]] = []
    used_refs: List[str] = []

    is_noise_exec = False
    noise_exec_reason: Optional[str] = None
    if filter_noise and brief is not None:
        is_noise_exec, noise_exec_reason = is_harness_noise_execution(brief)

    def _drop(kind: str, reason: str) -> None:
        dropped.append({"kind": kind, "reason": reason})

    # -- observations: facts, must be cited ----------------------------------
    observations: List[Dict[str, Any]] = []
    for item in reflection.get("observations") or []:
        if not isinstance(item, dict):
            _drop("observation", "not an object")
            continue
        statement = str(item.get("statement") or "").strip()
        ref = item.get("evidence_ref")
        if not statement:
            _drop("observation", "empty statement")
            continue
        if evidence_available and ref not in refs:
            _drop("observation", f"unknown evidence_ref {ref!r}")
            continue
        observations.append({"statement": statement, "evidence_ref": ref})
        if ref:
            used_refs.append(ref)

    # -- hypotheses: allowed to be wrong, but must be labelled ---------------
    hypotheses: List[Dict[str, Any]] = []
    for item in reflection.get("hypotheses") or []:
        if not isinstance(item, dict):
            _drop("hypothesis", "not an object")
            continue
        statement = str(item.get("statement") or "").strip()
        if not statement:
            _drop("hypothesis", "empty statement")
            continue
        confidence = _clamp_confidence(item.get("confidence"))
        hypotheses.append({"statement": statement, "confidence": confidence})

    # -- lessons: reusable rules with applicability + evidence ---------------
    lessons: List[Dict[str, Any]] = []
    for item in reflection.get("lessons") or []:
        if not isinstance(item, dict):
            _drop("lesson", "not an object")
            continue
        statement = str(item.get("statement") or "").strip()
        if not statement:
            _drop("lesson", "empty statement")
            continue
        if is_noise_exec:
            _drop("lesson", f"harness_noise_execution: {noise_exec_reason}")
            continue
        if filter_noise:
            noise_cat = classify_playbook_noise(statement)
            if noise_cat is not None:
                _drop("lesson", f"playbook_noise: {noise_cat}")
                continue

        applicability = item.get("applicability")
        if not isinstance(applicability, dict) or not applicability:
            _drop("lesson", "missing applicability")
            continue

        lesson_refs = item.get("evidence_refs")
        if not isinstance(lesson_refs, list) or not lesson_refs:
            _drop("lesson", "missing evidence_refs")
            continue
        if evidence_available:
            bad = [ref for ref in lesson_refs if ref not in refs]
            if bad:
                _drop("lesson", f"unknown evidence_refs {bad}")
                continue

        lessons.append(
            {
                "statement": statement,
                "applicability": applicability,
                "evidence_refs": list(lesson_refs),
                "confidence": _clamp_confidence(item.get("confidence")),
            }
        )
        used_refs.extend(str(ref) for ref in lesson_refs)

    # -- recommended deltas: only sections the playbook has ------------------
    deltas: List[Dict[str, str]] = []
    for item in reflection.get("recommended_delta") or []:
        if not isinstance(item, dict):
            _drop("recommended_delta", "not an object")
            continue
        section = str(item.get("section") or "").strip()
        content = str(item.get("content") or "").strip()
        if section not in ALLOWED_SECTIONS:
            _drop("recommended_delta", f"unknown section {section!r}")
            continue
        if not content:
            _drop("recommended_delta", "empty content")
            continue
        if is_noise_exec:
            _drop("recommended_delta", f"harness_noise_execution: {noise_exec_reason}")
            continue
        if filter_noise:
            noise_cat = classify_playbook_noise(content)
            if noise_cat is not None:
                _drop("recommended_delta", f"playbook_noise: {noise_cat}")
                continue
        deltas.append({"section": section, "content": content})
    if len(deltas) > MAX_DELTA_ITEMS:
        _drop("recommended_delta", f"truncated {len(deltas) - MAX_DELTA_ITEMS} extra item(s)")
        deltas = deltas[:MAX_DELTA_ITEMS]

    # -- bullet tags ---------------------------------------------------------
    bullet_tags: List[Dict[str, str]] = []
    for item in reflection.get("bullet_tags") or []:
        if not isinstance(item, dict):
            _drop("bullet_tags", "not an object")
            continue
        bullet_id = item.get("id") or item.get("bullet")
        tag = item.get("tag")
        if not bullet_id or tag not in VALID_TAGS:
            _drop("bullet_tags", f"invalid tag {tag!r} for {bullet_id!r}")
            continue
        bullet_tags.append({"id": str(bullet_id), "tag": tag})

    # de-duplicate used refs, preserving order
    seen = set()
    ordered_refs = [ref for ref in used_refs if not (ref in seen or seen.add(ref))]

    return {
        "evidence_available": evidence_available,
        "reasoning": str(reflection.get("reasoning") or "").strip(),
        "observations": observations,
        "hypotheses": hypotheses,
        "lessons": lessons,
        "recommended_delta": deltas,
        "bullet_tags": bullet_tags,
        "confidence": _clamp_confidence(reflection.get("confidence")),
        "refs_used": ordered_refs,
        "dropped": dropped,
        "skip_curation": is_noise_exec,
        "skip_curation_reason": noise_exec_reason,
    }


def _clamp_confidence(value: Any) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.5
    return round(min(max(number, 0.0), 1.0), 3)


def render_reflection(validated: Dict[str, Any]) -> str:
    """Serialise the accepted reflection for the Curator / next generation."""
    payload = {
        "verdict": "evidence_grounded",
        "evidence_available": validated["evidence_available"],
        "reasoning": validated["reasoning"],
        "observations": validated["observations"],
        "hypotheses": validated["hypotheses"],
        "lessons": validated["lessons"],
        "recommended_delta": validated["recommended_delta"],
        "confidence": validated["confidence"],
        "evidence_refs_used": validated["refs_used"],
        "dropped_items": len(validated["dropped"]),
        "bullet_tags": validated.get("bullet_tags", []),
    }
    if validated.get("skip_curation"):
        payload["skip_curation"] = True
        payload["skip_curation_reason"] = validated.get("skip_curation_reason")
    return json.dumps(payload, ensure_ascii=False, indent=2)


# ---------------------------------------------------------------------------
# Reflector wrapper
# ---------------------------------------------------------------------------
class CadReflector(Reflector):
    """Reflector that validates its own output against the geometry brief.

    Behaviour is otherwise identical to ``ace.core.Reflector``: the official
    ``bullet_tags`` parsing is reused, so playbook Helpful/Harmful bookkeeping
    keeps working. If the response cannot be parsed, the raw text is returned
    unchanged (fail open - never lose a reflection).
    """

    def __init__(self, *args, filter_noise: bool = True, **kwargs):
        super().__init__(*args, **kwargs)
        self.filter_noise = filter_noise
        self._validations: Dict[str, Dict[str, Any]] = {}
        self._validation_lock = threading.Lock()

    def reflect(self, *args, **kwargs) -> Tuple[str, List[Dict[str, str]], Dict[str, Any]]:
        response, bullet_tags, call_info = super().reflect(*args, **kwargs)

        environment_feedback = kwargs.get("environment_feedback")
        if environment_feedback is None and len(args) >= 5:
            environment_feedback = args[4]

        reflection = parse_reflection(response)
        if reflection is None:
            return response, bullet_tags, call_info

        validated = validate_reflection(
            reflection,
            extract_brief(environment_feedback),
            filter_noise=self.filter_noise,
        )
        call_id = kwargs.get("call_id") or (args[8] if len(args) > 8 else "reflect")
        with self._validation_lock:
            self._validations[str(call_id)] = validated

        # The cleaned JSON keeps the official `bullet_tags` field, so a second
        # pass through the stock parser would still work.
        validated_for_render = dict(validated)
        validated_for_render["bullet_tags"] = bullet_tags or validated["bullet_tags"]
        return render_reflection(validated_for_render), bullet_tags, call_info

    # -- analysis helpers ---------------------------------------------------
    def validation_for(self, call_id: str) -> Optional[Dict[str, Any]]:
        with self._validation_lock:
            return self._validations.get(str(call_id))

    def reflection_stats(self) -> Dict[str, Any]:
        with self._validation_lock:
            items = list(self._validations.values())
        return {
            "reflections": len(items),
            "dropped_items": sum(len(item["dropped"]) for item in items),
            "lessons": sum(len(item["lessons"]) for item in items),
            "observations": sum(len(item["observations"]) for item in items),
            "evidence_available": sum(1 for item in items if item["evidence_available"]),
        }
