"""Build the configured auxiliary plugin."""

from __future__ import annotations

from typing import Any

from omninexus.auxiliary.binding import AuxiliaryBinding
from omninexus.auxiliary.contract import default_settings
from omninexus.auxiliary.director import AuxiliaryDirector
from omninexus.auxiliary.store import AuxiliaryStore
from omninexus.config import AppConfig


def build_auxiliary(
    config: AppConfig,
    gateway: Any,
    *,
    store: AuxiliaryStore | None = None,
) -> AuxiliaryDirector:
    """Create a mutable director.

    The director exists even while disabled so the management API can enable
    it at runtime without rebuilding the orchestrator. Its persisted settings
    are loaded during application startup.
    """
    del store  # kept for symmetry with other plugin builders
    settings = default_settings(config)
    return AuxiliaryDirector(
        gateway,
        settings,
        binding=AuxiliaryBinding(gateway, settings),
    )


__all__ = ["build_auxiliary"]
