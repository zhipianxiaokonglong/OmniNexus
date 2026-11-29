"""Auxiliary side-channel director: isolation, binding and validation."""

from __future__ import annotations

import json

import pytest

from omninexus.auxiliary.contract import AuxiliaryResult, default_settings
from omninexus.auxiliary.director import AuxiliaryDirector
from omninexus.config import AuxiliaryConfig
from omninexus.core.models import ContentPart, OutputTags
from omninexus.gateway.router import RoutePlan
from tests.conftest import base_config


def base() -> OutputTags:
    return OutputTags(emotion="comfort", type="text", intent="reply", intensity=0.5)


def main_plan() -> RoutePlan:
    return object()  # type: ignore[return-value]


class FakeGateway:
    def __init__(self, response: str = "{}") -> None:
        self.response = response
        self.calls: list[dict] = []
        self.exact_plan = object()
        self.exact_refs: list[str] = []
        self.remote = False
        self.exact_error: Exception | None = None

    async def complete(self, **kwargs):
        self.calls.append(kwargs)
        if self.response == "__raise__":
            raise TimeoutError
        return self.response, None, False

    def plan_exact(self, ref: str, parts: list[ContentPart]):
        self.exact_refs.append(ref)
        if self.exact_error is not None:
            raise self.exact_error
        return self.exact_plan

    def plan_is_remote(self, plan) -> bool:
        return self.remote


def settings(**overrides) -> AuxiliaryConfig:
    values = {
        "enabled": True,
        "mode": "inherit",
        "min_chars": 1,
        "max_chars": 5000,
        "action_min_chars": 1,
        "timeout_s": 1.0,
    }
    values.update(overrides)
    return AuxiliaryConfig(**values)


@pytest.mark.asyncio
async def test_disabled_does_not_call_model() -> None:
    gateway = FakeGateway()
    director = AuxiliaryDirector(gateway, settings(enabled=False))
    result = await director.enrich("一段很长的回答", base(), main_plan(), ["wave"])
    assert result.enabled is False
    assert result.tags.emotion == "comfort"
    assert gateway.calls == []


@pytest.mark.asyncio
async def test_inherit_reuses_main_plan() -> None:
    gateway = FakeGateway('{"emotion":"joy","intensity":0.8,"confidence":0.9}')
    director = AuxiliaryDirector(gateway, settings(mode="inherit"))
    plan = main_plan()
    await director.enrich("一段回答", base(), plan, ["wave"])
    assert gateway.calls[0]["plan"] is plan


@pytest.mark.asyncio
async def test_custom_uses_exact_plan() -> None:
    gateway = FakeGateway('{"emotion":"joy","confidence":0.9}')
    director = AuxiliaryDirector(
        gateway,
        settings(mode="custom", provider_ref="custom:abc:my-model"),
    )
    await director.enrich("一段回答", base(), main_plan(), ["wave"])
    assert gateway.exact_refs == ["custom:abc:my-model"]
    assert gateway.calls[0]["plan"] is gateway.exact_plan


@pytest.mark.asyncio
async def test_inherit_remote_also_requires_consent() -> None:
    gateway = FakeGateway('{"emotion":"joy","confidence":0.9}')
    gateway.remote = True
    director = AuxiliaryDirector(gateway, settings(mode="inherit"))
    result = await director.enrich("一段回答", base(), main_plan(), ["wave"])
    assert result.degraded is True
    assert result.reason == "remote_consent_required"
    assert gateway.calls == []


@pytest.mark.asyncio
async def test_custom_remote_requires_consent() -> None:
    gateway = FakeGateway('{"emotion":"joy","confidence":0.9}')
    gateway.remote = True
    director = AuxiliaryDirector(
        gateway,
        settings(mode="custom", provider_ref="custom:abc:my-model"),
    )
    result = await director.enrich("一段回答", base(), main_plan(), ["wave"])
    assert result.degraded is True
    assert result.reason == "remote_consent_required"
    assert gateway.calls == []

    allowed = AuxiliaryDirector(
        gateway,
        settings(
            mode="custom",
            provider_ref="custom:abc:my-model",
            allow_remote_answer_text=True,
        ),
    )
    result = await allowed.enrich("一段回答", base(), main_plan(), ["wave"])
    assert result.degraded is False
    assert len(gateway.calls) == 1


@pytest.mark.asyncio
async def test_one_call_returns_tags_and_actions_with_whitelist() -> None:
    gateway = FakeGateway(
        json.dumps(
            {
                "emotion": "joy",
                "intensity": 0.8,
                "confidence": 0.9,
                "actions": [
                    {"id": "wave", "at": "start", "intensity": 0.7},
                    {"id": "bogus", "at": "start", "intensity": 1},
                    {"id": "wave", "at": "end", "intensity": 0.2},
                    {"id": "nod", "at": "end", "intensity": "0.5"},
                ],
            }
        )
    )
    director = AuxiliaryDirector(gateway, settings(max_actions=2))
    result = await director.enrich("一段回答", base(), main_plan(), ["wave", "nod"])

    assert len(gateway.calls) == 1
    assert result.tags.emotion == "joy"
    assert result.tags.intensity == 0.8
    assert [action.id for action in result.actions] == ["wave", "nod"]
    assert result.actions[1].at == "end"
    assert result.actions[1].intensity == 0.5


@pytest.mark.asyncio
async def test_invalid_or_low_confidence_keeps_deterministic_tags() -> None:
    invalid = AuxiliaryDirector(
        FakeGateway("not json"),
        settings(),
    )
    result = await invalid.enrich("一段回答", base(), main_plan(), ["wave"])
    assert result.tags.emotion == "comfort"
    assert result.actions == []
    assert result.degraded is True

    low = AuxiliaryDirector(
        FakeGateway('{"emotion":"joy","intensity":0.8,"confidence":0.1}'),
        settings(confidence_threshold=0.5),
    )
    result = await low.enrich("一段回答", base(), main_plan(), [])
    assert result.tags.emotion == "comfort"


@pytest.mark.asyncio
async def test_timeout_keeps_main_answer_tags() -> None:
    director = AuxiliaryDirector(FakeGateway("__raise__"), settings())
    result = await director.enrich("一段回答", base(), main_plan(), ["wave"])
    assert result.tags.emotion == "comfort"
    assert result.actions == []
    assert result.degraded is True
    assert result.reason == "timeout"


@pytest.mark.asyncio
async def test_prompt_contains_only_answer_and_actions() -> None:
    gateway = FakeGateway('{"emotion":"calm","confidence":0.9}')
    director = AuxiliaryDirector(gateway, settings())
    await director.enrich("这是当前回答，不含历史。", base(), main_plan(), ["comfort", "wave"])

    messages = gateway.calls[0]["messages"]
    assert [message.role for message in messages] == ["system", "user"]
    system = messages[0].content.lower()
    assert "persona" not in system
    assert "history" not in system
    assert "emotion" in system
    assert "Allowed actions" in messages[1].content
    assert "这是当前回答，不含历史。" in messages[1].content
    assert "comfort" in messages[1].content


@pytest.mark.asyncio
async def test_custom_failure_does_not_fall_back_by_default() -> None:
    gateway = FakeGateway('{"emotion":"joy","confidence":0.9}')
    gateway.exact_error = RuntimeError("provider down")
    director = AuxiliaryDirector(
        gateway,
        settings(mode="custom", provider_ref="custom:abc:my-model"),
    )
    result = await director.enrich("一段回答", base(), main_plan(), ["wave"])
    assert result.degraded is True
    assert result.actions == []
    assert gateway.calls == []


@pytest.mark.asyncio
async def test_custom_failure_falls_back_only_when_enabled() -> None:
    gateway = FakeGateway('{"emotion":"joy","confidence":0.9}')
    gateway.exact_error = RuntimeError("provider down")
    director = AuxiliaryDirector(
        gateway,
        settings(
            mode="custom",
            provider_ref="custom:abc:my-model",
            fallback_to_main=True,
        ),
    )
    plan = main_plan()
    result = await director.enrich("一段回答", base(), plan, ["wave"])
    assert result.degraded is False
    assert gateway.calls[0]["plan"] is plan


@pytest.mark.asyncio
async def test_short_answer_and_empty_whitelist_skip_actions() -> None:
    gateway = FakeGateway('{"emotion":"joy","confidence":0.9}')
    director = AuxiliaryDirector(gateway, settings(min_chars=100, action_min_chars=100))
    result = await director.enrich("短", base(), main_plan(), ["wave"])
    assert gateway.calls == []
    assert result.reason == "short"

    director = AuxiliaryDirector(gateway, settings(actions_enabled=False))
    result = await director.enrich("一段回答", base(), main_plan(), ["wave"])
    assert len(gateway.calls) == 1
    assert "actions" not in gateway.calls[0]["messages"][0].content
    assert result.actions == []


@pytest.mark.asyncio
async def test_actions_run_below_emotion_min_chars() -> None:
    gateway = FakeGateway('{"actions":[{"id":"nod","at":"start","intensity":0.6}]}')
    director = AuxiliaryDirector(gateway, settings(min_chars=240, action_min_chars=60))
    result = await director.enrich("啊" * 100, base(), main_plan(), ["nod"])

    assert len(gateway.calls) == 1
    assert [action.id for action in result.actions] == ["nod"]
    assert result.tags == base()
    assert "emotion must be one of" not in gateway.calls[0]["messages"][0].content


@pytest.mark.asyncio
async def test_actions_on_short_warm_answer() -> None:
    gateway = FakeGateway('{"actions":[{"id":"comfort","at":"end","intensity":0.7}]}')
    director = AuxiliaryDirector(gateway, settings(min_chars=240, action_min_chars=20))
    result = await director.enrich(
        "我在这儿，先陪着你。难过不用马上好起来，你愿意的话可以慢慢说给我听。",
        base(),
        main_plan(),
        ["comfort"],
    )

    assert len(gateway.calls) == 1
    assert [action.id for action in result.actions] == ["comfort"]
    assert result.tags == base()


@pytest.mark.asyncio
async def test_probe_uses_fixed_text_and_bypasses_min_chars() -> None:
    gateway = FakeGateway('{"emotion":"neutral","confidence":0.9,"actions":[]}')
    director = AuxiliaryDirector(gateway, settings(min_chars=10_000, max_chars=20_000))
    plan = main_plan()
    payload = await director.probe(plan)
    assert payload["status"] == "ok"
    assert payload["actions"] == 0
    user = gateway.calls[0]["messages"][1].content
    assert "ping" in user
    assert "Allowed actions" in user


@pytest.mark.asyncio
async def test_circuit_opens_after_three_failures() -> None:
    gateway = FakeGateway("__raise__")
    director = AuxiliaryDirector(gateway, settings())
    for _ in range(3):
        result = await director.enrich("一段回答", base(), main_plan(), ["wave"])
        assert result.degraded is True
    calls = len(gateway.calls)
    result = await director.enrich("一段回答", base(), main_plan(), ["wave"])
    assert result.reason == "circuit_open"
    assert len(gateway.calls) == calls
    assert director.describe()["circuit_open"] is True


@pytest.mark.asyncio
async def test_circuit_counts_parse_errors() -> None:
    gateway = FakeGateway("not json")
    director = AuxiliaryDirector(gateway, settings())
    for _ in range(3):
        result = await director.enrich("一段回答", base(), main_plan(), ["wave"])
        assert result.reason == "parse_error"
    calls = len(gateway.calls)
    result = await director.enrich("一段回答", base(), main_plan(), ["wave"])
    assert result.reason == "circuit_open"
    assert len(gateway.calls) == calls


def test_legacy_tagging_maps_to_inherit_emotion_only(tmp_path) -> None:
    config = base_config(tmp_path)
    config.tagging.enabled = True
    config.auxiliary.enabled = False
    settings = default_settings(config)
    assert settings.enabled is True
    assert settings.mode == "inherit"
    assert settings.emotion_enabled is True
    assert settings.actions_enabled is False


def test_auxiliary_result_diagnostics_are_non_sensitive() -> None:
    result = AuxiliaryResult(tags=base(), actions=[], degraded=True, reason="timeout")
    assert result.diagnostics() == {
        "enabled": False,
        "mode": "disabled",
        "actions": 0,
        "degraded": True,
        "reason": "timeout",
    }
