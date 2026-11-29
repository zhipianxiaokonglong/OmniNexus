"""API schemas for the auxiliary side-channel settings."""

from __future__ import annotations

from typing import Literal

from pydantic import AliasChoices, Field

from omninexus.api.provider_schemas import APIModel


class AuxiliaryPayload(APIModel):
    enabled: bool = False
    mode: Literal["inherit", "custom", "disabled"] = "inherit"
    provider_ref: str = Field(default="", max_length=400)
    actions_enabled: bool = True
    max_actions: int = Field(default=2, ge=0, le=8)
    action_min_chars: int = Field(default=20, ge=0, le=20000)
    action_max_tokens: int = Field(default=160, ge=8, le=1024)
    emotion_enabled: bool = True
    confidence_threshold: float = Field(default=0.55, ge=0, le=1)
    min_chars: int = Field(default=240, ge=0, le=20000)
    max_chars: int = Field(default=2000, ge=1, le=20000)
    timeout_s: float = Field(
        default=4.0,
        gt=0,
        le=30,
        validation_alias=AliasChoices("timeoutS", "timeout_s", "timeoutSeconds"),
    )
    max_concurrency: int = Field(default=1, ge=1, le=4)
    fallback_to_main: bool = False
    allow_remote_answer_text: bool = False
    log_level: str = Field(default="info", max_length=16)
