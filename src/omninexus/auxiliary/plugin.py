"""Plugin protocol shared by the orchestrator and the auxiliary implementation."""

from __future__ import annotations

from typing import Any, Protocol

from omninexus.auxiliary.contract import AuxiliaryResult
from omninexus.core.models import OutputTags
from omninexus.gateway.router import RoutePlan


class AuxiliaryPlugin(Protocol):
    enabled: bool

    def describe(self) -> dict[str, Any]: ...

    async def enrich(
        self,
        text: str,
        base_tags: OutputTags,
        main_plan: RoutePlan,
        allowed_actions: list[str],
    ) -> AuxiliaryResult: ...

    async def probe(self, main_plan: RoutePlan | None = None) -> dict[str, Any]: ...


class DisabledAuxiliary:
    """Explicit no-op implementation used when the plugin is not built."""

    enabled = False

    def describe(self) -> dict[str, Any]:
        return {"enabled": False, "mode": "disabled"}

    async def enrich(
        self,
        text: str,
        base_tags: OutputTags,
        main_plan: RoutePlan,
        allowed_actions: list[str],
    ) -> AuxiliaryResult:
        return AuxiliaryResult(
            tags=base_tags,
            actions=[],
            degraded=False,
            enabled=False,
            mode="disabled",
            reason="disabled",
        )

    async def probe(self, main_plan: RoutePlan | None = None) -> dict[str, Any]:
        return {"status": "disabled", "mode": "disabled", "degraded": False}
