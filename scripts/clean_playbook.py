#!/usr/bin/env python3
"""Purify and compact an existing CAD Playbook and its sidecar metadata.

Removes harness/evaluator/derived-constraint noise bullets, compacts verbose
entries to 1-3 concise sentences, deduplicates near-identical bullets, and
syncs ``playbook_meta.jsonl``.

Example::

    E:\\Anaconda\\envs\\cad_agent\\python.exe scripts/clean_playbook.py ^
        --playbook app/seed/playbook.txt --meta app/seed/playbook_meta.jsonl --in-place
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from eval.cad.noise_filter import classify_playbook_noise, compact_rule_text  # noqa: E402
from eval.cad.playbook import jaccard, normalize_tokens, parse_entries  # noqa: E402
from eval.cad.retriever import render_playbook_entries  # noqa: E402


def clean_playbook(
    playbook_text: str,
    meta: Optional[Dict[str, Dict[str, Any]]] = None,
    *,
    max_chars: int = 320,
    max_sentences: int = 3,
    dedup_threshold: float = 0.80,
) -> Tuple[str, Dict[str, Dict[str, Any]], Dict[str, Any]]:
    """Return ``(cleaned_text, cleaned_meta, report)``."""
    meta = dict(meta or {})
    entries = parse_entries(playbook_text or "")
    chars_before = len(playbook_text or "")

    kept: List[Dict[str, Any]] = []
    kept_tokens_by_section: Dict[str, List[Tuple[str, set[str]]]] = {}
    removed_noise: List[Dict[str, str]] = []
    deduped: List[Dict[str, str]] = []
    compacted_count = 0

    for entry in entries:
        content = entry.get("content") or ""
        section = entry.get("section") or "CAD_FEATURE_STRATEGIES"

        noise_cat = classify_playbook_noise(content)
        if noise_cat is not None:
            removed_noise.append({"id": entry["id"], "reason": noise_cat})
            continue

        new_content, changed = compact_rule_text(
            content, max_sentences=max_sentences, max_chars=max_chars
        )
        if changed:
            compacted_count += 1

        tokens = normalize_tokens(new_content)
        dup_of: Optional[str] = None
        for other_id, other_tokens in kept_tokens_by_section.get(section, []):
            if len(tokens) < 5 or len(other_tokens) < 5:
                if sorted(tokens) == sorted(other_tokens):
                    dup_of = other_id
                    break
            elif jaccard(tokens, other_tokens) >= dedup_threshold:
                dup_of = other_id
                break

        if dup_of is not None:
            deduped.append({"id": entry["id"], "duplicate_of": dup_of})
            continue

        cleaned_entry = {**entry, "content": new_content}
        kept.append(cleaned_entry)
        kept_tokens_by_section.setdefault(section, []).append((entry["id"], tokens))

    kept_ids = {e["id"] for e in kept}
    cleaned_meta = {k: v for k, v in meta.items() if k in kept_ids}
    cleaned_text = render_playbook_entries(kept)

    report = {
        "entries_before": len(entries),
        "entries_after": len(kept),
        "removed_noise_count": len(removed_noise),
        "removed_noise": removed_noise,
        "deduped_count": len(deduped),
        "deduped": deduped,
        "compacted_count": compacted_count,
        "chars_before": chars_before,
        "chars_after": len(cleaned_text),
        "avg_chars_before": round(sum(len(e["content"]) for e in entries) / len(entries), 1)
        if entries
        else 0.0,
        "avg_chars_after": round(sum(len(e["content"]) for e in kept) / len(kept), 1)
        if kept
        else 0.0,
    }
    return cleaned_text, cleaned_meta, report


def _load_meta(path: Optional[Path]) -> Dict[str, Dict[str, Any]]:
    if path is None or not path.exists():
        return {}
    out: Dict[str, Dict[str, Any]] = {}
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict) and obj.get("id"):
            out[str(obj["id"])] = obj
    return out


def _save_meta(path: Path, meta: Dict[str, Dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [json.dumps(meta[k], ensure_ascii=False, sort_keys=True) for k in sorted(meta)]
    path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Purify and compact a CAD playbook")
    parser.add_argument("--playbook", required=True, help="Input playbook .txt")
    parser.add_argument("--meta", default=None, help="Optional sidecar playbook_meta.jsonl")
    parser.add_argument("--out", default=None, help="Output playbook .txt")
    parser.add_argument("--out-meta", default=None, help="Output sidecar .jsonl")
    parser.add_argument("--in-place", action="store_true", help="Overwrite input files")
    parser.add_argument("--max-chars", type=int, default=320)
    parser.add_argument("--max-sentences", type=int, default=3)
    parser.add_argument("--dedup-threshold", type=float, default=0.80)
    args = parser.parse_args()

    pb_path = Path(args.playbook)
    meta_path = Path(args.meta) if args.meta else None
    out_path = pb_path if args.in_place else Path(args.out or pb_path)
    out_meta_path = (
        meta_path if (args.in_place and meta_path) else (Path(args.out_meta) if args.out_meta else None)
    )

    text = pb_path.read_text(encoding="utf-8-sig", errors="replace")
    meta = _load_meta(meta_path)
    cleaned_text, cleaned_meta, report = clean_playbook(
        text,
        meta,
        max_chars=args.max_chars,
        max_sentences=args.max_sentences,
        dedup_threshold=args.dedup_threshold,
    )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(cleaned_text, encoding="utf-8")
    if out_meta_path is not None:
        _save_meta(out_meta_path, cleaned_meta)

    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
