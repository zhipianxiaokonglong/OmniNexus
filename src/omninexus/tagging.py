"""Optional side-channel emotion refinement.

Hard isolation rules:

* the main chat system prompt, prompt profile, messages and archive are never
  read or written here;
* only the current answer text is sent, and only to the model already selected
  for this turn;
* the request is ephemeral and its output is validated before it can replace a
  deterministic tag;
* any timeout, parse error, unknown label or low confidence keeps the local
  classifier's result.

The feature is disabled by default because local deployments may not have
capacity for a second model call.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

from omninexus.config import TaggingConfig
from omninexus.core.emotions import (
    LEGACY_EMOTION_ALIASES,
    PUBLIC_EMOTION_LABELS,
    normalize_emotion,
)
from omninexus.core.models import LLMMessage, OutputTags
from omninexus.logging import get_logger

log = get_logger("tagging")

_SYSTEM = (
    "You are an auxiliary emotion tagger. Do not roleplay and do not write an answer. "
    "Read only the supplied assistant answer and return one JSON object with keys "
    '"emotion", "intensity" and "confidence". emotion must be one of: '
    + ", ".join(PUBLIC_EMOTION_LABELS)
    + ". intensity and confidence must be numbers from 0 to 1. "
    "Return JSON only, with no Markdown fences or commentary."
)


class AuxiliaryTagger:
    def __init__(self, gateway: Any, config: TaggingConfig) -> None:
        self.gateway = gateway
        self.config = config
        self._semaphore = asyncio.Semaphore(max(1, config.max_concurrency))

    async def refine(self, text: str, base: OutputTags, plan: Any) -> OutputTags:
        if not self.config.enabled:
            return base
        cleaned = text.strip()
        if len(cleaned) < self.config.min_chars:
            return base
        payload = cleaned[: self.config.max_chars]
        messages = [
            LLMMessage(role="system", content=_SYSTEM),
            LLMMessage(role="user", content=payload),
        ]
        try:
            async with asyncio.timeout(self.config.timeout_s):
                async with self._semaphore:
                    raw, _usage, _fallback = await self.gateway.complete(
                        plan=plan,
                        messages=messages,
                        max_tokens=self.config.max_tokens,
                        temperature=0.0,
                        top_p=1.0,
                    )
        except Exception as exc:
            log.warning("auxiliary_tagging_failed type=%s", type(exc).__name__)
            return base
        parsed = _parse(raw)
        if parsed is None:
            return base
        emotion_value, intensity, confidence = parsed
        if (
            emotion_value not in PUBLIC_EMOTION_LABELS
            and emotion_value not in LEGACY_EMOTION_ALIASES
        ):
            return base
        if confidence < self.config.confidence_threshold:
            return base
        return base.model_copy(
            update={
                "emotion": normalize_emotion(emotion_value),
                "intensity": round(max(0.0, min(1.0, intensity)), 3),
            }
        )


def _parse(raw: str) -> tuple[str, float, float] | None:
    text = (raw or "").strip()
    if text.startswith("```"):
        text = text.strip("`")
        if "\n" in text:
            text = text.split("\n", 1)[1]
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        data = json.loads(text[start : end + 1])
    except (ValueError, TypeError):
        return None
    if not isinstance(data, dict):
        return None
    emotion = str(data.get("emotion") or "").strip().lower()
    try:
        intensity = float(data.get("intensity", 0.5))
        confidence = float(data.get("confidence", 0.0))
    except (TypeError, ValueError):
        return None
    if not emotion:
        return None
    return emotion, intensity, confidence


__all__ = ["AuxiliaryTagger"]
