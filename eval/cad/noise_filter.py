"""Hard harness/evaluator noise isolation and concise atomic rule compaction.

Two complementary guards keep the CAD Playbook focused on transferable
CAD modelling strategies and kernel behaviour:

1. **Noise isolation**
   * ``is_harness_noise_execution`` flags executions where the CAD kernel never
     genuinely ran (empty/sentinel responses, ``syntax_error``, ``ProgramPolicy``
     rejections, timeouts, sandbox violations). Real kernel outcomes
     (``kernel_operation_failed``, ``runtime_error``, ``null_shape``,
     ``dimension_mismatch``, ``step_roundtrip_mismatch``, ``success``) are
     explicitly preserved.
   * ``classify_playbook_noise`` flags prose bullets that encode harness/parser
     quirks, empty-payload handling, or derived-constraint extractor artefacts
     rather than CAD geometry knowledge.

2. **Concise rule compaction**
   * ``compact_rule_text`` trims overly verbose multi-paragraph bullets down to
     at most ``MAX_RULE_SENTENCES`` sentences and ``MAX_RULE_CHARS`` characters,
     making rules sharp for both LLM attention and Top-K retrieval.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

__all__ = [
    "HARNESS_NOISE_FAILURE_TYPES",
    "MAX_RULE_CHARS",
    "MAX_RULE_SENTENCES",
    "is_harness_noise_execution",
    "classify_playbook_noise",
    "compact_rule_text",
]

HARNESS_NOISE_FAILURE_TYPES = frozenset(
    {
        "syntax_error",
        "forbidden_api",
        "no_result",
        "timeout",
        "inner_error",
        "empty_response",
        "budget_exhausted",
    }
)

_REAL_KERNEL_STATUSES = frozenset(
    {
        "kernel_operation_failed",
        "runtime_error",
        "null_shape",
        "step_export_failure",
        "step_roundtrip_mismatch",
        "success",
    }
)

_REAL_KERNEL_FAILURE_TYPES = frozenset(
    {
        "kernel_operation_failed",
        "runtime_error",
        "null_shape",
    }
)

MAX_RULE_CHARS = 360
MAX_RULE_SENTENCES = 3

_HARNESS_EMISSION_PATTERNS = (
    r"no final answer found",
    r"\bprogrampolicy\b",
    r"harness-level",
    r"policy gate",
    r"parse/policy",
    r"code-emission",
    r"payload absence",
    r"sentinel string",
    r"markdown fence",
    r"ast\.parse",
    r"pre-flight textual check",
    r"\bsyntax_error\b",
    r"syntax/parse error",
    r"empty generator trace",
    r"\bnot constructed\b",
    r"empty failed-checks list",
    r"validator returns a non-pass",
    r"whole-script re-emission",
    r"aborted code emission",
    r"no-code payload",
)

_DERIVED_CONSTRAINT_PATTERNS = (
    r"constraint extractor",
    r"false negative of the constraint",
    r"derived constraint",
    r"derived grouped attribute",
    r"metadata re-encoding",
    r"unsatisfiable grouped constraint",
    r"internally inconsistent specification",
    r"specification-ambiguity signature",
    r"derived topology hint",
    r"coaxial-pairing ambiguity",
    r"attribute-reporting artefact",
    r"group-level flag as internally inconsistent",
    r"pre-build inversion",
    r"declared numeric targets outrank prose",
    r"redundant-group test",
    r"redundant-group strike-out",
)

_EVALUATOR_SCHEMA_PATTERNS = (
    r"actual\.\*",
    r"\btriage ladder\b",
    r"\bevidence gap\b",
    r"unmeasured attribute",
    r"verdict issued against .* empty measurement",
    r"classify the run as",
)

_COMPILED_NOISE_GROUPS: Tuple[Tuple[str, Tuple[re.Pattern[str], ...]], ...] = (
    (
        "harness_emission_noise",
        tuple(re.compile(pat, re.IGNORECASE) for pat in _HARNESS_EMISSION_PATTERNS),
    ),
    (
        "derived_constraint_noise",
        tuple(re.compile(pat, re.IGNORECASE) for pat in _DERIVED_CONSTRAINT_PATTERNS),
    ),
    (
        "evaluator_schema_noise",
        tuple(re.compile(pat, re.IGNORECASE) for pat in _EVALUATOR_SCHEMA_PATTERNS),
    ),
)

_DOT_SENTINEL = "\u0000"
_PROTECTED_ABBREVS = (
    "e.g.",
    "i.e.",
    "vs.",
    "etc.",
    "fig.",
    "approx.",
    "no.",
    "ref.",
)


def is_harness_noise_execution(
    brief_or_execution: Optional[Dict[str, Any]],
    program: Optional[str] = None,
) -> Tuple[bool, Optional[str]]:
    """Return ``(True, reason)`` if the execution is harness/emission noise.

    Real CAD kernel failures (``kernel_operation_failed``, ``runtime_error``,
    ``null_shape``), geometry mismatches, round-trip mismatches, and successful
    builds always return ``(False, None)``.
    """
    if program is not None:
        stripped = str(program).strip()
        if (
            not stripped
            or stripped == "No final answer found"
            or stripped.startswith("INCORRECT_DUE_TO_EMPTY_RESPONSE")
        ):
            return True, "empty_or_sentinel_program"

    if not isinstance(brief_or_execution, dict):
        return False, None

    execution = brief_or_execution.get("execution")
    if not isinstance(execution, dict):
        execution = brief_or_execution

    status = str(execution.get("status") or "").strip().lower()
    failure_type = str(execution.get("failure_type") or "").strip().lower()

    if status in HARNESS_NOISE_FAILURE_TYPES:
        return True, f"harness_failure:{status}"
    if failure_type in HARNESS_NOISE_FAILURE_TYPES:
        return True, f"harness_failure:{failure_type}"

    exc = execution.get("exception")
    exc_type = str(execution.get("exception_type") or "").strip()
    if not exc_type and isinstance(exc, dict):
        exc_type = str(exc.get("type") or "").strip()
    if exc_type == "ProgramPolicy":
        return True, "program_policy_rejection"

    actual = brief_or_execution.get("actual")
    if (
        isinstance(actual, dict)
        and actual.get("is_null") is None
        and actual.get("solid_count") is None
        and status not in _REAL_KERNEL_STATUSES
        and failure_type not in _REAL_KERNEL_FAILURE_TYPES
    ):
        return True, "kernel_never_invoked"

    return False, None


def classify_playbook_noise(content: str) -> Optional[str]:
    """Return the noise category name if ``content`` is non-CAD noise, else ``None``."""
    if not isinstance(content, str) or not content.strip():
        return "empty_content"
    for category, patterns in _COMPILED_NOISE_GROUPS:
        for pattern in patterns:
            if pattern.search(content):
                return category
    return None


def _split_sentences(text: str) -> List[str]:
    """Split English/Chinese prose into sentences while protecting decimals and calls."""
    protected = text

    # Protect decimal numbers (e.g. 0.05) and attribute/method calls (e.g. cq.Workplane)
    protected = re.sub(
        r"([0-9A-Za-z_])\.([0-9A-Za-z_])",
        lambda m: f"{m.group(1)}{_DOT_SENTINEL}{m.group(2)}",
        protected,
    )

    # Protect common abbreviations (case-insensitive)
    for abbr in _PROTECTED_ABBREVS:
        safe = abbr.replace(".", _DOT_SENTINEL)
        protected = re.sub(re.escape(abbr), safe, protected, flags=re.IGNORECASE)

    # Split on sentence-ending punctuation followed by whitespace (or Chinese full stop)
    parts = re.split(r"(?<=[.!?])\s+|(?<=[。！？])\s*", protected)
    sentences = [
        part.replace(_DOT_SENTINEL, ".").strip()
        for part in parts
        if part and part.strip()
    ]
    return sentences


def _truncate_cleanly(sentence: str, max_chars: int) -> str:
    """Truncate a single long sentence at a readable boundary within ``max_chars``."""
    if len(sentence) <= max_chars:
        return sentence
    budget = max(max_chars - 1, 16)
    window = sentence[:budget]

    # Prefer clause boundary (; or , or Chinese ；/，) in the second half
    min_cut = int(budget * 0.45)
    cut_pos = -1
    for sep in ("; ", "；", ": ", " — ", ", ", "，"):
        idx = window.rfind(sep)
        if idx >= min_cut:
            cut_pos = max(cut_pos, idx)

    if cut_pos < min_cut:
        space_idx = window.rfind(" ")
        if space_idx >= min_cut:
            cut_pos = space_idx
        else:
            cut_pos = budget

    trimmed = window[:cut_pos].rstrip(" ,;:-—–，；：")
    if not trimmed.endswith((".", "!", "?", "。", "！", "？")):
        trimmed += "."
    return trimmed


def compact_rule_text(
    content: str,
    *,
    max_sentences: int = MAX_RULE_SENTENCES,
    max_chars: int = MAX_RULE_CHARS,
) -> Tuple[str, bool]:
    """Compact a rule to at most ``max_sentences`` sentences and ``max_chars`` chars.

    Returns ``(compacted_text, was_changed)``.
    """
    original = str(content or "")
    normalized = re.sub(r"\s+", " ", original).strip()
    if not normalized:
        return "", bool(original)

    sentences = _split_sentences(normalized)
    if not sentences:
        compacted = _truncate_cleanly(normalized, max_chars)
        return compacted, compacted != original

    chosen: List[str] = []
    current_len = 0
    for sentence in sentences[: max(1, max_sentences)]:
        extra = (1 if chosen else 0) + len(sentence)
        if chosen and current_len + extra > max_chars:
            break
        if not chosen and len(sentence) > max_chars:
            chosen.append(_truncate_cleanly(sentence, max_chars))
            break
        chosen.append(sentence)
        current_len += extra

    compacted = " ".join(chosen).strip()
    return compacted, compacted != original
