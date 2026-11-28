"""Persistence for the auxiliary side-channel settings.

Settings live in the existing ``app_settings`` key/value table so there is no
schema migration and no second source of truth next to the YAML defaults.
``auxiliary`` never stores provider keys: it only stores a canonical provider
reference.
"""

from __future__ import annotations

from omninexus.config import AppConfig, AuxiliaryConfig
from omninexus.core.models import iso_now
from omninexus.storage.database import Database

KEY = "auxiliary"


class AuxiliaryStore:
    def __init__(self, db: Database, config: AppConfig) -> None:
        self.db = db
        self.config = config

    async def has_override(self) -> bool:
        row = await self.db.fetchone("SELECT value FROM app_settings WHERE key = ?", (KEY,))
        return row is not None

    async def load(self) -> AuxiliaryConfig:
        row = await self.db.fetchone("SELECT value FROM app_settings WHERE key = ?", (KEY,))
        if row is None:
            from omninexus.auxiliary.contract import default_settings

            return default_settings(self.config)
        try:
            return AuxiliaryConfig.model_validate_json(row["value"])
        except (ValueError, TypeError):
            from omninexus.auxiliary.contract import default_settings

            return default_settings(self.config)

    async def save(self, settings: AuxiliaryConfig) -> None:
        await self.db.execute(
            """
            INSERT INTO app_settings(key, value, updated_at) VALUES(?, ?, ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
            """,
            (KEY, settings.model_dump_json(), iso_now()),
        )

    async def reset(self) -> AuxiliaryConfig:
        await self.db.execute("DELETE FROM app_settings WHERE key = ?", (KEY,))
        from omninexus.auxiliary.contract import default_settings

        return default_settings(self.config)
