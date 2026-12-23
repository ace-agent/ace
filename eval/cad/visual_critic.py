"""Optional VLM (vision-language model) critic for multi-view CAD renders.

Uses an OpenAI-compatible multimodal chat completions endpoint when
``VISION_MODEL`` (env var) or ``profile_settings["vision_model"]`` is set.
Degrades cleanly to ``visual_verdict="unavailable"`` when unconfigured or on
API errors so the core CAD loop never breaks.
"""

from __future__ import annotations

import base64
import json
import os
from pathlib import Path
from typing import Any, Dict, Optional

import openai

__all__ = ["resolve_vision_config", "VisualCritic"]

_CRITIC_PROMPT = """You are a senior mechanical engineer reviewing a 6-view orthographic + isometric CAD render.
Compare the rendered 3D model against the user's part description and the deterministic kernel audit.

**User instruction:**
{instruction}

**Kernel spatial audit:**
{audit_text}

**Your task:**
Check for visible geometric defects: missing holes/slots/pockets/fillets/chamfers, wrong proportions, wrong orientation, floating or intersecting parts in assemblies, or cut-through errors.
Do NOT complain about colors or rendering style.

Respond with ONLY a valid JSON object (no markdown fences):
{{
  "visual_verdict": "pass" | "needs_revision",
  "issues": [
    {{
      "severity": "major" | "minor",
      "view": "Front (XZ)" | "Right (YZ)" | "Top (XY)" | "Iso" | "General",
      "description": "Concise visual defect description",
      "fix_suggestion": "Concrete CadQuery fix"
    }}
  ],
  "summary": "1-2 sentence overall assessment"
}}
"""


def resolve_vision_config(
    profile_settings: Optional[Dict[str, Any]] = None,
) -> Optional[Dict[str, Any]]:
    """Resolve multimodal endpoint settings from env vars or profile."""
    profile_settings = profile_settings or {}
    model = os.getenv("VISION_MODEL") or profile_settings.get("vision_model")
    if not model:
        return None
    api_key = (
        os.getenv("VISION_API_KEY")
        or os.getenv("OPENAI_API_KEY")
        or os.getenv("DEEPSEEK_API_KEY")
        or ""
    )
    if not api_key:
        return None
    base_url = (
        os.getenv("VISION_BASE_URL")
        or profile_settings.get("vision_base_url")
        or (
            "https://api.openai.com/v1"
            if os.getenv("OPENAI_API_KEY") and not os.getenv("VISION_API_KEY")
            else os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com/v1")
        )
    )
    return {"model": str(model), "api_key": api_key, "base_url": base_url}


def _parse_json_dict(text: str) -> Optional[Dict[str, Any]]:
    if not isinstance(text, str) or not text.strip():
        return None
    cleaned = text.strip()
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].startswith("```"):
            lines = lines[:-1]
        cleaned = "\n".join(lines).strip()
    try:
        obj = json.loads(cleaned)
        return obj if isinstance(obj, dict) else None
    except json.JSONDecodeError:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start != -1 and end > start:
            try:
                obj = json.loads(cleaned[start : end + 1])
                return obj if isinstance(obj, dict) else None
            except json.JSONDecodeError:
                return None
    return None


class VisualCritic:
    """Multimodal critic that inspects ``preview_views.png`` via an OpenAI-compatible client."""

    def __init__(
        self,
        *,
        client: Any = None,
        model: Optional[str] = None,
        config: Optional[Dict[str, Any]] = None,
        max_tokens: int = 1024,
    ):
        self.config = config
        self.model = model or (config.get("model") if config else None)
        self.max_tokens = int(max_tokens)
        if client is not None:
            self.client = client
        elif config and config.get("api_key") and config.get("model"):
            self.client = openai.OpenAI(
                api_key=config["api_key"],
                base_url=config.get("base_url"),
            )
        else:
            self.client = None

    @property
    def available(self) -> bool:
        return self.client is not None and bool(self.model)

    def review(
        self,
        instruction: str,
        image_path: Any,
        geometry_audit_text: str = "",
        *,
        call_id: str = "visual_critic",
        log_dir: Optional[str] = None,
    ) -> Dict[str, Any]:
        if not self.available:
            return {
                "available": False,
                "visual_verdict": "unavailable",
                "issues": [],
                "summary": "未配置视觉模型（VISION_MODEL）",
            }
        path = Path(image_path)
        if not path.exists():
            return {
                "available": True,
                "visual_verdict": "unavailable",
                "issues": [],
                "summary": "未找到多视角渲染图",
                "error": f"image not found: {path}",
            }

        try:
            b64 = base64.b64encode(path.read_bytes()).decode("ascii")
            prompt = _CRITIC_PROMPT.format(
                instruction=instruction,
                audit_text=geometry_audit_text or "(none)",
            )
            response = self.client.chat.completions.create(
                model=self.model,
                messages=[
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": prompt},
                            {
                                "type": "image_url",
                                "image_url": {"url": f"data:image/png;base64,{b64}"},
                            },
                        ],
                    }
                ],
                temperature=0.0,
                max_tokens=self.max_tokens,
            )
            raw = response.choices[0].message.content or ""
            if log_dir:
                out = Path(log_dir) / f"visual_critic_{call_id}.json"
                out.parent.mkdir(parents=True, exist_ok=True)
                out.write_text(
                    json.dumps(
                        {"call_id": call_id, "model": self.model, "response": raw},
                        ensure_ascii=False,
                        indent=2,
                    ),
                    encoding="utf-8",
                )

            parsed = _parse_json_dict(raw)
            if not parsed:
                return {
                    "available": True,
                    "visual_verdict": "unavailable",
                    "issues": [],
                    "summary": "视觉模型输出无法解析为 JSON",
                    "raw": raw[:500],
                }
            verdict = str(parsed.get("visual_verdict") or "pass").strip().lower()
            if verdict not in ("pass", "needs_revision"):
                verdict = "pass"
            issues = parsed.get("issues")
            if not isinstance(issues, list):
                issues = []
            return {
                "available": True,
                "visual_verdict": verdict,
                "issues": issues,
                "summary": str(parsed.get("summary") or ""),
            }
        except Exception as exc:  # noqa: BLE001 - optional critic must never crash pipeline
            return {
                "available": True,
                "visual_verdict": "unavailable",
                "issues": [],
                "summary": f"视觉自检调用失败：{type(exc).__name__}",
                "error": f"{type(exc).__name__}: {exc}",
            }
