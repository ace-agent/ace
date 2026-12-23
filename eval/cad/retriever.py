"""Hybrid Always-On + Top-K retriever for the CAD Playbook.

Pure Python stdlib (zero external ML dependencies, deterministic, <2 ms per call).
Combines two tiers so critical kernel invariants are never missed while keeping
prompt size bounded:

1. **Tier 1 — Always-On Core**: high-value, non-harmful bullets from core
   modelling sections (``CAD_FEATURE_STRATEGIES``, ``CAD_SELECTION_STRATEGIES``,
   ``CAD_KERNEL_KNOWLEDGE``, ``CAD_DESIGN_RULES``).
2. **Tier 2 — Task-Matched Top-K**: ranks remaining bullets using BM25 over
   content + section + applicability metadata, bilingual ZH/EN canonical tag
   matching against ``meta[id]["applicability"]``, and a mild quality prior.
"""

from __future__ import annotations

import json
import math
import re
from collections import Counter
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from .noise_filter import classify_playbook_noise
from .playbook import CAD_SECTIONS, parse_entries

__all__ = [
    "CORE_SECTIONS",
    "extract_task_signals",
    "render_playbook_entries",
    "PlaybookRetriever",
]

CORE_SECTIONS: Tuple[str, ...] = (
    "CAD_FEATURE_STRATEGIES",
    "CAD_SELECTION_STRATEGIES",
    "CAD_KERNEL_KNOWLEDGE",
    "CAD_DESIGN_RULES",
)

_TOKEN_RE = re.compile(r"[a-z0-9_]+")

# Canonical tag -> bilingual (EN + ZH) match terms
_OPERATION_TERMS: Dict[str, Tuple[str, ...]] = {
    "extrude": ("extrude", "extrusion", "pad", "拉伸", "凸台"),
    "cut": ("cut", "carve", "subtract", "boolean", "切", "挖", "去除", "减"),
    "pocket": ("pocket", "recess", "cavity", "groove", "channel", "凹槽", "腔", "槽体", "型腔", "沉槽"),
    "fillet": ("fillet", "round", "rounded", "radius", "圆角", "倒圆", "过渡圆"),
    "chamfer": ("chamfer", "bevel", "倒角", "斜角"),
    "hole": ("hole", "bore", "drill", "counterbore", "countersink", "through-hole", "blind hole", "孔", "通孔", "盲孔", "沉孔", "钻孔", "圆孔"),
    "slot": ("slot", "obround", "stadium", "slotted", "腰形", "腰槽", "长圆", "跑道形", "槽孔"),
    "revolve": ("revolve", "revolution", "lathe", "turned", "axisymmetric", "旋转", "回转"),
    "sweep": ("sweep", "path", "pipe", "tube", "扫掠", "扫描", "管道"),
    "loft": ("loft", "blend", "transition", "放样"),
    "shell": ("shell", "hollow", "thin-wall", "thin wall", "抽壳", "空心", "薄壁", "壳体"),
    "union": ("union", "fuse", "combine", "join", "合并", "融合", "拼接"),
    "mirror": ("mirror", "symmetric", "symmetry", "镜像", "对称"),
    "pattern": ("pattern", "array", "evenly spaced", "pcd", "bolt circle", "阵列", "均布", "等距", "分布"),
    "assembly": ("assembly", "multi-part", "multipart", "multiple parts", "sub-assembly", "装配", "多零件", "多个零件", "组件"),
}

_GEOMETRY_TERMS: Dict[str, Tuple[str, ...]] = {
    "plate": ("plate", "slab", "block", "bar", "rectangular", "flat", "板", "平板", "方块", "长方体", "直条"),
    "housing": ("housing", "enclosure", "case", "tray", "cover", "壳体", "外壳", "盒", "托架", "箱体"),
    "cylinder": ("cylinder", "cylindrical", "disc", "disk", "drum", "ring", "shaft", "pin", "bushing", "sleeve", "圆盘", "圆柱", "圆筒", "轴", "套", "环"),
    "bracket": ("bracket", "l-bracket", "mount", "fork", "yoke", "arm", "支架", "托臂", "挂架", "l形"),
    "flange": ("flange", "collar", "法兰", "凸缘"),
    "gear": ("gear", "spline", "tooth", "teeth", "cog", "齿轮", "花键", "齿"),
    "boss": ("boss", "standoff", "tab", "ear", "rib", "凸耳", "筋", "肋", "凸台"),
    "through_feature": ("through", "through-hole", "through-slot", "through_all", "贯通", "贯穿", "通孔", "通槽"),
    "blind_feature": ("blind", "recess", "depth", "盲孔", "深度", "沉台"),
    "curved": ("arc", "curved", "curve", "sphere", "cone", "torus", "spline", "semicircular", "圆弧", "弧面", "曲面", "球", "锥", "半圆"),
    "multi_solid": ("multi-solid", "two-solid", "multiple solids", "assembly", "multi-part", "多实体", "装配体", "多个零件", "多零件"),
    "prismatic_body": ("box", "block", "plate", "prism", "prismatic", "rectangular", "方", "矩形", "棱柱", "平板"),
}

_PRECONDITION_TERMS: Dict[str, Tuple[str, ...]] = {
    "as_built": ("as_built", "as-built"),
    "part_centre": ("part_centre", "part center", "centred", "centered", "origin", "中心"),
    "volume_constraint": ("volume", "体积"),
    "wall_thickness": ("wall_thickness", "wall thickness", "壁厚"),
    "through_all": ("through_all", "through all", "贯穿", "全部贯通"),
    "multi_part": ("assembly", "multi-part", "multiple parts", "装配", "多零件", "多个零件"),
}

_MULTI_SOLID_PATTERNS = (
    re.compile(r"\bassembl(?:y|ies)\b", re.IGNORECASE),
    re.compile(r"\bmulti[- ]?(?:part|solid)\b", re.IGNORECASE),
    re.compile(r"\bmultiple\s+(?:parts|solids|bodies|components)\b", re.IGNORECASE),
    re.compile(r"装配体|多零件|多个零件|多实体|组件"),
)

_STOPWORDS = frozenset(
    {
        "the", "and", "for", "with", "that", "this", "from", "are", "was", "were",
        "have", "has", "not", "but", "into", "onto", "over", "under", "than", "then",
        "when", "where", "which", "while", "each", "both", "all", "any", "its", "can",
        "will", "may", "must", "should", "only", "also", "one", "two", "three", "use",
        "using", "used", "make", "create", "build", "model", "part", "unit", "units",
        "mm", "cm", "in", "by", "on", "of", "to", "at", "as", "is", "be", "an", "or",
        "no", "if", "so", "it",
    }
)


def _match_terms(text: str, term_map: Dict[str, Tuple[str, ...]]) -> List[str]:
    lowered = text.lower()
    matched: List[str] = []
    for tag, terms in term_map.items():
        for term in terms:
            if any("\u4e00" <= ch <= "\u9fff" for ch in term):
                if term in text:
                    matched.append(tag)
                    break
            else:
                if re.search(rf"(?<![a-z0-9_]){re.escape(term)}(?![a-z0-9_])", lowered):
                    matched.append(tag)
                    break
    return matched


def _tokenize_en(text: str) -> List[str]:
    return [t for t in _TOKEN_RE.findall(text.lower()) if len(t) > 1 and t not in _STOPWORDS]


def extract_task_signals(question: str, context: str = "") -> Dict[str, Any]:
    """Extract canonical CAD tags, query tokens, and complexity flags from a task."""
    q_text = str(question or "")
    c_text = str(context or "")
    combined = f"{q_text}\n{c_text}"

    operations = _match_terms(combined, _OPERATION_TERMS)
    geometry = _match_terms(combined, _GEOMETRY_TERMS)
    preconditions = _match_terms(combined, _PRECONDITION_TERMS)

    is_multi_solid = any(pat.search(q_text) for pat in _MULTI_SOLID_PATTERNS)

    # Parse structured JSON context if available
    if c_text.strip().startswith("{"):
        try:
            ctx_obj = json.loads(c_text)
        except (ValueError, TypeError):
            ctx_obj = None
        if isinstance(ctx_obj, dict):
            constraints = ctx_obj.get("constraints") or {}
            if isinstance(constraints, dict):
                esc = constraints.get("expected_solid_count")
                if isinstance(esc, (int, float)) and esc > 1:
                    is_multi_solid = True
                    if "multi_solid" not in geometry:
                        geometry.append("multi_solid")
                    if "multi_part" not in preconditions:
                        preconditions.append("multi_part")
                if constraints.get("holes") and "hole" not in operations:
                    operations.append("hole")
                if constraints.get("through_all") and "through_all" not in preconditions:
                    preconditions.append("through_all")
                if constraints.get("wall_thickness") and "wall_thickness" not in preconditions:
                    preconditions.append("wall_thickness")
                if constraints.get("volume") and "volume_constraint" not in preconditions:
                    preconditions.append("volume_constraint")
            cs = ctx_obj.get("coordinate_system") or {}
            if isinstance(cs, dict):
                origin = str(cs.get("origin") or "").strip().lower()
                if origin in ("as_built", "part_centre") and origin not in preconditions:
                    preconditions.append(origin)

    if is_multi_solid and "multi_solid" not in geometry:
        geometry.append("multi_solid")

    all_tags: List[str] = []
    for group in (operations, geometry, preconditions):
        for tag in group:
            if tag not in all_tags:
                all_tags.append(tag)

    query_tokens = _tokenize_en(q_text)
    for tag in all_tags:
        for part in tag.split("_"):
            if part not in _STOPWORDS:
                query_tokens.append(part)

    is_complex = is_multi_solid or len(set(operations)) >= 4 or "curved" in geometry

    return {
        "operations": operations,
        "geometry": geometry,
        "preconditions": preconditions,
        "all_tags": all_tags,
        "query_tokens": query_tokens,
        "is_multi_solid": is_multi_solid,
        "is_complex": is_complex,
    }


def render_playbook_entries(
    entries: Sequence[Dict[str, Any]],
    section_order: Sequence[str] = tuple(CAD_SECTIONS),
) -> str:
    """Render playbook entries grouped by section in the official line format."""
    if not entries:
        return ""
    grouped: Dict[str, List[Dict[str, Any]]] = {}
    for entry in entries:
        grouped.setdefault(entry.get("section") or "CAD_FEATURE_STRATEGIES", []).append(entry)

    ordered_sections = [s for s in section_order if s in grouped]
    for s in grouped:
        if s not in ordered_sections:
            ordered_sections.append(s)

    blocks: List[str] = []
    for section in ordered_sections:
        lines = [f"## {section}", ""]
        for entry in grouped[section]:
            lines.append(
                f"[{entry['id']}] helpful={entry.get('helpful', 0)} "
                f"harmful={entry.get('harmful', 0)} :: {entry['content']}"
            )
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks) + "\n"


def _applicability_tokens(record: Dict[str, Any]) -> Set[str]:
    app = record.get("applicability")
    if not isinstance(app, dict):
        return set()
    tokens: Set[str] = set()
    for val in app.values():
        if isinstance(val, (list, tuple, set)):
            for item in val:
                tokens.add(str(item).strip().lower())
        elif isinstance(val, str) and val.strip():
            tokens.add(val.strip().lower())
    return tokens


def _approx_tokens(text: str) -> int:
    return max(0, int(round(len(text) / 4.0)))


class PlaybookRetriever:
    """Two-tier Always-On Core + BM25/Applicability Top-K Playbook selector."""

    def __init__(
        self,
        *,
        top_k: int = 12,
        always_on_k: int = 4,
        max_chars_budget: int = 5500,
        use_applicability: bool = True,
        filter_noise: bool = True,
    ):
        self.top_k = int(top_k)
        self.always_on_k = int(always_on_k)
        self.max_chars_budget = int(max_chars_budget)
        self.use_applicability = bool(use_applicability)
        self.filter_noise = bool(filter_noise)

    def select(
        self,
        playbook_text: str,
        question: str,
        context: str = "",
        meta: Optional[Dict[str, Dict[str, Any]]] = None,
    ) -> Tuple[str, Dict[str, Any]]:
        """Select a concise, task-relevant subset of the playbook.

        Returns ``(rendered_playbook_text, retrieval_report)``.
        """
        meta = meta or {}
        chars_before = len(playbook_text or "")
        all_entries = parse_entries(playbook_text or "")
        signals = extract_task_signals(question, context)

        if self.filter_noise:
            eligible = [
                e for e in all_entries if classify_playbook_noise(e.get("content") or "") is None
            ]
        else:
            eligible = list(all_entries)
        dropped_noise = len(all_entries) - len(eligible)

        if self.top_k <= 0 or len(eligible) <= self.top_k:
            rendered = render_playbook_entries(eligible)
            return rendered, {
                "total_entries": len(all_entries),
                "eligible_entries": len(eligible),
                "selected_count": len(eligible),
                "always_on_ids": [],
                "retrieved_ids": [e["id"] for e in eligible],
                "dropped_noise_count": dropped_noise,
                "task_tags": signals["all_tags"],
                "chars_before": chars_before,
                "chars_after": len(rendered),
                "approx_tokens_before": _approx_tokens(playbook_text or ""),
                "approx_tokens_after": _approx_tokens(rendered),
            }

        # Tier 1: Always-On Core rules
        tier1_limit = min(max(0, self.always_on_k), max(1, self.top_k // 2))
        core_candidates = [
            e
            for e in eligible
            if e.get("section") in CORE_SECTIONS
            and int(e.get("harmful", 0)) == 0
            and (
                meta.get(e["id"], {}).get("status") == "stable"
                or int(e.get("helpful", 0)) >= 2
            )
        ]
        core_candidates.sort(
            key=lambda e: (
                int(e.get("helpful", 0)) - 2 * int(e.get("harmful", 0)),
                1 if meta.get(e["id"], {}).get("status") == "stable" else 0,
                -len(e.get("content") or ""),
            ),
            reverse=True,
        )
        always_on = core_candidates[:tier1_limit]
        chosen_ids: Set[str] = {e["id"] for e in always_on}

        # Tier 2: Task-matched Top-K (BM25 + applicability overlap + quality prior)
        remaining = [e for e in eligible if e["id"] not in chosen_ids]
        q_tokens = signals["query_tokens"]
        q_token_set = set(q_tokens)
        task_tag_set = set(signals["all_tags"])

        # Prepare document token lists for BM25
        docs: List[List[str]] = []
        df: Counter[str] = Counter()
        for entry in remaining:
            rec = meta.get(entry["id"], {})
            app_toks = list(_applicability_tokens(rec)) if self.use_applicability else []
            doc_toks = _tokenize_en(entry.get("content") or "")
            doc_toks.extend(_tokenize_en(entry.get("section") or ""))
            for at in app_toks:
                doc_toks.extend(_tokenize_en(at.replace("_", " ")))
            docs.append(doc_toks)
            for tok in set(doc_toks):
                df[tok] += 1

        n_docs = max(len(docs), 1)
        avgdl = sum(len(d) for d in docs) / n_docs if docs else 1.0
        k1, b = 1.5, 0.75

        scored: List[Tuple[float, Dict[str, Any]]] = []
        for entry, doc_toks in zip(remaining, docs):
            tf = Counter(doc_toks)
            dl = len(doc_toks) or 1
            bm25 = 0.0
            for tok in q_token_set:
                f = tf.get(tok, 0)
                if f == 0:
                    continue
                idf = math.log(1.0 + (n_docs - df[tok] + 0.5) / (df[tok] + 0.5))
                bm25 += idf * (f * (k1 + 1.0)) / (f + k1 * (1.0 - b + b * dl / avgdl))

            rec = meta.get(entry["id"], {})
            app_bonus = 0.0
            if self.use_applicability and task_tag_set:
                app_toks = _applicability_tokens(rec)
                if app_toks:
                    overlap = len(app_toks & task_tag_set)
                    if overlap > 0:
                        app_bonus = 1.5 * (overlap / len(app_toks))

            helpful = int(entry.get("helpful", 0))
            harmful = int(entry.get("harmful", 0))
            is_stable = 1.0 if rec.get("status") == "stable" else 0.0
            quality_prior = 0.35 * math.log1p(max(0, helpful - harmful)) + 0.25 * is_stable - 0.8 * harmful
            verbosity_penalty = -0.15 if len(entry.get("content") or "") > 400 else 0.0

            score = bm25 + app_bonus + quality_prior + verbosity_penalty
            scored.append((score, entry))

        scored.sort(key=lambda item: (item[0], int(item[1].get("helpful", 0)), -len(item[1].get("content") or "")), reverse=True)

        selected: List[Dict[str, Any]] = list(always_on)
        used_chars = sum(len(e.get("content") or "") + 40 for e in selected)
        min_keep = min(len(eligible), max(self.always_on_k, 4))

        retrieved: List[Dict[str, Any]] = []
        for _score, entry in scored:
            if len(selected) >= self.top_k:
                break
            entry_cost = len(entry.get("content") or "") + 40
            if len(selected) >= min_keep and used_chars + entry_cost > self.max_chars_budget:
                continue
            selected.append(entry)
            retrieved.append(entry)
            used_chars += entry_cost

        rendered = render_playbook_entries(selected)
        return rendered, {
            "total_entries": len(all_entries),
            "eligible_entries": len(eligible),
            "selected_count": len(selected),
            "always_on_ids": [e["id"] for e in always_on],
            "retrieved_ids": [e["id"] for e in retrieved],
            "dropped_noise_count": dropped_noise,
            "task_tags": signals["all_tags"],
            "chars_before": chars_before,
            "chars_after": len(rendered),
            "approx_tokens_before": _approx_tokens(playbook_text or ""),
            "approx_tokens_after": _approx_tokens(rendered),
        }
