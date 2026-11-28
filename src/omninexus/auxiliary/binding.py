"""Route-plan binding for the auxiliary director.

``inherit`` reuses the main turn plan (same provider/key/fallbacks).
``custom`` builds an exact plan for one saved provider/model and never routes to
another provider by itself.
"""

from __future__ import annotations

from typing import Any

from omninexus.config import AuxiliaryConfig
from omninexus.core.models import ContentPart
from omninexus.gateway.router import RoutePlan


class AuxiliaryDisabled(Exception):
    """Raised when the plugin is disabled or has no usable binding."""


class AuxiliaryBinding:
    def __init__(self, gateway: Any, settings: AuxiliaryConfig) -> None:
        self.gateway = gateway
        self.settings = settings

    def update(self, settings: AuxiliaryConfig) -> None:
        self.settings = settings

    def resolve(self, main_plan: RoutePlan, parts: list[ContentPart]) -> RoutePlan:
        if not self.settings.enabled or self.settings.mode == "disabled":
            raise AuxiliaryDisabled("disabled")
        if self.settings.mode == "inherit":
            return main_plan
        if self.settings.mode == "custom":
            ref = self.settings.provider_ref.strip()
            if not ref:
                raise AuxiliaryDisabled("provider_ref_missing")
            return self.gateway.plan_exact(ref, parts)
        raise AuxiliaryDisabled("unknown_mode")

    def is_remote(self, plan: RoutePlan) -> bool:
        return bool(self.gateway.plan_is_remote(plan))
