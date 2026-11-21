"""Configuration defaults and privacy-relevant registry behavior."""

from __future__ import annotations

from pathlib import Path

import pytest

from omninexus.config import ConfigError, load_config

CONFIG = Path(__file__).resolve().parents[1] / "config" / "default.yaml"


def test_default_config_is_reserved_and_local_first() -> None:
    config = load_config(CONFIG)
    assert config.memory.enabled is False
    assert config.memory.is_configured is False
    # 默认搜索源是无密钥的 Bing；会话内仍需显式打开 web_search 才会发查询。
    assert config.search.enabled is True
    assert config.search.provider == "bing"
    assert config.search.mode == "user"
    assert config.search.default_provider == "bing"
    assert config.search.development_provider == "deepseek"
    assert config.providers["echo"].enabled is False
    assert config.providers["ollama"].enabled is False
    assert len(config.models) == 39
    assert config.model_config_by_id("openai:gpt-4o-mini") is not None


def test_echo_can_be_enabled_for_offline_demo(monkeypatch) -> None:
    monkeypatch.setenv("OMNI_ENABLE_ECHO", "1")
    config = load_config(CONFIG)
    assert config.providers["echo"].enabled is True
    assert any(model.id == "echo:echo" and model.available for model in config.available_models())


def test_search_mode_can_be_overridden_per_machine(monkeypatch) -> None:
    monkeypatch.setenv("OMNI_SEARCH_MODE", "development")
    config = load_config(CONFIG)
    assert config.search.mode == "development"
    assert config.search.default_provider == "deepseek"

    monkeypatch.setenv("OMNI_SEARCH_MODE", "release")
    config = load_config(CONFIG)
    assert config.search.mode == "user"
    assert config.search.default_provider == "bing"


def test_invalid_search_mode_is_rejected(monkeypatch) -> None:
    monkeypatch.setenv("OMNI_SEARCH_MODE", "typo")
    with pytest.raises(ConfigError):
        load_config(CONFIG)


def test_no_secret_is_serialized_from_provider_config() -> None:
    config = load_config(CONFIG)
    dumped = config.model_dump_json()
    assert "test-secret" not in dumped
    assert "api_key_env" in dumped  # names are public; values are not present


def test_bundled_default_config_matches_repository_default() -> None:
    bundled = (
        Path(__file__).resolve().parents[1] / "src" / "omninexus" / "resources" / "default.yaml"
    )
    assert bundled.read_text(encoding="utf-8") == CONFIG.read_text(encoding="utf-8")
