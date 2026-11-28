"""Wire contract for the optional auxiliary director plugin.

The auxiliary side channel is intentionally small: it receives the finished
answer text plus a consumer-provided action whitelist, and returns optional
emotion tags and semantic actions. It never reads the persona, prompt profile,
conversation history, session metadata or the user's input.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from omninexus.config import AppConfig, AuxiliaryConfig, TaggingConfig
from omninexus.core.emotions import AUXILIARY_CONTRACT_VERSION
from omninexus.core.models import AvatarAction, OutputTags

__all__ = [
    "AUXILIARY_CONTRACT_VERSION",
    "AuxiliaryResult",
    "default_settings",
    "public_settings",
]


@dataclass(slots=True)
class AuxiliaryResult:
    """Outcome of one side-channel call.

    ``degraded`` means the side channel failed or refused to run. The main
    answer, deterministic tags, archive and TTS are never affected by it.
    """

    tags: OutputTags
    actions: list[AvatarAction] = field(default_factory=list)
    degraded: bool = False
    enabled: bool = False
    mode: str = "disabled"
    reason: str | None = None

    def diagnostics(self) -> dict[str, Any]:
        """Non-sensitive diagnostics for logs and meta frames."""
        data = {
            "enabled": self.enabled,
            "mode": self.mode,
            "actions": len(self.actions),
            "degraded": self.degraded,
        }
        if self.reason:
            data["reason"] = self.reason
        return data


def _legacy_tagging_settings(tagging: TaggingConfig) -> AuxiliaryConfig:
    """Map the deprecated ``tagging.enabled`` switch onto the new plugin."""
    return AuxiliaryConfig(
        enabled=True,
        mode="inherit",
        # Preserve the old tagging behaviour: emotion refinement only. Actions
        # are opt-in because old consumers do not know the optional field.
        actions_enabled=False,
        emotion_enabled=True,
        min_chars=tagging.min_chars,
        max_chars=tagging.max_chars,
        timeout_s=tagging.timeout_s,
        confidence_threshold=tagging.confidence_threshold,
        max_concurrency=tagging.max_concurrency,
    )


def default_settings(config: AppConfig) -> AuxiliaryConfig:
    """Config-file defaults, including the deprecated tagging mapping."""
    if not config.auxiliary.enabled and config.tagging.enabled:
        return _legacy_tagging_settings(config.tagging)
    return config.auxiliary.model_copy(deep=True)


def public_settings(settings: AuxiliaryConfig) -> dict[str, Any]:
    """Serialisable settings without secrets (there are none by design)."""
    return settings.model_dump()
